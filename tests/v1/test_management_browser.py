"""Management through visible navigation, real browser/HTTP/SQLite, mocks disabled."""

import hashlib
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from conftest import ROOT, data, fields, port, taxonomy, upload

NODE = os.environ.get(
    "YIXUE_NODE",
    "/Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node",
)


@pytest.fixture
def frontend(server):
    origin = "http://127.0.0.1:" + str(port())
    server.env["YIXUE_ORIGINS"] += "," + origin
    server.restart()
    with (server.folder / "management-vite.log").open("w") as log:
        process = subprocess.Popen(
            [
                NODE,
                "node_modules/vite/bin/vite.js",
                "--host",
                "127.0.0.1",
                "--port",
                origin.rsplit(":", 1)[1],
                "--strictPort",
            ],
            cwd=ROOT / "frontend",
            env={
                **os.environ,
                "VITE_ENABLE_MOCKS": "false",
                "YIXUE_API_PROXY": server.url,
            },
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(100):
                try:
                    if httpx.get(origin, trust_env=False).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.05)
            else:
                pytest.fail("Vite did not start")
            yield origin
        finally:
            process.terminate()
            process.wait(timeout=10)


def browser_session(page, origin, client, destination="/profile"):
    # Import only a session issued by the real loopback OTP/register APIs.
    # Management tests do not resend OTP during its real 30-second cooldown.
    cookie = next(c for c in client.cookies.jar if c.name == "yixue_session")
    page.context.add_cookies(
        [
            {
                "name": cookie.name,
                "value": cookie.value,
                "url": origin,
                "httpOnly": True,
                "secure": cookie.secure,
                "sameSite": "Lax",
            }
        ]
    )
    page.set_default_timeout(8000)
    page.goto(origin + destination)
    expect(page.get_by_role("heading", name="个人中心", exact=True)).to_be_visible()


def capture(page, name):
    out = ROOT / ".local/browser-evidence/management"
    out.mkdir(parents=True, exist_ok=True)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.evaluate("() => { document.activeElement?.blur(); window.scrollTo(0, 0); }")
    page.screenshot(path=str(out / name), full_page=True)


@pytest.mark.parametrize(
    "viewport", [{"width": 1440, "height": 1000}, {"width": 390, "height": 844}]
)
def test_owner_and_admin_resource_chain(server, frontend, pdf, viewport):
    admin = server.login("admin@example.test")
    owner = server.login("owner@example.test")
    other = server.login("other@example.test")
    tax = taxonomy(admin)
    _, file = upload(owner, pdf)
    body = fields(tax, file["file_id"])
    resource = data(
        owner.post(
            "/resources",
            json={**body, "title": "本人管理样本"},
            headers={"Idempotency-Key": "main"},
        ),
        201,
    )
    hidden = data(
        owner.post(
            "/resources",
            json={**body, "title": "隐藏管理样本"},
            headers={"Idempotency-Key": "hidden"},
        ),
        201,
    )
    data(
        admin.patch(
            "/admin/resources/" + hidden["id"] + "/visibility",
            json={"visibility": "hidden", "reason": "隔离测试"},
        )
    )
    _, other_file = upload(other, pdf)
    foreign = data(
        other.post(
            "/resources",
            json={**fields(tax, other_file["file_id"]), "title": "他人不可编辑"},
            headers={"Idempotency-Key": "foreign"},
        ),
        201,
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            context = browser.new_context(
                viewport=viewport, accept_downloads=True, service_workers="block"
            )
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            browser_session(page, frontend, owner)
            page.get_by_role("link", name="我的投稿", exact=True).click()
            expect(
                page.get_by_role("heading", name="我的投稿", exact=True)
            ).to_be_visible()
            expect(
                page.get_by_role("link", name="他人不可编辑", exact=True)
            ).to_have_count(0)
            page.get_by_role("link", name="本人管理样本", exact=True).click()
            expect(page).to_have_url(
                frontend + "/profile/submissions/" + resource["id"]
            )
            expect(
                page.get_by_role("heading", name="本人管理样本", level=1, exact=True)
            ).to_be_visible()
            page.get_by_role("link", name="编辑投稿", exact=True).click()
            expect(page.get_by_label("资料标题", exact=True)).to_have_value(
                "本人管理样本"
            )
            page.get_by_label("资料标题", exact=True).fill("本人已编辑")
            page.get_by_label("资料说明", exact=True).fill("真实浏览器保存")
            capture(page, str(viewport["width"]) + "-edit.png")
            with page.expect_response(
                lambda r: r.request.method == "PATCH"
                and "/users/me/resources/" in r.url
            ) as saved:
                page.get_by_role("button", name="保存修改", exact=True).click()
            assert saved.value.status == 200
            expect(
                page.get_by_text("修改已保存，已重新提交审核", exact=True)
            ).to_be_visible()
            page.get_by_role("link", name="查看投稿", exact=True).click()
            expect(
                page.get_by_role("heading", name="本人已编辑", exact=True)
            ).to_be_visible()
            page.reload()
            assert (
                data(owner.get("/users/me/resources/" + resource["id"]))["description"]
                == "真实浏览器保存"
            )
            with page.expect_download() as downloaded:
                page.get_by_role("button", name="下载", exact=True).first.click()
            assert (
                hashlib.sha256(Path(downloaded.value.path()).read_bytes()).hexdigest()
                == hashlib.sha256(pdf).hexdigest()
            )
            # Direct navigation cannot grant foreign ownership or admin access.
            page.goto(frontend + "/profile/submissions/" + foreign["id"] + "/edit")
            expect(page.get_by_text("仅本人可操作", exact=True)).to_be_visible()
            expect(page.get_by_label("资料标题", exact=True)).to_have_count(0)
            page.goto(frontend + "/admin/resources")
            expect(
                page.get_by_text("此页面需要管理员权限。", exact=True)
            ).to_be_visible()
            assert (
                context.request.get(frontend + "/api/v1/admin/resources").status == 403
            )
            page.goto(frontend + "/profile/submissions/" + hidden["id"] + "/edit")
            page.get_by_label("资料标题", exact=True).fill("隐藏编辑仍隐藏")
            page.get_by_role("button", name="保存修改", exact=True).click()
            expect(
                page.get_by_text("修改已保存，已重新提交审核", exact=True)
            ).to_be_visible()
            assert other.get("/resources/" + hidden["id"]).status_code == 404
            page.get_by_role("link", name="查看投稿", exact=True).click()
            page.get_by_role("button", name="撤回投稿", exact=True).click()
            expect(
                page.get_by_role("button", name="确认撤回", exact=True)
            ).to_be_visible()
            page.get_by_role("button", name="取消撤回", exact=True).click()
            assert (
                data(owner.get("/users/me/resources/" + hidden["id"]))["visibility"]
                == "hidden"
            )
            page.get_by_role("button", name="撤回投稿", exact=True).click()
            page.get_by_role("button", name="确认撤回", exact=True).click()
            expect(page.get_by_text("已撤回", exact=True).first).to_be_visible()
            expect(
                page.get_by_role("button", name="撤回投稿", exact=True)
            ).to_have_count(0)
            assert (
                data(owner.get("/users/me/resources/" + hidden["id"]))["visibility"]
                == "withdrawn"
            )
            admin_context = browser.new_context(
                viewport=viewport, service_workers="block"
            )
            management = admin_context.new_page()
            management.on("pageerror", lambda error: errors.append(str(error)))
            browser_session(management, frontend, admin)
            management.get_by_role("link", name="进入管理台", exact=True).click()
            management.get_by_role("link", name="资料管理", exact=True).click()
            expect(
                management.get_by_role("heading", name="资料管理", exact=True)
            ).to_be_visible()
            management.get_by_label("检索管理资料", exact=True).fill("本人已编辑")
            management.get_by_role("button", name="检索", exact=True).click()
            management.get_by_role("link", name="本人已编辑", exact=True).click()
            management.get_by_label("操作原因", exact=True).fill("需要修正来源")
            management.get_by_role("button", name="拒绝审核", exact=True).click()
            expect(
                management.get_by_text("未通过审核", exact=True).first
            ).to_be_visible()
            assert other.get("/resources/" + resource["id"]).status_code == 404
            management.get_by_role("button", name="通过审核", exact=True).click()
            expect(management.get_by_text("已审核", exact=True).first).to_be_visible()
            assert (
                data(admin.get("/admin/resources/" + resource["id"]))["visibility"]
                == "hidden"
            )
            management.get_by_role("button", name="上架资料", exact=True).click()
            expect(management.get_by_text("已公开", exact=True).first).to_be_visible()
            assert other.get("/resources/" + resource["id"]).status_code == 200
            management.get_by_role("link", name="资料管理", exact=True).first.click()
            management.get_by_label("选择 本人已编辑", exact=True).check()
            management.get_by_label("选择 隐藏编辑仍隐藏", exact=True).check()
            management.get_by_label("批量操作", exact=True).select_option("approve")
            management.get_by_role("button", name="执行批量操作", exact=True).click()
            expect(
                management.get_by_text("成功 1 条，失败 1 条", exact=True)
            ).to_be_visible()
            expect(
                management.get_by_text("不能恢复用户已撤回资料", exact=False)
            ).to_be_visible()
            management.get_by_role("link", name="操作审计", exact=True).click()
            expect(
                management.get_by_text("需要修正来源", exact=True).first
            ).to_be_visible()
            server.restart()
            management.reload()
            expect(
                management.get_by_text("需要修正来源", exact=True).first
            ).to_be_visible()
            assert not errors
            out = ROOT / ".local/browser-evidence/management"
            out.mkdir(parents=True, exist_ok=True)
            management.screenshot(
                path=str(out / (str(viewport["width"]) + "-audit.png")), full_page=True
            )
        finally:
            browser.close()


def test_admin_categories_requests_and_import_entrypoints(server, frontend, pdf):
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(accept_downloads=True)
            browser_session(page, frontend, admin)
            page.get_by_role("link", name="进入管理台", exact=True).click()
            page.get_by_role("link", name="分类与课程", exact=True).click()
            expect(
                page.get_by_role("heading", name="分类与课程", exact=True)
            ).to_be_visible()
            page.get_by_label("分类类别", exact=True).select_option("colleges")
            page.get_by_label("名称", exact=True).fill("浏览器新增学院")
            page.get_by_role("button", name="新增分类", exact=True).click()
            row = page.get_by_role("row").filter(has_text="浏览器新增学院")
            expect(row).to_be_visible()
            expect(page.get_by_label("名称", exact=True)).to_have_value("")
            row.get_by_role("button", name="编辑", exact=True).click()
            page.get_by_label("名称", exact=True).fill("浏览器修改学院")
            page.get_by_role("button", name="保存分类", exact=True).click()
            row = page.get_by_role("row").filter(has_text="浏览器修改学院")
            row.get_by_role("button", name="停用", exact=True).click()
            expect(row.get_by_text("已停用", exact=True)).to_be_visible()
            assert "浏览器修改学院" not in [
                x["name"] for x in data(admin.get("/catalog"))["colleges"]
            ]
            for kind, title in [("types", "新增资料类型"), ("courses", "新增课程")]:
                page.get_by_label("分类类别", exact=True).select_option(kind)
                page.get_by_label("名称", exact=True).fill(title)
                if kind == "courses":
                    page.get_by_label("所属学院", exact=True).select_option(
                        [tax[0]["id"]]
                    )
                    page.get_by_label("课程别名", exact=True).fill("UI-TEST, 测试别名")
                page.get_by_role("button", name="新增分类", exact=True).click()
                row = page.get_by_role("row").filter(has_text=title)
                expect(row).to_be_visible()
                row.get_by_role("button", name="编辑", exact=True).click()
                page.get_by_label("名称", exact=True).fill(title + "已修改")
                page.get_by_role("button", name="保存分类", exact=True).click()
                row = page.get_by_role("row").filter(has_text=title + "已修改")
                row.get_by_role("button", name="停用", exact=True).click()
                expect(row.get_by_text("已停用", exact=True)).to_be_visible()
                row.get_by_role("button", name="启用", exact=True).click()
                expect(row.get_by_text("已启用", exact=True)).to_be_visible()
            page.get_by_role("link", name="征集管理", exact=True).click()
            page.get_by_label("征集标题", exact=True).fill("浏览器管理征集")
            page.get_by_label("征集说明", exact=True).fill("合成资料需求")
            page.get_by_role("button", name="发布征集", exact=True).click()
            row = page.get_by_role("row").filter(has_text="浏览器管理征集")
            expect(row).to_be_visible()
            expect(page.get_by_label("征集标题", exact=True)).to_have_value("")
            row.get_by_role("button", name="编辑", exact=True).click()
            page.get_by_label("征集状态", exact=True).select_option("closed")
            page.get_by_role("button", name="保存征集", exact=True).click()
            expect(row.get_by_text("已关闭", exact=True)).to_be_visible()
            row.get_by_role("button", name="编辑", exact=True).click()
            page.get_by_label("征集状态", exact=True).select_option("open")
            page.get_by_role("button", name="保存征集", exact=True).click()
            expect(row.get_by_text("征集中", exact=True)).to_be_visible()
            row.get_by_role("button", name="编辑", exact=True).click()
            page.get_by_label("征集状态", exact=True).select_option("completed")
            page.get_by_role("button", name="保存征集", exact=True).click()
            expect(row.get_by_text("已完成", exact=True)).to_be_visible()
            row.get_by_role("link", name="关联投稿", exact=True).click()
            expect(page.get_by_text("暂无符合条件的资料", exact=True)).to_be_visible()
            page.get_by_role("link", name="批量录入", exact=True).click()
            page.get_by_label("适用学院", exact=True).select_option([tax[0]["id"]])
            page.get_by_label("课程", exact=True).select_option(tax[2]["id"])
            page.get_by_label("资料类型", exact=True).select_option(tax[3]["id"])
            page.get_by_label("选择录入附件", exact=True).set_input_files(
                [
                    {
                        "name": "独立资料甲.pdf",
                        "mimeType": "application/pdf",
                        "buffer": pdf,
                    },
                    {
                        "name": "独立资料乙.pdf",
                        "mimeType": "application/pdf",
                        "buffer": pdf,
                    },
                    {
                        "name": "损坏附件.pdf",
                        "mimeType": "application/pdf",
                        "buffer": b"not-a-valid-pdf",
                    },
                ]
            )
            page.get_by_label("我确认有权分享这些资料", exact=True).check()
            page.get_by_role("button", name="开始录入", exact=True).click()
            expect(page.get_by_text("录入成功", exact=True)).to_have_count(2)
            expect(page.get_by_text("录入失败", exact=True)).to_have_count(1)
            page.get_by_role("button", name="重试此项", exact=True).click()
            expect(page.get_by_text("录入失败", exact=True)).to_have_count(1)
            expect(page.get_by_text("录入成功", exact=True)).to_have_count(2)
            assert (
                data(admin.get("/admin/resources", params={"keyword": "独立资料"}))[
                    "total"
                ]
                == 2
            )
            page.get_by_role("button", name="移除", exact=True).click()
            expect(page.get_by_text("录入失败", exact=True)).to_have_count(0)
            server.restart()
            page.get_by_role("link", name="资料管理", exact=True).click()
            expect(
                page.get_by_role("link", name="独立资料甲", exact=True)
            ).to_be_visible()
            expect(
                page.get_by_role("link", name="独立资料乙", exact=True)
            ).to_be_visible()
        finally:
            browser.close()


@pytest.mark.parametrize(
    "case", ["historical-course", "catalog-unavailable", "history-selection"]
)
def test_management_review_regressions(server, frontend, pdf, case):
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)
    request = data(
        admin.post(
            "/admin/requests",
            json={
                "title": "带分类征集",
                "description": "保留历史分类",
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
    if case == "historical-course":
        data(admin.patch("/admin/colleges/" + tax[1]["id"], json={"active": False}))
    if case == "history-selection":
        _, file = upload(admin, pdf)
        for title in ["历史选择甲", "历史选择乙"]:
            data(
                admin.post(
                    "/admin/resources",
                    json={**fields(tax, file["file_id"]), "title": title},
                    headers={"Idempotency-Key": title.encode().hex()},
                ),
                201,
            )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            # Transport failure injection only: no mocked API response or data.
            if case == "catalog-unavailable":
                page.route("**/api/v1/catalog", lambda route: route.abort())
            browser_session(page, frontend, admin)
            page.get_by_role("link", name="进入管理台", exact=True).click()
            if case == "historical-course":
                page.get_by_role("link", name="分类与课程", exact=True).click()
                page.get_by_label("分类类别", exact=True).select_option("courses")
                page.get_by_role("row").filter(has_text="验证课程").get_by_role(
                    "button", name="编辑", exact=True
                ).click()
                expect(
                    page.get_by_label("所属学院", exact=True).locator("option:checked")
                ).to_have_count(2)
                assert set(
                    page.get_by_label("所属学院", exact=True).evaluate(
                        "select => Array.from(select.selectedOptions, option => option.value)"
                    )
                ) == {tax[0]["id"], tax[1]["id"]}
                page.get_by_label("名称", exact=True).fill("保留学院关系的改名")
                page.get_by_role("button", name="保存分类", exact=True).click()
                expect(page.get_by_role("alert")).to_be_visible()
                course = data(admin.get("/admin/courses"))["items"][0]
                assert set(course["college_ids"]) == {tax[0]["id"], tax[1]["id"]}
            elif case == "catalog-unavailable":
                page.get_by_role("link", name="征集管理", exact=True).click()
                page.get_by_role("row").filter(has_text="带分类征集").get_by_role(
                    "button", name="编辑", exact=True
                ).click()
                expect(
                    page.get_by_role("button", name="保存征集", exact=True)
                ).to_be_disabled()
                assert data(admin.get("/admin/requests/" + request["id"]))[
                    "grades"
                ] == [2]
                expect(
                    page.get_by_role("button", name="重试分类", exact=True)
                ).to_be_enabled()
                page.unroute("**/api/v1/catalog")
                page.get_by_role("button", name="重试分类", exact=True).click()
                try:
                    expect(
                        page.get_by_role("button", name="保存征集", exact=True)
                    ).to_be_enabled()
                except AssertionError:
                    print(page.locator("body").inner_text())
                    raise
            else:
                page.get_by_role("link", name="资料管理", exact=True).click()
                page.get_by_label("检索管理资料", exact=True).fill("历史选择乙")
                page.get_by_role("button", name="检索", exact=True).click()
                expect(page).to_have_url(
                    frontend
                    + "/admin/resources?keyword="
                    + "%E5%8E%86%E5%8F%B2%E9%80%89%E6%8B%A9%E4%B9%99"
                )
                page.get_by_label("选择 历史选择乙", exact=True).check()
                expect(page.get_by_text("已选 1 条", exact=True)).to_be_visible()
                page.go_back()
                expect(page.get_by_text("已选 0 条", exact=True)).to_be_visible()
                expect(
                    page.get_by_role("button", name="执行批量操作", exact=True)
                ).to_be_disabled()
        finally:
            browser.close()


def test_edit_history_attachments_and_admin_state_errors(server, frontend, pdf):
    admin = server.login("admin@example.test")
    owner = server.login("owner@example.test")
    other = server.login("other@example.test")
    tax = taxonomy(admin)
    request = data(
        admin.post(
            "/admin/requests", json={"title": "原有征集", "description": "保留关联"}
        ),
        201,
    )
    _, file = upload(owner, pdf)
    original = data(
        owner.post(
            "/resources",
            json={**fields(tax, file["file_id"]), "request_id": request["id"]},
            headers={"Idempotency-Key": "history"},
        ),
        201,
    )
    data(admin.patch("/admin/requests/" + request["id"], json={"status": "closed"}))
    data(
        admin.patch(
            "/admin/resources/" + original["id"] + "/visibility",
            json={"visibility": "hidden", "reason": "历史状态"},
        )
    )
    data(admin.patch("/admin/courses/" + tax[2]["id"], json={"active": False}))
    data(admin.patch("/admin/colleges/" + tax[0]["id"], json={"active": False}))
    data(admin.patch("/admin/resource-types/" + tax[3]["id"], json={"active": False}))
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(accept_downloads=True)
            browser_session(page, frontend, owner)
            page.get_by_role("link", name="我的投稿", exact=True).click()
            page.get_by_role("link", name="编辑投稿", exact=True).click()
            expect(page.get_by_label("课程", exact=True)).to_have_value(tax[2]["id"])
            expect(page.get_by_label("资料类型", exact=True)).to_have_value(
                tax[3]["id"]
            )
            page.get_by_label("资料标题", exact=True).fill("历史分类保留")
            page.get_by_role("button", name="保存修改", exact=True).click()
            expect(
                page.get_by_text("修改已保存，已重新提交审核", exact=True)
            ).to_be_visible()
            saved = data(owner.get("/users/me/resources/" + original["id"]))
            assert (
                saved["request_id"] == request["id"] and saved["visibility"] == "hidden"
            )
            assert (
                saved["colleges"][0]["id"] == tax[0]["id"]
                and saved["files"][0]["id"] == file["file_id"]
            )
            page.get_by_role("link", name="查看投稿", exact=True).click()
            expect(
                page.get_by_role("heading", name="历史分类保留", level=1, exact=True)
            ).to_be_visible()
            page.get_by_role("link", name="在线阅读", exact=True).click()
            expect(page.locator("canvas").first).to_be_visible()
            page.get_by_role("link", name="返回资料详情", exact=True).click()
            page.get_by_role("link", name="编辑投稿", exact=True).click()
            page.get_by_role(
                "button", name="移除 " + saved["files"][0]["filename"], exact=True
            ).click()
            page.get_by_label("选择附件", exact=True).set_input_files(
                {
                    "name": "replacement.pdf",
                    "mimeType": "application/pdf",
                    "buffer": pdf,
                }
            )
            expect(page.get_by_text("已通过检查", exact=False)).to_be_visible()
            page.get_by_role("button", name="保存修改", exact=True).click()
            assert (
                data(owner.get("/users/me/resources/" + original["id"]))["files"][0][
                    "id"
                ]
                == file["file_id"]
            )
            page.get_by_role(
                "checkbox",
                name="我确认有权分享这些资料，并同意向已登录用户公开。",
                exact=True,
            ).check()
            page.get_by_role("button", name="保存修改", exact=True).click()
            expect(
                page.get_by_text("修改已保存，已重新提交审核", exact=True)
            ).to_be_visible()
            replaced = data(owner.get("/users/me/resources/" + original["id"]))
            assert (
                len(replaced["files"]) == 1
                and replaced["files"][0]["id"] != file["file_id"]
            )
            assert other.get("/resources/" + original["id"]).status_code == 404
            # Admin edits the same record with real historical data and preserves review/visibility.
            control = browser.new_page()
            browser_session(control, frontend, admin)
            control.get_by_role("link", name="进入管理台", exact=True).click()
            control.get_by_role("link", name="资料管理", exact=True).click()
            control.get_by_label("展示状态", exact=True).select_option("hidden")
            control.get_by_role("button", name="检索", exact=True).click()
            control.get_by_role("link", name="历史分类保留", exact=True).click()
            expect(
                control.get_by_role("heading", name="历史分类保留", level=1, exact=True)
            ).to_be_visible()
            control.get_by_role("button", name="通过审核", exact=True).click()
            expect(control.get_by_text("已审核", exact=True).first).to_be_visible()
            control.get_by_role("link", name="编辑资料", exact=True).click()
            control.get_by_label("来源", exact=True).fill("管理端修正来源")
            control.get_by_role("button", name="保存修改", exact=True).click()
            expect(control.get_by_text("修改已保存", exact=True)).to_be_visible()
            edited = data(admin.get("/admin/resources/" + original["id"]))
            assert (
                edited["source"] == "管理端修正来源"
                and edited["review_status"] == "approved"
                and edited["visibility"] == "hidden"
            )
            control.get_by_role("link", name="查看资料", exact=True).click()
            expect(
                control.get_by_role("heading", name="历史分类保留", level=1, exact=True)
            ).to_be_visible()
            data(
                owner.post(
                    "/users/me/resources/" + original["id"] + "/withdraw", json={}
                )
            )
            control.get_by_role("button", name="上架资料", exact=True).click()
            expect(control.get_by_role("alert")).to_contain_text(
                "不能恢复用户已撤回资料"
            )
            control.reload()
            expect(
                control.get_by_role("button", name="上架资料", exact=True)
            ).to_be_disabled()
            page.get_by_role("link", name="查看投稿", exact=True).click()
            expect(
                page.get_by_role("heading", name="历史分类保留", level=1, exact=True)
            ).to_be_visible()
            page.get_by_role("link", name="编辑投稿", exact=True).click()
            page.get_by_label("资料标题", exact=True).fill("撤回后仍可修正")
            page.get_by_role("button", name="保存修改", exact=True).click()
            expect(
                page.get_by_text("修改已保存，已重新提交审核", exact=True)
            ).to_be_visible()
            assert (
                data(owner.get("/users/me/resources/" + original["id"]))["visibility"]
                == "withdrawn"
            )
        finally:
            browser.close()


def test_import_retries_creation_without_uploading_success_again(server, frontend, pdf):
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)
    alternate = data(
        admin.post("/admin/resource-types", json={"name": "备用类型"}), 201
    )
    specific = data(
        admin.post("/admin/resource-types", json={"name": "单条专用类型"}), 201
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            uploads = []
            page.on(
                "request",
                lambda request: (
                    uploads.append(request.url)
                    if request.method == "POST"
                    and request.url.endswith("/uploads/presign")
                    else None
                ),
            )
            browser_session(page, frontend, admin)
            page.get_by_role("link", name="进入管理台", exact=True).click()
            page.get_by_role("link", name="批量录入", exact=True).click()
            page.get_by_label("适用学院", exact=True).select_option([tax[0]["id"]])
            page.get_by_label("课程", exact=True).select_option(tax[2]["id"])
            page.get_by_label("资料类型", exact=True).select_option(tax[3]["id"])
            page.get_by_label("选择录入附件", exact=True).set_input_files(
                [
                    {
                        "name": "重试甲.pdf",
                        "mimeType": "application/pdf",
                        "buffer": pdf,
                    },
                    {
                        "name": "重试乙.pdf",
                        "mimeType": "application/pdf",
                        "buffer": pdf,
                    },
                ]
            )
            page.get_by_label("年份 重试甲.pdf", exact=True).fill("2025")
            page.get_by_label("我确认有权分享这些资料", exact=True).check()
            # Real concurrent taxonomy change makes creation fail after valid uploads.
            data(
                admin.patch(
                    "/admin/resource-types/" + tax[3]["id"], json={"active": False}
                )
            )
            page.get_by_role("button", name="开始录入", exact=True).click()
            expect(page.get_by_text("录入失败", exact=True)).to_have_count(2)
            assert len(uploads) == 2
            assert data(admin.get("/admin/resources"))["total"] == 0
            page.get_by_label("资料类型", exact=True).select_option(alternate["id"])
            page.get_by_label("类型 重试甲.pdf", exact=True).select_option(
                specific["id"]
            )
            page.get_by_role("button", name="重试此项", exact=True).first.click()
            expect(page.get_by_text("录入成功", exact=True)).to_have_count(1)
            expect(page.get_by_text("录入失败", exact=True)).to_have_count(1)
            page.get_by_role("button", name="开始录入", exact=True).click()
            expect(page.get_by_text("录入成功", exact=True)).to_have_count(2)
            assert len(uploads) == 2
            capture(page, "import-retry.png")
            assert data(admin.get("/admin/resources"))["total"] == 2
            records = data(admin.get("/admin/resources"))["items"]
            first = next(item for item in records if item["title"] == "重试甲")
            second = next(item for item in records if item["title"] == "重试乙")
            assert (
                first["year"] == 2025 and first["resource_type"]["id"] == specific["id"]
            )
            assert (
                second["year"] is None
                and second["resource_type"]["id"] == alternate["id"]
            )
            expect(
                page.get_by_role("button", name="开始录入", exact=True)
            ).to_be_disabled()
        finally:
            browser.close()


def test_admin_filters_paging_batch_actions_and_linked_submissions(
    server, frontend, pdf
):
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)
    alternate = data(
        admin.post("/admin/resource-types", json={"name": "批量新类型"}), 201
    )
    request = data(
        admin.post(
            "/admin/requests", json={"title": "已有响应征集", "description": "关联列表"}
        ),
        201,
    )
    _, file = upload(admin, pdf)
    items = []
    for index in range(21):
        items.append(
            data(
                admin.post(
                    "/admin/resources",
                    json={
                        **fields(tax, file["file_id"]),
                        "title": "分页样本" + str(index),
                        "request_id": request["id"] if index == 0 else None,
                    },
                    headers={"Idempotency-Key": "page-" + str(index)},
                ),
                201,
            )
        )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            browser_session(page, frontend, admin)
            page.get_by_role("link", name="进入管理台", exact=True).click()
            page.get_by_role("link", name="资料管理", exact=True).click()
            expect(page.locator(".resource-list .resource-row")).to_have_count(20)
            page.get_by_role("button", name="下一页", exact=True).click()
            expect(page.locator(".resource-list .resource-row")).to_have_count(1)
            page.get_by_role("button", name="上一页", exact=True).click()
            expect(page.locator(".resource-list .resource-row")).to_have_count(20)
            page.get_by_label("学院筛选", exact=True).select_option(tax[0]["id"])
            page.get_by_label("课程筛选", exact=True).select_option(tax[2]["id"])
            page.get_by_label("审核状态", exact=True).select_option("approved")
            page.get_by_label("展示状态", exact=True).select_option("published")
            page.get_by_label("检索管理资料", exact=True).fill("分页样本0")
            page.get_by_role("button", name="检索", exact=True).click()
            page.get_by_label("选择 分页样本0", exact=True).check()
            for action, expected in [
                ("hide", "hidden"),
                ("publish", "published"),
                ("reject", "hidden"),
                ("approve", "hidden"),
                ("publish", "published"),
            ]:
                page.get_by_label("批量操作", exact=True).select_option(action)
                page.get_by_label("批量原因", exact=True).fill("批量真实状态验证")
                page.get_by_role("button", name="执行批量操作", exact=True).click()
                expect(
                    page.get_by_text("成功 1 条，失败 0 条", exact=True)
                ).to_be_visible()
                assert (
                    data(admin.get("/admin/resources/" + items[0]["id"]))["visibility"]
                    == expected
                )
                page.get_by_role("button", name="清除筛选", exact=True).click()
                expect(page).to_have_url(frontend + "/admin/resources")
                expect(page.get_by_label("展示状态", exact=True)).to_have_value("")
                expect(page.get_by_label("检索管理资料", exact=True)).to_have_value("")
                page.get_by_label("检索管理资料", exact=True).fill("分页样本0")
                page.get_by_role("button", name="检索", exact=True).click()
                page.get_by_label("选择 分页样本0", exact=True).check()
            page.get_by_label("批量操作", exact=True).select_option("update_categories")
            page.get_by_label("资料类型", exact=True).select_option(alternate["id"])
            page.get_by_role("button", name="执行批量操作", exact=True).click()
            expect(page.get_by_text("成功 1 条，失败 0 条", exact=True)).to_be_visible()
            assert (
                data(admin.get("/admin/resources/" + items[0]["id"]))["resource_type"][
                    "id"
                ]
                == alternate["id"]
            )
            page.get_by_role("link", name="征集管理", exact=True).click()
            row = page.get_by_role("row").filter(has_text="已有响应征集")
            row.get_by_role("link", name="关联投稿", exact=True).click()
            expect(
                page.get_by_role("link", name="分页样本0", exact=True)
            ).to_be_visible()
            expect(page.locator(".resource-list .resource-row")).to_have_count(1)
        finally:
            browser.close()


def test_same_tab_real_login_logout_isolates_owner_and_admin_history(
    server, frontend, pdf
):
    """Normal UI auth/registration/logout; no injected cookie or forged session."""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(service_workers="block")
            page.set_default_timeout(8000)
            page.goto(frontend + "/profile")

            def login(email, nickname):
                expect(
                    page.get_by_role("heading", name="登录逸学", exact=True)
                ).to_be_visible()
                page.get_by_label("校内邮箱", exact=True).fill(email)
                page.get_by_role("button", name="发送验证码", exact=True).click()
                expect(page.get_by_label("验证码", exact=True)).to_be_visible()
                page.get_by_label("验证码", exact=True).fill(server.code(email))
                page.get_by_role("button", name="验证并登录", exact=True).click()
                expect(
                    page.get_by_role("heading", name="完成注册", exact=True)
                ).to_be_visible()
                page.get_by_label("昵称", exact=True).fill(nickname)
                page.get_by_role("button", name="确认并进入", exact=True).click()
                expect(
                    page.get_by_role("heading", name="个人中心", exact=True)
                ).to_be_visible()

            def issued_client():
                # Read the session issued by the browser login solely for HTTP fixtures.
                client = server.client()
                cookie = next(
                    item
                    for item in page.context.cookies()
                    if item["name"] == "yixue_session"
                )
                client.cookies.set(cookie["name"], cookie["value"])
                return client

            def watch_private(title):
                page.evaluate(
                    """title => {
                  window.managementPrivateSeen = false;
                  window.managementObserver?.disconnect();
                  window.managementObserver = new MutationObserver(() => {
                    if (document.body.textContent.includes(title)) window.managementPrivateSeen = true;
                  });
                  window.managementObserver.observe(document.body, {childList: true, subtree: true, characterData: true});
                }""",
                    title,
                )

            login("admin@example.test", "切换管理员")
            with issued_client() as admin:
                tax = taxonomy(admin)
                _, file = upload(admin, pdf)
                secret = data(
                    admin.post(
                        "/admin/resources",
                        json={
                            **fields(tax, file["file_id"]),
                            "title": "管理员专属隐藏标题",
                        },
                        headers={"Idempotency-Key": "admin-private"},
                    ),
                    201,
                )
                data(
                    admin.patch(
                        "/admin/resources/" + secret["id"] + "/visibility",
                        json={"visibility": "hidden", "reason": "权限切换隔离"},
                    )
                )
            page.get_by_role("link", name="进入管理台", exact=True).click()
            page.get_by_role("link", name="资料管理", exact=True).click()
            expect(
                page.get_by_role("link", name="管理员专属隐藏标题", exact=True)
            ).to_be_visible()
            page.get_by_role("link", name="返回用户端", exact=True).click()
            page.locator(".account-link").click()
            page.get_by_role("button", name="退出登录", exact=True).click()
            login("switch-a@example.test", "切换账号A")
            watch_private("管理员专属隐藏标题")
            reached_admin = False
            for _ in range(6):
                page.go_back()
                if page.url.startswith(frontend + "/admin"):
                    reached_admin = True
                    expect(
                        page.get_by_text("此页面需要管理员权限。", exact=True)
                    ).to_be_visible()
                    break
            assert reached_admin
            assert page.evaluate(
                "window.managementPrivateSeen === false && !!window.managementObserver"
            )
            assert (
                page.context.request.get(frontend + "/api/v1/admin/resources").status
                == 403
            )
            # Start the owner chain while preserving this same tab and browser login.
            page.goto(frontend + "/profile")
            with issued_client() as owner:
                _, file = upload(owner, pdf)
                owned = data(
                    owner.post(
                        "/resources",
                        json={
                            **fields(tax, file["file_id"]),
                            "title": "账号A专属撤回标题",
                        },
                        headers={"Idempotency-Key": "owner-private"},
                    ),
                    201,
                )
                data(
                    owner.post(
                        "/users/me/resources/" + owned["id"] + "/withdraw", json={}
                    )
                )
            page.get_by_role("link", name="我的投稿", exact=True).click()
            page.get_by_role("link", name="账号A专属撤回标题", exact=True).click()
            expect(
                page.get_by_role(
                    "heading", name="账号A专属撤回标题", level=1, exact=True
                )
            ).to_be_visible()
            page.locator(".account-link").click()
            page.get_by_role("button", name="退出登录", exact=True).click()
            login("switch-b@example.test", "切换账号B")
            watch_private("账号A专属撤回标题")
            page.get_by_role("link", name="我的投稿", exact=True).click()
            expect(
                page.get_by_role("heading", name="我的投稿", exact=True)
            ).to_be_visible()
            expect(page.get_by_text("账号A专属撤回标题", exact=True)).to_have_count(0)
            reached_owner = False
            for _ in range(6):
                page.go_back()
                if page.url == frontend + "/profile/submissions/" + owned["id"]:
                    reached_owner = True
                    expect(page.get_by_text("仅本人可操作", exact=True)).to_be_visible()
                    break
            assert reached_owner
            expect(page.get_by_text("账号A专属撤回标题", exact=True)).to_have_count(0)
            assert page.evaluate(
                "window.managementPrivateSeen === false && !!window.managementObserver"
            )
            assert (
                page.context.request.get(
                    frontend + "/api/v1/users/me/resources/" + owned["id"]
                ).status
                == 403
            )
        finally:
            browser.close()


def test_owner_sees_private_reasons_and_server_permissions(server, frontend, pdf):
    admin = server.login("admin@example.test")
    owner = server.login("owner@example.test")
    other = server.login("other@example.test")
    tax = taxonomy(admin)
    _, file = upload(owner, pdf)
    item = data(
        owner.post(
            "/resources",
            json={**fields(tax, file["file_id"]), "title": "原因展示样本"},
            headers={"Idempotency-Key": "reason-ui"},
        ),
        201,
    )
    manage = "/admin/resources/" + item["id"]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            browser_session(page, frontend, owner)
            page.get_by_role("link", name="我的投稿", exact=True).click()
            page.get_by_role("link", name="原因展示样本", exact=True).click()
            expect(
                page.get_by_role("heading", name="原因展示样本", level=1, exact=True)
            ).to_be_visible()
            data(
                admin.patch(
                    manage + "/visibility",
                    json={"visibility": "hidden", "reason": "请补充教材来源"},
                )
            )
            data(
                admin.post(
                    manage + "/review",
                    json={"decision": "rejected", "reason": "缺少参考答案页"},
                )
            )
            page.reload()
            expect(
                page.get_by_text("审核未通过：缺少参考答案页", exact=True)
            ).to_be_visible()
            expect(
                page.get_by_text("下架原因：请补充教材来源", exact=True)
            ).to_be_visible()
            assert other.get("/users/me/resources/" + item["id"]).status_code == 403
            assert other.get("/resources/" + item["id"]).status_code == 404
            page.get_by_role("link", name="编辑投稿", exact=True).click()
            page.get_by_label("资料标题", exact=True).fill("原因修正样本")
            page.get_by_role("button", name="保存修改", exact=True).click()
            page.get_by_role("link", name="查看投稿", exact=True).click()
            expect(
                page.get_by_text("下架原因：请补充教材来源", exact=True)
            ).to_be_visible()
            expect(
                page.get_by_text("审核未通过：缺少参考答案页", exact=True)
            ).to_have_count(0)
            data(admin.post(manage + "/review", json={"decision": "approved"}))
            page.reload()
            expect(
                page.get_by_text("下架原因：请补充教材来源", exact=True)
            ).to_be_visible()
            data(admin.patch(manage + "/visibility", json={"visibility": "published"}))
            page.reload()
            expect(
                page.get_by_text("下架原因：请补充教材来源", exact=True)
            ).to_have_count(0)
            page.get_by_role("button", name="撤回投稿", exact=True).click()
            page.get_by_role("button", name="确认撤回", exact=True).click()
            expect(
                page.get_by_role("button", name="撤回投稿", exact=True)
            ).to_have_count(0)
            expect(
                page.get_by_role("link", name="编辑投稿", exact=True)
            ).to_be_visible()
            control = browser.new_page()
            browser_session(control, frontend, admin)
            control.get_by_role("link", name="进入管理台", exact=True).click()
            control.get_by_role("link", name="资料管理", exact=True).click()
            control.get_by_role("link", name="原因修正样本", exact=True).click()
            expect(
                control.get_by_text(
                    "投稿人：" + data(owner.get("/auth/me"))["display_name"], exact=True
                )
            ).to_be_visible()
            expect(
                control.get_by_role("button", name="上架资料", exact=True)
            ).to_be_disabled()
        finally:
            browser.close()
