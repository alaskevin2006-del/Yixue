import concurrent.futures
import sqlite3
import time
import httpx
from conftest import data, upload, taxonomy, fields, complete_login


def test_auth_delivery_cooldown_one_time_and_restart(server):
    c = server.client()
    assert c.get("/catalog").status_code == 401
    assert (
        c.post("/auth/start", json={"email": "evil@elsewhere.test"}).status_code == 422
    )
    assert (
        c.post(
            "/auth/start",
            json={"email": "one@example.test", "return_to": "//evil.test"},
        ).status_code
        == 422
    )
    challenge = data(
        c.post(
            "/auth/start", json={"email": "One@Example.test", "return_to": "/requests"}
        )
    )
    assert challenge["resend_after"] == 30 and challenge["expires_in"] == 300
    assert c.post("/auth/start", json={"email": "one@example.test"}).status_code == 429
    code = server.code("one@example.test")
    user = data(
        c.post(
            "/auth/verify",
            json={"challenge_id": challenge["challenge_id"], "code": code},
        )
    )
    user = complete_login(c, user)
    assert user["email"] == "one@example.test" and user["role"] == "user"
    assert (
        c.post(
            "/auth/verify",
            json={"challenge_id": challenge["challenge_id"], "code": code},
        ).status_code
        == 400
    )
    assert c.get("/admin/dashboard").status_code == 403
    assert (
        c.post("/auth/logout", headers={"Origin": "https://evil.test"}).status_code
        == 403
    )
    server.restart()
    assert data(c.get("/auth/me"))["id"] == user["id"]
    data(c.post("/auth/logout"))
    assert c.get("/auth/me").status_code == 401


def test_auth_attempt_expiry_and_concurrent_consumption(server):
    c = server.client()
    ch = data(c.post("/auth/start", json={"email": "attempt@example.test"}))
    for _ in range(5):
        assert (
            c.post(
                "/auth/verify",
                json={"challenge_id": ch["challenge_id"], "code": "wrong"},
            ).status_code
            == 400
        )
    assert (
        c.post(
            "/auth/verify",
            json={
                "challenge_id": ch["challenge_id"],
                "code": server.code("attempt@example.test"),
            },
        ).status_code
        == 429
    )
    ch = data(c.post("/auth/start", json={"email": "expire@example.test"}))
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        db.execute(
            "UPDATE challenges SET expires=? WHERE id=?",
            (time.time() - 1, ch["challenge_id"]),
        )
    assert (
        c.post(
            "/auth/verify",
            json={
                "challenge_id": ch["challenge_id"],
                "code": server.code("expire@example.test"),
            },
        ).status_code
        == 400
    )
    ch = data(c.post("/auth/start", json={"email": "race@example.test"}))
    code = server.code("race@example.test")

    def verify(_):
        return (
            server.client()
            .post(
                "/auth/verify", json={"challenge_id": ch["challenge_id"], "code": code}
            )
            .status_code
        )

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        statuses = list(pool.map(verify, range(8)))
    assert statuses.count(200) == 1 and statuses.count(400) == 7


def test_real_files_idempotency_filters_moderation_and_restart(server, pdf):
    admin = server.login("admin@example.test")
    user = server.login("owner@example.test")
    other = server.login("other@example.test")
    tax = taxonomy(admin)
    plan, state = upload(user, pdf)
    assert state["status"] == "ready"
    ident = state["file_id"]
    body = fields(tax, ident)
    req = data(
        admin.post(
            "/admin/requests",
            json={
                k: v
                for k, v in body.items()
                if k
                in (
                    "title",
                    "description",
                    "college_ids",
                    "course_id",
                    "type_id",
                    "grades",
                    "semester",
                    "year",
                )
            },
        ),
        201,
    )
    body["request_id"] = req["id"]

    def create(_):
        return user.post(
            "/resources", json=body, headers={"Idempotency-Key": "one-resource"}
        )

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        responses = list(pool.map(create, range(6)))
    resources = [data(r, 201) for r in responses]
    res = resources[0]
    rid = res["id"]
    assert len({r["id"] for r in resources}) == 1
    assert res["visibility"] == "published" and res["review_status"] == "pending"
    assert (
        user.post(
            "/resources",
            json={**body, "title": "Changed"},
            headers={"Idempotency-Key": "one-resource"},
        ).status_code
        == 409
    )
    assert (
        data(
            user.get(
                "/resources",
                params=[
                    ("college_ids", tax[0]["id"]),
                    ("course_ids", tax[2]["id"]),
                    ("grades", "2"),
                    ("years", "2026"),
                    ("keyword", "CS-TEST"),
                    ("page_size", "1"),
                ],
            )
        )["total"]
        == 1
    )
    assert data(user.get("/resources", params={"years": 2025}))["total"] == 0
    assert (
        data(user.get("/courses", params=[("college_ids", tax[1]["id"])]))["total"] == 1
    )
    assert user.get("/resources", params={"page_size": 0}).status_code == 422
    assert other.get("/users/me/resources/" + rid).status_code == 403
    assert (
        other.patch("/users/me/resources/" + rid, json={"title": "stolen"}).status_code
        == 403
    )
    assert (
        other.post(
            "/resources", json=body, headers={"Idempotency-Key": "steal"}
        ).status_code
        == 403
    )
    link = data(other.get("/files/" + ident + "/preview", params={"resource_id": rid}))
    path = link["url"].removeprefix("/api/v1")
    response = other.get(path, headers={"Range": "bytes=0-9"})
    assert response.status_code == 206 and response.content == pdf[:10]
    assert response.headers["content-range"] == f"bytes 0-9/{len(pdf)}"
    assert other.get(path, headers={"Range": "bytes=-10"}).content == pdf[-10:]
    assert other.get(path, headers={"Range": "bytes=999999-"}).status_code == 416
    assert user.get(path).status_code == 404  # grant is bound to the session user
    download = data(
        user.post("/files/" + ident + "/download", json={"resource_id": rid})
    )
    raw = user.get(download["url"].removeprefix("/api/v1"))
    assert raw.content == pdf and "attachment" in raw.headers["content-disposition"]
    assert user.delete("/uploads/" + ident).status_code == 409
    assert (
        user.put(
            plan["url"].removeprefix("/api/v1"), content=pdf, headers=plan["headers"]
        ).status_code
        == 409
    )
    server.restart()
    assert data(user.get("/resources/" + rid))["download_count"] == 1
    assert user.get(download["url"].removeprefix("/api/v1")).content == pdf
    data(
        admin.post(
            "/admin/resources/" + rid + "/review",
            json={"decision": "rejected", "reason": "内容不适合"},
        )
    )
    assert other.get("/resources/" + rid).status_code == 404
    assert other.get(path).status_code == 404  # old grants recheck current visibility
    assert (
        user.get(download["url"].removeprefix("/api/v1")).status_code == 200
    )  # owner can inspect safe file
    edited = data(user.patch("/users/me/resources/" + rid, json={"title": "本人编辑"}))
    assert edited["visibility"] == "hidden"
    assert edited["review_status"] == "pending"
    data(
        admin.post("/admin/resources/" + rid + "/review", json={"decision": "approved"})
    )
    assert data(admin.get("/admin/resources/" + rid))["visibility"] == "hidden"
    data(
        admin.patch(
            "/admin/resources/" + rid + "/visibility", json={"visibility": "published"}
        )
    )
    data(user.post("/users/me/resources/" + rid + "/withdraw", json={}))
    assert (
        admin.patch(
            "/admin/resources/" + rid + "/visibility", json={"visibility": "published"}
        ).status_code
        == 409
    )
    data(
        admin.post(
            "/admin/resources/" + rid + "/review",
            json={"decision": "rejected", "reason": "撤回后审核"},
        )
    )
    assert data(admin.get("/admin/resources/" + rid))["visibility"] == "withdrawn"
    assert (
        admin.patch(
            "/admin/resources/" + rid + "/visibility",
            json={"visibility": "hidden", "reason": "不能覆盖撤回"},
        ).status_code
        == 409
    )
    batch = data(
        admin.post(
            "/admin/resources/batch",
            json={"resource_ids": [rid, "missing"], "action": "approve"},
        )
    )
    assert not batch["success_ids"] and len(batch["failures"]) == 2
    assert data(admin.get("/admin/audit"))["total"] >= 10


def test_incomplete_forged_uploads_closed_requests_and_batch_partial(server, pdf):
    admin = server.login("admin@example.test")
    user = server.login("student@example.test")
    other = server.login("another@example.test")
    tax = taxonomy(admin)
    plan = data(
        user.post(
            "/uploads/presign",
            json={
                "filename": "a.pdf",
                "content_type": "application/pdf",
                "size_bytes": len(pdf),
            },
        )
    )
    assert (
        user.post("/uploads/" + plan["upload_id"] + "/complete", json={}).status_code
        == 409
    )
    assert other.get("/uploads/" + plan["upload_id"]).status_code == 403
    assert (
        user.put(
            plan["url"].removeprefix("/api/v1"),
            content=pdf[:20],
            headers=plan["headers"],
        ).status_code
        == 422
    )
    assert (
        user.put(
            plan["url"].removeprefix("/api/v1"),
            content=pdf,
            headers={"X-Upload-Token": "forged"},
        ).status_code
        == 403
    )
    _, bad = upload(user, b"%PDF-1.7\nthis is not a pdf\n%%EOF")
    assert bad["status"] == "failed"
    assert (
        user.post(
            "/resources",
            json=fields(tax, bad["upload_id"]),
            headers={"Idempotency-Key": "bad-file"},
        ).status_code
        == 409
    )
    _, ready = upload(user, pdf)
    body = fields(tax, ready["file_id"])
    req = data(
        admin.post(
            "/admin/requests",
            json={"title": "关闭冲突", "description": "测试公告", "college_ids": []},
        ),
        201,
    )
    data(admin.patch("/admin/requests/" + req["id"], json={"status": "closed"}))
    assert (
        user.post(
            "/resources",
            json={**body, "request_id": req["id"]},
            headers={"Idempotency-Key": "closed"},
        ).status_code
        == 409
    )
    res = data(
        user.post("/resources", json=body, headers={"Idempotency-Key": "ok"}), 201
    )
    result = data(
        admin.post(
            "/admin/resources/batch",
            json={
                "resource_ids": [res["id"], "missing"],
                "action": "hide",
                "reason": "测试下架",
            },
        )
    )
    assert result["success_ids"] == [res["id"]] and len(result["failures"]) == 1
    assert (
        admin.post("/admin/colleges", json={"name": tax[0]["name"]}).status_code == 409
    )
    data(admin.patch("/admin/colleges/" + tax[0]["id"], json={"active": False}))
    assert tax[0]["id"] not in [x["id"] for x in data(user.get("/catalog"))["colleges"]]
    assert (
        data(user.get("/users/me/resources/" + res["id"]))["colleges"][0]["active"]
        is False
    )
    assert (
        user.post(
            "/resources", json=body, headers={"Idempotency-Key": "inactive"}
        ).status_code
        == 422
    )


def test_smtp_failure_is_not_success(server):
    server.smtp.terminate()
    server.smtp.wait(timeout=10)
    response = server.client().post(
        "/auth/start", json={"email": "failure@example.test"}
    )
    assert response.status_code == 503 and response.json()["code"] == "UNAVAILABLE"


def test_actual_thirty_second_resend_and_old_code_invalidation(server):
    c = server.client()
    started = time.monotonic()
    first = data(c.post("/auth/start", json={"email": "resend@example.test"}))
    old = server.code("resend@example.test")
    assert (
        c.post("/auth/start", json={"email": "resend@example.test"}).status_code == 429
    )
    time.sleep(max(0, 30.1 - (time.monotonic() - started)))
    second = data(c.post("/auth/start", json={"email": "resend@example.test"}))
    assert second["challenge_id"] != first["challenge_id"]
    assert (
        c.post(
            "/auth/verify", json={"challenge_id": first["challenge_id"], "code": old}
        ).status_code
        == 400
    )
    data(
        c.post(
            "/auth/verify",
            json={
                "challenge_id": second["challenge_id"],
                "code": server.code("resend@example.test"),
            },
        )
    )


def test_upload_race_cancel_and_concurrent_completion(server, pdf):
    user = server.login("uploadrace@example.test")
    plan = data(
        user.post(
            "/uploads/presign",
            json={
                "filename": "race.pdf",
                "content_type": "application/pdf",
                "size_bytes": len(pdf),
            },
        )
    )

    def transfer(_):
        return user.put(
            plan["url"].removeprefix("/api/v1"), content=pdf, headers=plan["headers"]
        ).status_code

    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        statuses = list(pool.map(transfer, range(5)))
    assert statuses.count(200) == 1 and statuses.count(409) == 4

    def complete(_):
        return data(user.post("/uploads/" + plan["upload_id"] + "/complete", json={}))

    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        results = list(pool.map(complete, range(5)))
    assert {r["file_id"] for r in results} == {plan["upload_id"]}
    data(user.delete("/uploads/" + plan["upload_id"]))
    assert user.get("/uploads/" + plan["upload_id"]).status_code == 404
    assert (
        user.put(
            plan["url"].removeprefix("/api/v1"), content=pdf, headers=plan["headers"]
        ).status_code
        == 404
    )


def test_admin_import_edit_categories_request_lifecycle_and_file_binding(server, pdf):
    admin = server.login("admin@example.test")
    user = server.login("edit@example.test")
    tax = taxonomy(admin)
    _, one = upload(admin, pdf, "一.pdf")
    _, two = upload(admin, pdf, "二.pdf")
    body = fields(tax, one["file_id"])
    body["file_ids"].append(two["file_id"])
    res = data(
        admin.post(
            "/admin/resources", json=body, headers={"Idempotency-Key": "admin-import"}
        ),
        201,
    )
    assert res["review_status"] == "approved" and res["file_count"] == 2
    for f in res["files"]:
        link = data(
            user.post(
                "/files/" + f["id"] + "/download", json={"resource_id": res["id"]}
            )
        )
        assert user.get(link["url"].removeprefix("/api/v1")).content == pdf
    _, foreign = upload(user, pdf)
    assert (
        user.get(
            "/files/" + foreign["file_id"] + "/preview",
            params={"resource_id": res["id"]},
        ).status_code
        == 404
    )
    result = data(
        admin.post(
            "/admin/resources/batch",
            json={
                "resource_ids": [res["id"], "missing"],
                "action": "update_categories",
                "categories": {"grades": [3], "year": 2025},
            },
        )
    )
    assert result["success_ids"] == [res["id"]] and len(result["failures"]) == 1
    assert data(admin.get("/admin/resources/" + res["id"]))["year"] == 2025
    data(
        admin.patch("/admin/resources/" + res["id"], json={"description": "管理员修改"})
    )
    assert (
        data(admin.get("/admin/resources/" + res["id"]))["review_status"] == "approved"
    )
    ownbody = fields(tax, foreign["file_id"])
    own = data(
        user.post("/resources", json=ownbody, headers={"Idempotency-Key": "own"}), 201
    )
    _, replacement = upload(user, pdf, "替换.pdf")
    assert (
        user.patch(
            "/users/me/resources/" + own["id"],
            json={"file_ids": [replacement["file_id"]]},
        ).status_code
        == 422
    )
    edited = data(
        user.patch(
            "/users/me/resources/" + own["id"],
            json={"file_ids": [replacement["file_id"]], "share_confirmed": True},
        )
    )
    assert edited["id"] == own["id"]
    req = data(
        admin.post(
            "/admin/requests", json={"title": "生命周期", "description": "测试"}
        ),
        201,
    )
    assert data(user.get("/requests"))["total"] == 1
    data(admin.patch("/admin/requests/" + req["id"], json={"status": "completed"}))
    assert data(user.get("/requests"))["total"] == 0
    assert data(user.get("/requests", params={"status": "completed"}))["total"] == 1
    data(admin.patch("/admin/requests/" + req["id"], json={"status": "open"}))
    assert data(user.get("/requests"))["total"] == 1


def test_zip_office_content_checks_and_download_only(server):
    import io, zipfile

    user = server.login("archive@example.test")

    def archive(entries):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name, content in entries.items():
                z.writestr(name, content)
        return out.getvalue()

    def send(blob, name, mime):
        plan = data(
            user.post(
                "/uploads/presign",
                json={"filename": name, "size_bytes": len(blob), "content_type": mime},
            )
        )
        data(
            user.put(
                plan["url"].removeprefix("/api/v1"),
                headers=plan["headers"],
                content=blob,
            )
        )
        return data(user.post("/uploads/" + plan["upload_id"] + "/complete", json={}))

    good = send(
        archive({"notes.txt": "runtime generated notes"}),
        "notes.zip",
        "application/zip",
    )
    assert good["status"] == "ready"
    assert (
        send(archive({"../escape.txt": "x"}), "bad.zip", "application/zip")["status"]
        == "failed"
    )
    assert (
        send(archive({"run.exe": "MZ"}), "bad.zip", "application/zip")["status"]
        == "failed"
    )
    assert (
        send(
            archive({"word/document.xml": "<root/>"}),
            "fake.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )["status"]
        == "failed"
    )
    assert (
        send(
            archive(
                {
                    "[Content_Types].xml": "<Types/>",
                    "word/document.xml": "<root/>",
                    "word/vbaProject.bin": "macro",
                }
            ),
            "macro.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )["status"]
        == "failed"
    )
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)
    res = data(
        user.post(
            "/resources",
            json=fields(tax, good["file_id"]),
            headers={"Idempotency-Key": "archive"},
        ),
        201,
    )
    assert res["files"][0]["preview_supported"] is False
    assert (
        user.get(
            "/files/" + good["file_id"] + "/preview", params={"resource_id": res["id"]}
        ).status_code
        == 415
    )
    link = data(
        user.post(
            "/files/" + good["file_id"] + "/download", json={"resource_id": res["id"]}
        )
    )
    assert user.get(link["url"].removeprefix("/api/v1")).content.startswith(b"PK")


def test_contract_shapes_unknown_route_and_input_errors(server, pdf):
    from backend.schema import (
        User,
        Catalog,
        UploadPlan,
        UploadState,
        Resource,
        RequestItem,
    )

    user = server.login("contract@example.test")
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)
    User.model_validate(data(user.get("/auth/me")))
    Catalog.model_validate(data(user.get("/catalog")))
    plan, state = upload(user, pdf)
    UploadPlan.model_validate(plan)
    UploadState.model_validate(state)
    Resource.model_validate(
        data(
            user.post(
                "/resources",
                json=fields(tax, state["file_id"]),
                headers={"Idempotency-Key": "schema"},
            ),
            201,
        )
    )
    RequestItem.model_validate(
        data(
            admin.post(
                "/admin/requests", json={"title": "shape", "description": "contract"}
            ),
            201,
        )
    )
    response = user.get("/does-not-exist")
    assert response.status_code == 404 and response.json()["code"] == "NOT_FOUND"
    assert (
        user.post(
            "/resources",
            json={**fields(tax, state["file_id"]), "course_id": []},
            headers={"Idempotency-Key": "invalid"},
        ).status_code
        == 422
    )
    spec = httpx.get(server.url + "/openapi.json", trust_env=False).json()
    assert (
        "/api/v1/admin/resources/batch" in spec["paths"]
        and "Resource" in spec["components"]["schemas"]
    )
    assert "requestBody" in spec["paths"]["/api/v1/resources"]["post"]


def test_remaining_management_queries_and_validation(server, pdf):
    admin = server.login("admin@example.test")
    user = server.login("queries@example.test")
    tax = taxonomy(admin)
    for route in ("colleges", "courses", "resource-types"):
        assert data(admin.get("/admin/" + route))["total"] >= 1
        assert user.get("/admin/" + route).status_code == 403
    data(
        admin.patch(
            "/admin/courses/" + tax[2]["id"], json={"aliases": ["updated-alias"]}
        )
    )
    data(
        admin.patch("/admin/resource-types/" + tax[3]["id"], json={"name": "更新类型"})
    )
    assert data(user.get("/courses/" + tax[2]["id"]))["aliases"] == ["updated-alias"]
    _, file = upload(user, pdf)
    resource = data(
        user.post(
            "/resources",
            json=fields(tax, file["file_id"]),
            headers={"Idempotency-Key": "query"},
        ),
        201,
    )
    assert (
        data(user.get("/users/me/resources", params={"review_status": "pending"}))[
            "total"
        ]
        == 1
    )
    assert (
        data(
            admin.get(
                "/admin/resources",
                params={"visibility": "published", "sort": "popular"},
            )
        )["total"]
        == 1
    )
    assert (
        admin.post(
            "/admin/resources/" + resource["id"] + "/review",
            json={"decision": "rejected"},
        ).status_code
        == 422
    )
    assert (
        admin.patch(
            "/admin/resources/" + resource["id"] + "/visibility",
            json={"visibility": "hidden"},
        ).status_code
        == 422
    )
    req = data(
        admin.post(
            "/admin/requests", json={"title": "管理查询", "description": "验证"}
        ),
        201,
    )
    assert data(admin.get("/admin/requests"))["total"] == 1
    assert data(admin.get("/admin/requests/" + req["id"]))["id"] == req["id"]
    assert data(admin.get("/admin/dashboard")) == {
        "resource_count": 1,
        "pending_count": 1,
        "open_request_count": 1,
    }
    assert (
        user.patch(
            "/users/me/resources/" + resource["id"], json={"visibility": "published"}
        ).status_code
        == 422
    )
    assert (
        user.post(
            "/uploads/presign",
            json={
                "filename": "x.pdf",
                "size_bytes": 21 * 1024 * 1024,
                "content_type": "application/pdf",
            },
        ).status_code
        == 413
    )
    assert (
        user.post(
            "/uploads/presign",
            json={
                "filename": "x.exe",
                "size_bytes": 10,
                "content_type": "application/octet-stream",
            },
        ).status_code
        == 415
    )
    assert (
        user.post(
            "/uploads/presign",
            json={
                "filename": "../x.pdf",
                "size_bytes": 10,
                "content_type": "application/pdf",
            },
        ).status_code
        == 422
    )


def test_safe_modern_office_and_external_relationship_rejection(server):
    import io, zipfile

    user = server.login("office@example.test")
    for extension, mime, part, xml in [
        (
            "docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>',
        ),
        (
            "pptx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "ppt/presentation.xml",
            '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
        ),
        (
            "xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "xl/workbook.xml",
            '<s:workbook xmlns:s="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>',
        ),
    ]:
        for external in (False, True):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                z.writestr(
                    "[Content_Types].xml",
                    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
                )
                z.writestr(part, xml)
                if external:
                    z.writestr(
                        "_rels/.rels",
                        '<Relationships><Relationship TargetMode="External" Target="https://example.test"/></Relationships>',
                    )
            content = out.getvalue()
            plan = data(
                user.post(
                    "/uploads/presign",
                    json={
                        "filename": "runtime." + extension,
                        "size_bytes": len(content),
                        "content_type": mime,
                    },
                )
            )
            data(
                user.put(
                    plan["url"].removeprefix("/api/v1"),
                    content=content,
                    headers=plan["headers"],
                )
            )
            state = data(
                user.post("/uploads/" + plan["upload_id"] + "/complete", json={})
            )
            assert state["status"] == ("failed" if external else "ready")


def test_default_student_domain_and_production_configuration(tmp_path):
    import os, subprocess
    from conftest import PYTHON, ROOT

    clean = {k: v for k, v in os.environ.items() if not k.startswith("YIXUE_")}
    env = {
        **clean,
        "PYTHONDONTWRITEBYTECODE": "1",
        "YIXUE_DATA_DIR": str(tmp_path / "config"),
    }
    result = subprocess.run(
        [
            PYTHON,
            "-c",
            'from backend.core import DOMAINS; assert DOMAINS == ["mail2.sysu.edu.cn"]',
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
    )
    assert result.returncode == 0
    result = subprocess.run(
        [PYTHON, "-c", "import backend.core"],
        cwd=ROOT,
        env={**env, "YIXUE_ENV": "production"},
        capture_output=True,
    )
    assert (
        result.returncode != 0
        and b"YIXUE_SMTP_PORT must be an explicit valid port" in result.stderr
    )


def test_local_hundred_concurrent_reads(server, pdf):
    import json
    from pathlib import Path
    from conftest import ROOT

    admin = server.login("admin@example.test")
    user = server.login("load@example.test")
    tax = taxonomy(admin)
    _, file = upload(user, pdf)
    data(
        user.post(
            "/resources",
            json=fields(tax, file["file_id"]),
            headers={"Idempotency-Key": "load"},
        ),
        201,
    )
    cookies = dict(user.cookies)

    def read(_):
        begin = time.perf_counter()
        with httpx.Client(
            base_url=server.url + "/api/v1",
            cookies=cookies,
            trust_env=False,
            timeout=30,
        ) as c:
            response = c.get("/resources", params={"keyword": "验证", "page_size": 1})
            assert response.status_code == 200
        return time.perf_counter() - begin

    with concurrent.futures.ThreadPoolExecutor(100) as pool:
        elapsed = list(pool.map(read, range(100)))
    result = {
        "scope": "loopback synthetic single-resource metadata reads; not production capacity",
        "requests": 100,
        "concurrency": 100,
        "success": len(elapsed),
        "p95_seconds": round(sorted(elapsed)[94], 4),
        "max_seconds": round(max(elapsed), 4),
    }
    (ROOT / "docs/evidence/local-load.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )


def test_documented_seed_and_safe_cleanup(server, pdf):
    import os, subprocess, json
    from conftest import PYTHON, ROOT

    result = subprocess.run(
        [
            PYTHON,
            "-m",
            "backend.dev_seed",
            "--api",
            server.url,
            "--mail-dir",
            str(server.folder / "mail"),
        ],
        cwd=ROOT,
        env=server.env,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode()
    user = server.login("cleanup@example.test")
    catalog = data(user.get("/catalog"))
    course = data(user.get("/courses"))["items"][0]
    _, linked = upload(user, pdf)
    _, orphan = upload(user, pdf)
    body = {
        "title": "保留引用",
        "college_ids": [catalog["colleges"][0]["id"]],
        "course_id": course["id"],
        "type_id": catalog["resource_types"][0]["id"],
        "file_ids": [linked["file_id"]],
        "share_confirmed": True,
    }
    res = data(
        user.post("/resources", json=body, headers={"Idempotency-Key": "keep"}), 201
    )
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        for ident in (linked["file_id"], orphan["file_id"]):
            obj = json.loads(
                db.execute("SELECT data FROM objects WHERE id=?", (ident,)).fetchone()[
                    0
                ]
            )
            obj["expires"] = time.time() - 90000
            db.execute("UPDATE objects SET data=? WHERE id=?", (json.dumps(obj), ident))
    result = subprocess.run(
        [PYTHON, "-m", "backend.maintenance"],
        cwd=ROOT,
        env=server.env,
        capture_output=True,
    )
    assert result.returncode == 0
    assert not (server.folder / "data/files" / orphan["file_id"]).exists()
    assert (server.folder / "data/files" / linked["file_id"]).exists()
    assert data(user.get("/resources/" + res["id"]))["file_count"] == 1


def test_close_submission_and_withdraw_publish_races(server, pdf):
    admin = server.login("admin@example.test")
    user = server.login("races@example.test")
    tax = taxonomy(admin)
    _, file = upload(user, pdf)
    body = fields(tax, file["file_id"])
    req = data(
        admin.post(
            "/admin/requests", json={"title": "关闭竞态", "description": "HTTP并发"}
        ),
        201,
    )
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        submit = pool.submit(
            user.post,
            "/resources",
            json={**body, "request_id": req["id"]},
            headers={"Idempotency-Key": "race-submit"},
        )
        close = pool.submit(
            admin.patch, "/admin/requests/" + req["id"], json={"status": "closed"}
        )
        submission = submit.result()
        data(close.result())
    assert submission.status_code in (201, 409)
    if submission.status_code == 409:
        assert submission.json()["code"] == "REQUEST_CLOSED"
    assert data(admin.get("/admin/requests/" + req["id"]))["status"] == "closed"
    assert (
        user.post(
            "/resources",
            json={**body, "request_id": req["id"]},
            headers={"Idempotency-Key": "after-close"},
        ).status_code
        == 409
    )
    res = data(
        user.post(
            "/resources", json=body, headers={"Idempotency-Key": "withdraw-race"}
        ),
        201,
    )
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        withdraw = pool.submit(
            user.post, "/users/me/resources/" + res["id"] + "/withdraw", json={}
        )
        publish = pool.submit(
            admin.post,
            "/admin/resources/batch",
            json={"resource_ids": [res["id"]], "action": "publish"},
        )
        data(withdraw.result())
        data(publish.result())
    assert data(admin.get("/admin/resources/" + res["id"]))["visibility"] == "withdrawn"
    outcome = data(
        admin.post(
            "/admin/resources/batch",
            json={
                "resource_ids": [res["id"]],
                "action": "reject",
                "reason": "撤回后的批审",
            },
        )
    )
    assert outcome["success_ids"] == [res["id"]]
    assert data(admin.get("/admin/resources/" + res["id"]))["visibility"] == "withdrawn"
