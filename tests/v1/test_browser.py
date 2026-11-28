import os
import re
import subprocess
import shutil
import sqlite3
from urllib.parse import quote
import time
from pathlib import Path
import httpx
import pytest
from playwright.sync_api import sync_playwright, expect
from conftest import ROOT, data, taxonomy

NODE = os.environ.get(
    "YIXUE_NODE",
    shutil.which("node")
    or "/Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node",
)


@pytest.mark.parametrize(
    "viewport", [{"width": 1440, "height": 1000}, {"width": 390, "height": 844}]
)
def test_frontend_real_email_return_request_upload_preview_download(
    server, pdf, viewport
):
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)
    req = data(
        admin.post(
            "/admin/requests",
            json={
                "title": "浏览器联调征集",
                "description": "运行时生成的验证征集",
                "college_ids": [tax[0]["id"]],
                "course_id": tax[2]["id"],
                "type_id": tax[3]["id"],
                "grades": [2],
                "semester": "first",
                "year": 2026,
            },
        ),
        201,
    )
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        db.execute(
            "INSERT INTO users(id,email,role) VALUES(?,?,?)",
            ("legacy-browser", "legacy-browser@example.test", "user"),
        )
    env = {**os.environ, "VITE_ENABLE_MOCKS": "false", "YIXUE_API_PROXY": server.url}
    log = (server.folder / "vite.log").open("w")
    vite = subprocess.Popen(
        [
            NODE,
            "node_modules/vite/bin/vite.js",
            "--host",
            "127.0.0.1",
            "--port",
            "5178",
            "--strictPort",
        ],
        cwd=ROOT / "frontend",
        env=env,
        stdout=log,
        stderr=log,
    )
    try:
        for _ in range(100):
            try:
                if (
                    httpx.get("http://127.0.0.1:5178", trust_env=False).status_code
                    == 200
                ):
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(
                viewport=viewport, accept_downloads=True, service_workers="block"
            )
            page = context.new_page()
            failures = []
            calls = []
            consoles = []
            page.on("console", lambda msg: consoles.append(msg.text))
            page.on("pageerror", lambda err: failures.append(str(err)))
            page.on(
                "response",
                lambda r: (
                    calls.append((r.request.method, r.url.split("?")[0], r.status))
                    if "/api/v1/" in r.url
                    else None
                ),
            )
            upload_path = "/upload?request_id=" + req["id"]
            upload_url = "http://127.0.0.1:5178" + upload_path
            page.goto(upload_url)
            expect(page.get_by_role("heading", name="登录逸学")).to_be_visible()
            expect(page.get_by_text("本地演示账号")).to_have_count(0)
            expect(
                page.get_by_text(
                    "仅支持 @mail2.sysu.edu.cn 学生邮箱；新同学验证后填写昵称"
                )
            ).to_be_visible()
            page.get_by_label("校内邮箱", exact=True).fill("outside@external.test")
            page.get_by_role("button", name="发送验证码", exact=True).click()
            expect(page.get_by_role("alert")).to_contain_text("@mail2.sysu.edu.cn")
            expect(page.get_by_label("验证码", exact=True)).to_have_count(0)
            page.get_by_label("校内邮箱", exact=True).fill("browser@example.test")
            page.get_by_role("button", name="发送验证码", exact=True).click()
            expect(page.get_by_label("验证码", exact=True)).to_be_visible()
            page.get_by_label("验证码", exact=True).fill(
                server.code("browser@example.test")
            )
            page.get_by_role("button", name="验证并登录").click()
            expect(page).to_have_url("http://127.0.0.1:5178/register")
            expect(page.get_by_role("heading", name="完成注册")).to_be_visible()
            assert (
                context.request.get("http://127.0.0.1:5178/api/v1/catalog").status
                == 401
            )
            page.reload()
            expect(page.get_by_label("昵称", exact=True)).to_have_value("browser")
            out = ROOT / ".local/browser-evidence"
            out.mkdir(parents=True, exist_ok=True)
            page.screenshot(
                path=str(
                    out
                    / (
                        "registration-desktop.png"
                        if viewport["width"] > 500
                        else "registration-mobile.png"
                    )
                ),
                full_page=True,
            )
            page.get_by_label("昵称", exact=True).fill("浏览器同学")
            with page.expect_response(
                lambda r: r.url.endswith("/auth/register")
                and r.request.method == "POST"
            ) as registered:
                page.get_by_role("button", name="确认并进入").click()
            assert registered.value.status == 200
            expect(page).to_have_url(upload_url)
            expect(
                page.locator(".request-banner").get_by_text(
                    "正在响应征集 · 浏览器联调征集"
                )
            ).to_be_visible()
            page.get_by_label("资料标题", exact=True).fill("浏览器真实投稿")
            page.get_by_label("选择附件", exact=True).set_input_files(
                {"name": "浏览器验证.pdf", "mimeType": "application/pdf", "buffer": pdf}
            )
            expect(page.get_by_text(re.compile("已通过检查"))).to_be_visible(
                timeout=15000
            )
            page.get_by_role(
                "checkbox", name="我确认有权分享这些资料，并同意向已登录用户公开。"
            ).check()
            page.get_by_role("button", name="提交并发布档案").click()
            expect(page.get_by_role("heading", name="已发布，待审核")).to_be_visible()
            page.get_by_role("link", name="查看资料", exact=True).click()
            expect(page.get_by_role("heading", name="浏览器真实投稿")).to_be_visible()
            detail_url = page.url
            page.reload()
            expect(page.get_by_role("heading", name="浏览器真实投稿")).to_be_visible()
            with page.expect_download() as download:
                page.get_by_role("button", name="下载", exact=True).first.click()
            downloaded = download.value
            assert downloaded.suggested_filename == "浏览器验证.pdf"
            target = server.folder / "download.pdf"
            downloaded.save_as(target)
            assert target.read_bytes() == pdf
            page.get_by_role("link", name="在线阅读", exact=True).first.click()
            try:
                expect(page.get_by_role("img", name="PDF 第 1 页")).to_be_visible(
                    timeout=15000
                )
            except AssertionError:
                print(
                    "PAGE",
                    page.locator("body").inner_text(),
                    "ERRORS",
                    failures,
                    "CONSOLE",
                    consoles,
                    flush=True,
                )
                raise
            server.restart()
            page.goto(detail_url)
            expect(page.get_by_role("heading", name="浏览器真实投稿")).to_be_visible()
            # An existing session entering /login goes straight to its local destination.
            sent_before = sum(
                method == "POST" and url.endswith("/auth/start")
                for method, url, _ in calls
            )
            page.goto(
                "http://127.0.0.1:5178/login?return_to=" + quote(upload_path, safe="")
            )
            expect(page).to_have_url(upload_url)
            expect(
                page.locator(".request-banner").get_by_text(
                    "正在响应征集 · 浏览器联调征集"
                )
            ).to_be_visible()
            assert (
                sum(
                    method == "POST" and url.endswith("/auth/start")
                    for method, url, _ in calls
                )
                == sent_before
            )
            # A pre-migration user still proves email control, then skips registration.
            page.goto("http://127.0.0.1:5178/profile")
            page.get_by_role("button", name="退出登录").click()
            expect(page.get_by_role("heading", name="登录逸学")).to_be_visible()
            page.goto(upload_url)
            page.get_by_label("校内邮箱", exact=True).fill(
                "legacy-browser@example.test"
            )
            page.get_by_role("button", name="发送验证码", exact=True).click()
            expect(page.get_by_label("验证码", exact=True)).to_be_visible()
            page.get_by_label("验证码", exact=True).fill(
                server.code("legacy-browser@example.test")
            )
            page.get_by_role("button", name="验证并登录").click()
            expect(page).to_have_url(upload_url)
            expect(
                page.locator(".request-banner").get_by_text(
                    "正在响应征集 · 浏览器联调征集"
                )
            ).to_be_visible()
            expect(page.get_by_role("heading", name="完成注册")).to_have_count(0)
            assert (
                sum(
                    method == "POST" and url.endswith("/auth/register")
                    for method, url, _ in calls
                )
                == 1
            )
            with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
                assert (
                    db.execute(
                        "SELECT count(*) FROM users WHERE email=?",
                        ("browser@example.test",),
                    ).fetchone()[0]
                    == 1
                )
            assert not failures, failures
            assert any(
                method == "PUT" and status == 200 for method, url, status in calls
            )
            assert any(
                method == "POST" and url.endswith("/resources") and status == 201
                for method, url, status in calls
            )
            assert not context.service_workers
            # Only UI screenshot and sanitized method/status counts; no cookies or OTPs persisted.
            out = ROOT / ".local/browser-evidence"
            out.mkdir(parents=True, exist_ok=True)
            page.screenshot(
                path=str(
                    out / ("desktop.png" if viewport["width"] > 500 else "mobile.png")
                ),
                full_page=True,
            )
            (
                out
                / ("desktop-http.txt" if viewport["width"] > 500 else "mobile-http.txt")
            ).write_text(
                "\n".join(
                    f'{method} {url.split("/api/v1/")[-1].split("/")[0]} {status}'
                    for method, url, status in calls
                )
            )
            browser.close()
    finally:
        vite.terminate()
        vite.wait(timeout=10)
        log.close()
