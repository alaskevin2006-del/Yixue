"""Separate UI-only mock smoke. Never used as real backend acceptance evidence."""

import os
import sys
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import httpx
from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from backend.schema import (
    Catalog,
    Course,
    Resource,
    RequestItem,
    UploadConfig,
    UploadPlan,
    UploadState,
    User,
)

node = (
    os.environ.get("YIXUE_NODE")
    or shutil.which("node")
    or "/Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
)
with tempfile.TemporaryDirectory() as folder:
    with open(Path(folder) / "vite.log", "w") as log:
        env = {k: v for k, v in os.environ.items() if not k.startswith("YIXUE_")}
        process = subprocess.Popen(
            [
                node,
                "node_modules/vite/bin/vite.js",
                "--host",
                "127.0.0.1",
                "--port",
                "5179",
                "--strictPort",
            ],
            cwd=root / "frontend",
            env={**env, "VITE_ENABLE_MOCKS": "true"},
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(100):
                try:
                    if (
                        httpx.get("http://127.0.0.1:5179", trust_env=False).status_code
                        == 200
                    ):
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            with sync_playwright() as p:
                browser = p.chromium.launch()
                context = browser.new_context()
                page = context.new_page()
                page.goto("http://127.0.0.1:5179/requests")
                page.get_by_label("校内邮箱", exact=True).fill("new-demo@example.test")
                page.get_by_role("button", name="发送验证码", exact=True).click()
                page.get_by_label("验证码", exact=True).fill("123456")
                page.get_by_role("button", name="验证并登录").click()
                expect(page).to_have_url("http://127.0.0.1:5179/register")
                page.reload()
                expect(page.get_by_label("昵称", exact=True)).to_have_value("new-demo")
                expect(
                    page.get_by_text("本地演示：注册信息仅保存在此浏览器。")
                ).to_be_visible()
                page.get_by_role("button", name="确认并进入").click()
                expect(page).to_have_url("http://127.0.0.1:5179/requests")
                page.goto("http://127.0.0.1:5179/profile")
                page.get_by_role("button", name="退出登录").click()
                expect(page.get_by_role("heading", name="登录逸学")).to_be_visible()
                page.goto("http://127.0.0.1:5179/requests")
                page.get_by_label("校内邮箱", exact=True).fill("student@example.test")
                page.get_by_role("button", name="发送验证码", exact=True).click()
                page.get_by_label("验证码", exact=True).fill("123456")
                page.get_by_role("button", name="验证并登录").click()
                expect(page).to_have_url("http://127.0.0.1:5179/requests")
                expect(page.get_by_role("heading", name="完成注册")).to_have_count(0)
                wire = []
                page.on(
                    "request",
                    lambda req: (
                        wire.append(req.url)
                        if "/api/v1/resources?" in req.url
                        else None
                    ),
                )
                result = page.evaluate(
                    """async () => {
                  const {api} = await import('/src/api/client.ts');
                  const catalog = await api.catalog();
                  const courses = await api.courses('college_ids=cs&college_ids=se');
                  const resources = await api.resources('course_ids=data&course_ids=os&grades=2&grades=3');
                  const requests = await api.requests('status=open');
                  const resource = await api.resource(resources.items[0].id);
                  const request = await api.requestDetails(requests.items[0].id);
                  const course = await api.course(courses.items[0].id);
                  const config = await api.uploadConfig();
                  const plan = await api.planUpload({filename:'demo.pdf',size_bytes:4,content_type:'application/pdf'});
                  const state = await api.uploadState(plan.upload_id);
                  return {catalog,courses,resources,requests,resource,request,course,config,plan,state,cancel:await api.cancelUpload(plan.upload_id),user:await api.session()};
                }"""
                )
                for name, model in {
                    "catalog": Catalog,
                    "resource": Resource,
                    "request": RequestItem,
                    "course": Course,
                    "config": UploadConfig,
                    "plan": UploadPlan,
                    "state": UploadState,
                    "user": User,
                }.items():
                    model.model_validate(result[name])
                for name, model in {
                    "courses": Course,
                    "resources": Resource,
                    "requests": RequestItem,
                }.items():
                    for item in result[name]["items"]:
                        model.model_validate(item)
                assert {item["id"] for item in result["resources"]["items"]} == {
                    "res_001",
                    "res_002",
                    "res_007",
                    "res_008",
                }
                assert result["cancel"] is None
                sent = parse_qs(urlsplit(wire[-1]).query)
                assert sent["course_ids"] == ["data", "os"] and sent["grades"] == [
                    "2",
                    "3",
                ]
                browser.close()
                print(
                    "Mock registration + generated calls + repeated filters + response model comparison: PASS (UI/contract smoke only, not backend evidence)"
                )
        finally:
            process.terminate()
            process.wait(timeout=10)
