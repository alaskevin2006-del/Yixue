"""Explicit synthetic data creation through real HTTP APIs; no prebuilt fixture DB."""

import argparse
from urllib.parse import urlsplit
import os
import re
import time
from pathlib import Path
from email import policy
from email.parser import BytesParser
import httpx


def main():
    if (
        os.environ.get("YIXUE_ENV", "development") != "development"
        or os.environ.get("YIXUE_EMAIL_DOMAINS") != "example.test"
    ):
        raise SystemExit(
            "Only explicit development + example.test configuration is allowed"
        )
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("--mail-dir", default=".local/mail")
    args = p.parse_args()
    parsed = urlsplit(args.api)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "localhost")
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
    ):
        raise SystemExit("Loopback API only")
    with httpx.Client(base_url=args.api + "/api/v1", trust_env=False) as c:

        def call(method, path, body=None):
            response = (
                c.request(method, path, json=body)
                if body is not None
                else c.request(method, path)
            )
            if response.status_code >= 400:
                raise SystemExit(f"{method} {path}: HTTP {response.status_code}")
            return response.json()["data"]

        challenge = call(
            "POST", "/auth/start", {"email": "admin@example.test", "return_to": "/"}
        )
        for _ in range(100):
            code = None
            for path in sorted(
                Path(args.mail_dir).glob("*.eml"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            ):
                msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
                if msg["To"] == "admin@example.test":
                    code = re.search(
                        r"\d{6}", msg.get_body(preferencelist=("plain",)).get_content()
                    )[0]
                    break
            if code:
                break
            time.sleep(0.1)
        if not code:
            raise SystemExit("No mail in isolated sink")
        verified = call(
            "POST",
            "/auth/verify",
            {"challenge_id": challenge["challenge_id"], "code": code},
        )
        if verified["status"] == "registration_required":
            call("POST", "/auth/register", {"display_name": "隔离管理员"})
        if call("GET", "/admin/colleges")["total"]:
            raise SystemExit("Catalog already populated; refusing duplicate seed")
        colleges = []
        for name in (
            "计算机学院",
            "软件工程学院",
            "人工智能学院",
            "网络空间安全学院",
            "智能工程学院",
        ):
            colleges.append(call("POST", "/admin/colleges", {"name": name}))
        course = call(
            "POST",
            "/admin/courses",
            {
                "name": "隔离联调课程",
                "college_ids": [x["id"] for x in colleges],
                "aliases": ["LOCAL-ONLY"],
            },
        )
        kind = call("POST", "/admin/resource-types", {"name": "隔离测试资料"})
        req = call(
            "POST",
            "/admin/requests",
            {
                "title": "隔离联调征集（合成数据）",
                "description": "仅用于本地验收，请上传自行生成的测试文件。",
                "college_ids": [colleges[0]["id"]],
                "course_id": course["id"],
                "type_id": kind["id"],
                "grades": [2],
            },
        )
        print("Created synthetic catalog and request through HTTP:", req["id"])
        call("POST", "/auth/logout", {})


if __name__ == "__main__":
    main()
