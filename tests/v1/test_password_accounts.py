"""Exercise password accounts over HTTP against isolated storage and the normal app."""

import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[2]


def test_password_accounts():
    subprocess.run([sys.executable, __file__], cwd=ROOT, check=True, timeout=90)


def exercise():
    import uvicorn

    from backend import accounts, core
    from backend.app import app

    admin_email = "admin@mail2.sysu.edu.cn"
    legacy_password = secrets.token_urlsafe(18)
    salt = secrets.token_bytes(16)
    legacy_hash = hashlib.pbkdf2_hmac("sha256", legacy_password.encode(), salt, 200_000)
    with core.db() as c:
        c.execute(
            "INSERT INTO users(id,email,role,display_name) VALUES(?,?,?,?)",
            ("admin-existing", admin_email, "admin", "原管理员"),
        )
    os.environ["YIXUE_TEST_CREDENTIALS"] = json.dumps(
        {admin_email: {"salt": salt.hex(), "hash": legacy_hash.hex()}}
    )
    assert accounts.migrate_test_credentials() == 1
    assert accounts.migrate_test_credentials() == 0

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}/api/v1"
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.02)
    assert server.started
    opener = build_opener(ProxyHandler({}))

    def call(path, status=200, body=None, cookie=None, method=None, origin=None):
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if cookie:
            headers["Cookie"] = cookie
        if origin:
            headers["Origin"] = origin
        request = Request(
            url + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
            method=method,
        )
        try:
            response = opener.open(request, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            payload = json.load(response)
            assert response.status == status, (
                path,
                response.status,
                payload.get("code"),
            )
            return payload["data"], response.headers

    def session_cookie(headers):
        cookie = SimpleCookie()
        cookie.load(headers["Set-Cookie"])
        item = cookie["yixue_session"]
        assert item["secure"] and item["httponly"] and item["samesite"] == "lax"
        return item.OutputString(attrs=[])

    def login(email, password, status=200):
        return call(
            "/auth/password",
            status,
            {
                "email": email,
                "password": password,
                "return_to": "/upload?request_id=example",
            },
        )

    try:
        assert call("/auth/methods")[0] == {"email": False, "password": True}
        call("/auth/start", 404, {"email": admin_email})
        call("/catalog", 401)
        call(
            "/auth/password",
            403,
            {"email": admin_email, "password": legacy_password},
            origin="https://other.invalid",
        )
        admin, headers = login(admin_email, legacy_password)
        assert (
            admin["user"]["id"] == "admin-existing"
            and admin["return_to"] == "/upload?request_id=example"
        )
        admin_cookie = session_cookie(headers)
        with core.db() as c:
            assert (
                c.execute("SELECT password_hash FROM users WHERE id='admin-existing'")
                .fetchone()[0]
                .startswith("pbkdf2_sha256$600000$")
            )

        student = {"email": "student@mail2.sysu.edu.cn", "display_name": "同学"}
        other = {"email": "other@mail2.sysu.edu.cn"}
        created, headers = call(
            "/admin/accounts", 201, {"accounts": [student, other]}, admin_cookie
        )
        assert headers["Cache-Control"] == "no-store"
        student_account, initial = (
            created["items"][0]["account"],
            created["items"][0]["password"],
        )
        assert student_account["role"] == "user" and len(initial) >= 20
        page, _ = call("/admin/accounts?keyword=student", cookie=admin_cookie)
        assert (
            page["total"] == 1
            and "password" not in page["items"][0]
            and "password_hash" not in page["items"][0]
        )
        third = {"email": "third@mail2.sysu.edu.cn"}
        call("/admin/accounts", 409, {"accounts": [third, student]}, admin_cookie)
        assert (
            call("/admin/accounts?keyword=third", cookie=admin_cookie)[0]["total"] == 0
        )

        student_cookie = session_cookie(login(student["email"], initial)[1])
        call("/admin/accounts", 403, cookie=student_cookie)
        call("/admin/accounts", 403, {"accounts": [third]}, student_cookie)
        second_cookie = session_cookie(login(student["email"], initial)[1])
        current = secrets.token_urlsafe(18)
        _, headers = call(
            "/auth/change-password",
            body={"current_password": initial, "new_password": current},
            cookie=student_cookie,
        )
        updated_cookie = session_cookie(headers)
        call("/auth/me", 401, cookie=student_cookie)
        call("/auth/me", 401, cookie=second_cookie)
        call("/auth/me", cookie=updated_cookie)
        login(student["email"], initial, 401)

        path = f"/admin/accounts/{student_account['id']}"
        reset, _ = call(path + "/reset-password", body={}, cookie=admin_cookie)
        call("/auth/me", 401, cookie=updated_cookie)
        login(student["email"], current, 401)
        reset_cookie = session_cookie(login(student["email"], reset["password"])[1])
        call(path, body={"active": False}, method="PATCH", cookie=admin_cookie)
        call("/auth/me", 401, cookie=reset_cookie)
        login(student["email"], reset["password"], 401)
        call(path, body={"active": True}, method="PATCH", cookie=admin_cookie)
        login(student["email"], reset["password"])
        call(
            "/admin/accounts/admin-existing",
            409,
            {"active": False},
            admin_cookie,
            method="PATCH",
        )
        for _ in range(accounts.PER_ACCOUNT):
            login("missing@mail2.sysu.edu.cn", "incorrect", 401)
        login("missing@mail2.sysu.edu.cn", "incorrect", 429)
        print(
            "Password accounts: migration, secure cookies, role checks, batch, session revocation and throttling passed"
        )
    finally:
        server.should_exit = True
        thread.join(timeout=10)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    for key in list(os.environ):
        if key.startswith("YIXUE_"):
            del os.environ[key]
    with tempfile.TemporaryDirectory(prefix="yixue-password-http-") as directory:
        os.environ.update(
            YIXUE_DATA_DIR=directory,
            YIXUE_AUTH_MODE="password",
            YIXUE_ENV="production",
            YIXUE_ORIGINS="https://yixue.example.test",
            YIXUE_SCANNER="/unused",
        )
        exercise()
