"""Real HTTP + real loopback SMTP + subprocess restarts, never in-process mocks."""

import os
import re
import io
import socket
import subprocess
import time
import email
from email import policy
from pathlib import Path
import pytest
import httpx
from pypdf import PdfWriter

ROOT = Path(__file__).resolve().parents[2]
PYTHON = str(ROOT / ".venv/bin/python")


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, tmp):
        self.folder = tmp
        self.port = port()
        self.smtp_port = port()
        self.process = None
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("YIXUE_")},
            "YIXUE_ENV": "development",
            "YIXUE_SMTP_HOST": "127.0.0.1",
            "YIXUE_SMTP_MODE": "plain",
            "PYTHONDONTWRITEBYTECODE": "1",
            "YIXUE_DATA_DIR": str(tmp / "data"),
            "YIXUE_SMTP_PORT": str(self.smtp_port),
            "YIXUE_EMAIL_DOMAINS": "example.test",
            "YIXUE_ADMIN_EMAILS": "admin@example.test",
            "YIXUE_ORIGINS": "http://127.0.0.1:5173,http://127.0.0.1:5178",
        }
        self.log = (tmp / "server.log").open("w")
        self.smtp = subprocess.Popen(
            [
                PYTHON,
                "-m",
                "backend.dev_smtp",
                "--port",
                str(self.smtp_port),
                "--directory",
                str(tmp / "mail"),
            ],
            cwd=ROOT,
            env=self.env,
            stdout=self.log,
            stderr=self.log,
        )
        for _ in range(100):
            try:
                with socket.create_connection(
                    ("127.0.0.1", self.smtp_port), timeout=0.1
                ):
                    break
            except OSError:
                time.sleep(0.05)
        self.start()

    def start(self):
        self.process = subprocess.Popen(
            [
                PYTHON,
                "-m",
                "uvicorn",
                "backend.app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--no-access-log",
            ],
            cwd=ROOT,
            env=self.env,
            stdout=self.log,
            stderr=self.log,
        )
        for _ in range(100):
            try:
                if httpx.get(self.url + "/healthz", trust_env=False).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        raise RuntimeError((self.folder / "server.log").read_text())

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def stop(self):
        if self.process:
            self.process.terminate()
            self.process.wait(timeout=10)

    def restart(self):
        self.stop()
        self.start()

    def close(self):
        self.stop()
        self.smtp.terminate()
        self.smtp.wait(timeout=10)
        self.log.close()

    def client(self):
        return httpx.Client(base_url=self.url + "/api/v1", timeout=15, trust_env=False)

    def code(self, address):
        for _ in range(100):
            for p in sorted(
                (self.folder / "mail").glob("*.eml"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            ):
                msg = email.message_from_bytes(p.read_bytes(), policy=policy.default)
                if msg["To"] == address:
                    return re.search(
                        r"\d{6}", msg.get_body(preferencelist=("plain",)).get_content()
                    )[0]
            time.sleep(0.05)
        raise AssertionError("SMTP message not received")

    def login(self, address):
        client = self.client()
        res = client.post(
            "/auth/start", json={"email": address, "return_to": "/requests"}
        )
        assert res.status_code == 200, res.text
        challenge = res.json()["data"]["challenge_id"]
        res = client.post(
            "/auth/verify", json={"challenge_id": challenge, "code": self.code(address)}
        )
        assert res.status_code == 200, res.text
        complete_login(client, res.json()["data"])
        return client


@pytest.fixture
def server(tmp_path):
    result = Server(tmp_path)
    yield result
    result.close()


@pytest.fixture
def pdf():
    out = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=400)
    writer.write(out)
    return out.getvalue()


def data(response, status=200):
    assert response.status_code == status, response.text
    payload = response.json()
    assert payload["code"] == "OK", payload
    return payload["data"]


def upload(client, content, name="测试资料.pdf"):
    plan = data(
        client.post(
            "/uploads/presign",
            json={
                "filename": name,
                "size_bytes": len(content),
                "content_type": "application/pdf",
            },
        )
    )
    response = client.put(
        plan["url"].removeprefix("/api/v1"), content=content, headers=plan["headers"]
    )
    assert response.status_code == 200, response.text
    result = data(client.post("/uploads/" + plan["upload_id"] + "/complete", json={}))
    return plan, result


def taxonomy(admin):
    college = data(admin.post("/admin/colleges", json={"name": "测试学院"}), 201)
    college2 = data(admin.post("/admin/colleges", json={"name": "另一个学院"}), 201)
    course = data(
        admin.post(
            "/admin/courses",
            json={
                "name": "验证课程",
                "college_ids": [college["id"], college2["id"]],
                "aliases": ["CS-TEST"],
            },
        ),
        201,
    )
    kind = data(admin.post("/admin/resource-types", json={"name": "验证资料"}), 201)
    return college, college2, course, kind


def fields(tax, file_id):
    college, _, course, kind = tax
    return {
        "title": "真实持久化验证资料",
        "college_ids": [college["id"]],
        "course_id": course["id"],
        "type_id": kind["id"],
        "grades": [2],
        "semester": "first",
        "year": 2026,
        "source": "测试运行时生成",
        "version": "1",
        "description": "隔离测试",
        "file_ids": [file_id],
        "request_id": None,
        "share_confirmed": True,
    }


def complete_login(client, result, display_name="隔离同学"):
    if result["status"] == "registration_required":
        result = data(
            client.post("/auth/register", json={"display_name": display_name})
        )
    assert result["status"] == "authenticated"
    return result["user"]
