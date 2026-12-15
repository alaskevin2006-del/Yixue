"""Registration requires a verified pending cookie; real HTTP and isolated SMTP."""

import concurrent.futures
import sqlite3
import time
import httpx
from conftest import data


def verify_email(server, client, email, target="/requests?status=open"):
    challenge = data(
        client.post("/auth/start", json={"email": email, "return_to": target})
    )
    return client.post(
        "/auth/verify",
        json={"challenge_id": challenge["challenge_id"], "code": server.code(email)},
    )


def test_new_email_pending_refresh_register_and_return(server):
    client = server.client()
    assert (
        client.post("/auth/register", json={"display_name": "未验证"}).status_code
        == 401
    )
    response = verify_email(server, client, "new@example.test")
    result = data(response)
    assert result == {
        "status": "registration_required",
        "return_to": "/requests?status=open",
    }
    assert "yixue_session" not in client.cookies
    cookie = response.headers.get("set-cookie", "")
    assert (
        "yixue_registration=" in cookie
        and "HttpOnly" in cookie
        and "SameSite=lax" in cookie
    )
    assert "Path=/api/v1/auth" in cookie
    assert client.get("/auth/me").status_code == 401
    assert client.get("/catalog").status_code == 401
    pending = data(client.get("/auth/registration"))
    assert (
        pending["email"] == "new@example.test"
        and pending["suggested_display_name"] == "new"
    )
    server.restart()
    assert (
        data(client.get("/auth/registration"))["return_to"] == "/requests?status=open"
    )
    for body in (
        {"display_name": ""},
        {"display_name": "x" * 31},
        {"display_name": "ok", "role": "admin"},
        {"display_name": "ok", "email": "other@example.test"},
        {"display_name": "ok", "return_to": "//evil.test"},
    ):
        assert client.post("/auth/register", json=body).status_code == 422
    response = client.post("/auth/register", json={"display_name": "  小逸  "})
    user = data(response)["user"]
    assert user["display_name"] == "小逸" and user["role"] == "user"
    assert response.json()["data"]["return_to"] == "/requests?status=open"
    assert data(client.get("/auth/me"))["id"] == user["id"]
    assert client.get("/auth/registration").status_code == 401
    assert (
        client.post("/auth/register", json={"display_name": "再次注册"}).status_code
        == 401
    )
    server.restart()
    assert data(client.get("/auth/me"))["display_name"] == "小逸"
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        assert (
            db.execute(
                "SELECT count(*) FROM users WHERE email=?", ("new@example.test",)
            ).fetchone()[0]
            == 1
        )


def test_legacy_user_requires_otp_but_skips_registration(server):
    # Existing rows deliberately have no nickname, as in the previous release.
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        db.execute(
            "INSERT INTO users(id,email,role) VALUES(?,?,?)",
            ("old-user", "legacy@example.test", "user"),
        )
    client = server.client()
    assert client.get("/auth/me").status_code == 401
    challenge = data(
        client.post(
            "/auth/start",
            json={
                "email": "legacy@example.test",
                "return_to": "/resources?sort=popular",
            },
        )
    )
    assert client.get("/auth/me").status_code == 401
    assert (
        client.post(
            "/auth/verify",
            json={"challenge_id": challenge["challenge_id"], "code": "wrong"},
        ).status_code
        == 400
    )
    assert (
        client.post("/auth/register", json={"display_name": "冒充"}).status_code == 401
    )
    result = data(
        client.post(
            "/auth/verify",
            json={
                "challenge_id": challenge["challenge_id"],
                "code": server.code("legacy@example.test"),
            },
        )
    )
    assert result["status"] == "authenticated" and result["user"]["id"] == "old-user"
    assert result["user"]["display_name"] == "legacy"
    assert result["return_to"] == "/resources?sort=popular"
    assert client.get("/auth/registration").status_code == 401
    assert data(client.get("/auth/me"))["id"] == "old-user"


def test_registration_expiry_replay_forgery_and_csrf(server):
    client = server.client()
    data(verify_email(server, client, "expiry@example.test"))
    assert (
        client.post(
            "/auth/register",
            json={"display_name": "外站"},
            headers={"Origin": "https://evil.test"},
        ).status_code
        == 403
    )
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        db.execute("UPDATE pending_registrations SET expires=?", (time.time() - 1,))
    assert client.get("/auth/registration").status_code == 401
    assert (
        client.post("/auth/register", json={"display_name": "过期"}).status_code == 401
    )
    attacker = server.client()
    attacker.cookies.set("yixue_registration", "forged", path="/api/v1/auth")
    assert (
        attacker.post("/auth/register", json={"display_name": "伪造"}).status_code
        == 401
    )
    data(verify_email(server, client, "race-register@example.test", "/upload"))
    pending = client.cookies.get("yixue_registration")

    def finish(_):
        with server.client() as isolated:
            isolated.cookies.set("yixue_registration", pending, path="/api/v1/auth")
            return isolated.post("/auth/register", json={"display_name": "并发注册"})

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        responses = list(pool.map(finish, range(6)))
    assert [r.status_code for r in responses].count(200) == 1
    assert [r.status_code for r in responses].count(409) == 5
    assert finish(0).status_code == 409
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        assert (
            db.execute(
                "SELECT count(*) FROM users WHERE email=?",
                ("race-register@example.test",),
            ).fetchone()[0]
            == 1
        )


def test_registration_domain_recheck_and_server_roles(server):
    user = server.client()
    data(verify_email(server, user, "pending@example.test"))
    server.env["YIXUE_EMAIL_DOMAINS"] = "mail2.sysu.edu.cn"
    server.restart()
    assert user.get("/auth/registration").status_code == 403
    assert user.post(
        "/auth/register", json={"display_name": "校外遗留"}
    ).status_code in (401, 403, 409)
    server.env["YIXUE_EMAIL_DOMAINS"] = "example.test"
    server.restart()
    admin = server.client()
    data(verify_email(server, admin, "admin@example.test"))
    result = data(admin.post("/auth/register", json={"display_name": "管理员"}))
    assert result["user"]["role"] == "admin"
    assert data(admin.get("/admin/dashboard"))["resource_count"] == 0


def test_pending_grant_cannot_become_session_or_override_existing_user(server):
    first, second = server.client(), server.client()
    data(verify_email(server, first, "converge@example.test"))
    token = first.cookies.get("yixue_registration")
    first.cookies.set("yixue_session", token)
    assert first.get("/catalog").status_code == 401
    # Emulate the same email becoming an existing user while registration is open.
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        db.execute(
            "INSERT INTO users(id,email,role,display_name) VALUES(?,?,?,?)",
            ("established", "converge@example.test", "user", "已存在昵称"),
        )
    result = data(first.post("/auth/register", json={"display_name": "不得覆盖"}))
    assert (
        result["user"]["id"] == "established"
        and result["user"]["display_name"] == "已存在昵称"
    )
    assert second.get("/auth/me").status_code == 401


def test_switching_to_pending_retires_old_session_and_safe_return(server):
    client = server.login("signed-in@example.test")
    original = client.cookies.get("yixue_session")
    result = data(verify_email(server, client, "switch@example.test", "/register"))
    assert result["return_to"] == "/"
    assert client.get("/auth/me").status_code == 401
    with server.client() as stale:
        stale.cookies.set("yixue_session", original)
        assert stale.get("/catalog").status_code == 401
    registered = data(client.post("/auth/register", json={"display_name": "切换身份"}))
    assert (
        registered["return_to"] == "/"
        and registered["user"]["email"] == "switch@example.test"
    )
    anonymous = server.client()
    for target in (
        "//evil.test",
        "/%2fevil.test",
        "/%255cevil.test",
        "/path%0d%0aevil",
    ):
        assert (
            anonymous.post(
                "/auth/start",
                json={"email": "bad-return@example.test", "return_to": target},
            ).status_code
            == 422
        )


def test_old_schema_migration_preserves_users_and_sessions(tmp_path):
    import hashlib
    import secrets
    from conftest import Server

    folder = tmp_path / "data"
    folder.mkdir()
    token = secrets.token_urlsafe(32)
    with sqlite3.connect(folder / "v1.sqlite3") as db:
        db.executescript(
            "CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,role TEXT NOT NULL); CREATE TABLE sessions(hash TEXT PRIMARY KEY,user_id TEXT,expires REAL);"
        )
        db.execute(
            "INSERT INTO users VALUES(?,?,?)",
            ("pre-migration", "old@example.test", "admin"),
        )
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (
                hashlib.sha256(token.encode()).hexdigest(),
                "pre-migration",
                time.time() + 600,
            ),
        )
    server = Server(tmp_path)
    try:
        client = server.client()
        client.cookies.set("yixue_session", token)
        assert data(client.get("/auth/me")) == {
            "id": "pre-migration",
            "email": "old@example.test",
            "role": "admin",
            "display_name": "old",
        }
        assert client.get("/admin/dashboard").status_code == 200
        server.restart()
        assert data(client.get("/auth/me"))["id"] == "pre-migration"
        with sqlite3.connect(folder / "v1.sqlite3") as db:
            assert (
                db.execute("SELECT count(*) FROM pending_registrations").fetchone()[0]
                == 0
            )
    finally:
        server.close()


def test_production_cookie_flags_without_smtp_or_network(tmp_path):
    # Test the production cookie option using the real local database path only.
    import subprocess, os
    from conftest import PYTHON, ROOT

    code = """
from fastapi import Response
from starlette.requests import Request
from backend import auth
from backend.core import db
from unittest.mock import patch
request = Request({"type":"http", "headers":[]})
response = Response()
with db() as c:
    c.execute("INSERT INTO users(id,email,role) VALUES(?,?,?)", ("cookie-user","test@example.test","user"))
    with patch.object(auth,"SECURE_COOKIES",True):
        auth.issue_session(c,"cookie-user",request,response)
header=response.headers["set-cookie"]
assert "Secure" in header and "HttpOnly" in header and "SameSite=lax" in header
import time
from backend.core import digest
with db() as c:
    c.execute("INSERT INTO challenges(id,email,hash,created,expires,delivered,return_to) VALUES(?,?,?,?,?,?,?)", ("pending-cookie", "new@mail2.sysu.edu.cn", digest("pending-cookie"+"generated-only-here"),time.time(),time.time()+300,1,"/requests"))
response=Response()
with patch.object(auth,"SECURE_COOKIES",True):
    result=auth.verify({"challenge_id":"pending-cookie","code":"generated-only-here"},request,response)
assert result["status"]=="registration_required"
header=next(h for h in response.headers.getlist("set-cookie") if h.startswith("yixue_registration=") and "HttpOnly" in h)
assert "Secure" in header and "SameSite=lax" in header and "Path=/api/v1/auth" in header
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("YIXUE_")}
    result = subprocess.run(
        [PYTHON, "-c", code],
        cwd=ROOT,
        env={
            **env,
            "YIXUE_DATA_DIR": str(tmp_path / "cookies"),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
    )
    assert result.returncode == 0


def test_hybrid_self_registration_is_regular_and_preserves_password_admin(server):
    import hashlib
    import secrets

    school = "mail2.sysu.edu.cn"
    new_email = f"new@{school}"
    admin_email = f"existing@{school}"
    password = secrets.token_urlsafe(18)
    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        db.execute(
            "INSERT INTO users(id,email,role,display_name,password_hash) VALUES(?,?,?,?,?)",
            (
                "existing-admin",
                admin_email,
                "admin",
                "原管理员",
                f"pbkdf2_sha256$600000${salt.hex()}${password_hash.hex()}",
            ),
        )
    server.env.update(
        YIXUE_AUTH_MODE="both",
        YIXUE_EMAIL_DOMAINS=school,
        YIXUE_ADMIN_EMAILS=new_email,
    )
    server.restart()

    with server.client() as client:
        assert data(client.get("/auth/methods")) == {"email": True, "password": True}
        assert (
            client.post(
                "/auth/start", json={"email": f"new@{school}.invalid"}
            ).status_code
            == 422
        )
        assert (
            client.post("/auth/register", json={"display_name": "未验证"}).status_code
            == 401
        )
        challenge = data(client.post("/auth/start", json={"email": new_email}))
        assert challenge["expires_in"] == 300 and challenge["resend_after"] == 30
        assert (
            client.post("/auth/start", json={"email": new_email.upper()}).status_code
            == 429
        )
        verified = client.post(
            "/auth/verify",
            json={
                "challenge_id": challenge["challenge_id"],
                "code": server.code(new_email),
            },
        )
        assert data(verified)["status"] == "registration_required"
        grant = client.cookies.get("yixue_registration")
        cookie = {"Cookie": f"yixue_registration={grant}"}
        assert (
            client.post(
                "/auth/register",
                json={"display_name": "新用户", "role": "admin"},
                headers=cookie,
            ).status_code
            == 422
        )
        registered = data(
            client.post(
                "/auth/register", json={"display_name": "新用户"}, headers=cookie
            )
        )
        assert registered["user"]["role"] == "user"
        user_session = {
            "Cookie": f"yixue_session={client.cookies.get('yixue_session')}"
        }
        assert (
            data(client.get("/auth/me", headers=user_session))["id"]
            == registered["user"]["id"]
        )
        assert client.get("/admin/dashboard", headers=user_session).status_code == 403
        assert (
            client.post(
                "/auth/register", json={"display_name": "重复注册"}, headers=cookie
            ).status_code
            == 409
        )

    with server.client() as client:
        existing = data(
            client.post(
                "/auth/password", json={"email": admin_email, "password": password}
            )
        )
        assert (existing["user"]["id"], existing["user"]["role"]) == (
            "existing-admin",
            "admin",
        )
        admin_session = {
            "Cookie": f"yixue_session={client.cookies.get('yixue_session')}"
        }
        assert client.get("/admin/dashboard", headers=admin_session).status_code == 200
