import json
import sqlite3

from conftest import data, fields, taxonomy, upload

PRIVATE = {
    "review_reason",
    "visibility_reason",
    "safety_reason",
    "can_edit",
    "can_withdraw",
    "uploader",
    "uploader_id",
}


def setup_resource(server, pdf):
    admin = server.login("admin@example.test")
    owner = server.login("owner@example.test")
    other = server.login("other@example.test")
    tax = taxonomy(admin)
    _, file = upload(owner, pdf)
    body = fields(tax, file["file_id"])
    created = data(
        owner.post(
            "/resources", json=body, headers={"Idempotency-Key": "private-contract"}
        ),
        201,
    )
    return admin, owner, other, created, body


def test_private_resource_reason_lifecycle_and_scope(server, pdf):
    admin, owner, other, item, body = setup_resource(server, pdf)
    rid = item["id"]
    own = "/users/me/resources/" + rid
    manage = "/admin/resources/" + rid
    assert item["can_edit"] is True and item["can_withdraw"] is True
    assert (
        item["review_reason"]
        is item["visibility_reason"]
        is item["safety_reason"]
        is None
    )
    assert "uploader" not in item and "uploader_id" not in item
    for client in (owner, admin, other):
        assert not PRIVATE & data(client.get("/resources/" + rid)).keys()
        assert not PRIVATE & data(client.get("/resources"))["items"][0].keys()
    private = data(admin.get(manage))
    assert set(private["uploader"]) == {"id", "display_name"}
    assert private["uploader"]["id"] == data(owner.get("/auth/me"))["id"]
    assert (
        private["uploader"]["display_name"]
        == data(owner.get("/auth/me"))["display_name"]
    )
    assert private["can_edit"] is True and private["can_withdraw"] is False
    assert other.get(own).status_code == 403
    assert owner.get(manage).status_code == 403
    data(
        admin.patch(
            manage + "/visibility",
            json={"visibility": "hidden", "reason": "请补充资料来源"},
        )
    )
    rejected = data(
        admin.post(
            manage + "/review", json={"decision": "rejected", "reason": "答案页不完整"}
        )
    )
    assert rejected["review_reason"] == "答案页不完整"
    assert rejected["visibility_reason"] == "请补充资料来源"
    assert data(owner.get(own))["review_reason"] == "答案页不完整"
    assert (
        data(owner.get("/users/me/resources"))["items"][0]["visibility_reason"]
        == "请补充资料来源"
    )
    edited = data(owner.patch(own, json={"title": "补充后提交"}))
    assert edited["review_status"] == "pending" and edited["review_reason"] is None
    assert (
        edited["visibility"] == "hidden"
        and edited["visibility_reason"] == "请补充资料来源"
    )
    approved = data(admin.post(manage + "/review", json={"decision": "approved"}))
    assert (
        approved["visibility"] == "hidden"
        and approved["visibility_reason"] == "请补充资料来源"
    )
    published = data(
        admin.patch(manage + "/visibility", json={"visibility": "published"})
    )
    assert published["visibility_reason"] is None
    data(
        admin.post(
            manage + "/review", json={"decision": "rejected", "reason": "引用待核对"}
        )
    )
    current = data(owner.get(own))
    assert (
        current["visibility_reason"] is None
        and current["review_reason"] == "引用待核对"
    )
    withdrawn = data(owner.post(own + "/withdraw", json={}))
    assert withdrawn["can_edit"] is True and withdrawn["can_withdraw"] is False
    assert (
        withdrawn["visibility"] == "withdrawn"
        and withdrawn["visibility_reason"] is None
    )
    assert owner.post(own + "/withdraw", json={}).status_code == 409
    assert other.patch(own, json={"title": "越权"}).status_code == 403
    assert (
        owner.patch(own, json={"can_edit": True, "review_reason": "伪造"}).status_code
        == 422
    )
    server.restart()
    assert data(owner.get(own))["review_reason"] == "引用待核对"
    replay = data(
        owner.post(
            "/resources", json=body, headers={"Idempotency-Key": "private-contract"}
        ),
        201,
    )
    assert replay["can_withdraw"] is False and replay["visibility"] == "withdrawn"


def test_legacy_private_contract_nulls_preserve_data_and_no_diagnostics(server, pdf):
    admin, owner, other, item, body = setup_resource(server, pdf)
    rid = item["id"]
    server.stop()
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        original = json.loads(
            db.execute("SELECT data FROM objects WHERE id=?", (rid,)).fetchone()[0]
        )
        for key in PRIVATE:
            original.pop(key, None)
        original.update(
            review_status="rejected", visibility="hidden", safety_status="failed"
        )
        db.execute("UPDATE objects SET data=? WHERE id=?", (json.dumps(original), rid))
        db.execute(
            "UPDATE users SET display_name=NULL WHERE id=?", (original["owner_id"],)
        )
        db.execute(
            "INSERT INTO audit(actor,action,target,reason,at) VALUES(?,?,?,?,?)",
            (
                original["owner_id"],
                "resource.reject",
                rid,
                "Traceback /private/tmp/secret owner@example.test",
                original["updated_at"],
            ),
        )
        # Old cached response contains no contract fields; upgrade must not return it verbatim.
        db.execute(
            "UPDATE idempotency SET response=? WHERE key=?",
            (
                json.dumps({"id": rid, "uploader_id": original["owner_id"]}),
                "private-contract",
            ),
        )
        count = db.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
    server.start()
    private = data(owner.get("/users/me/resources/" + rid))
    assert (
        private["review_reason"]
        is private["visibility_reason"]
        is private["safety_reason"]
        is None
    )
    assert private["can_edit"] is True and private["can_withdraw"] is True
    managed = data(admin.get("/admin/resources/" + rid))
    assert managed["uploader"]["display_name"] == "未设置昵称"
    assert "@" not in json.dumps(private) and "Traceback" not in json.dumps(private)
    assert other.get("/resources/" + rid).status_code == 404
    replay = data(
        owner.post(
            "/resources", json=body, headers={"Idempotency-Key": "private-contract"}
        ),
        201,
    )
    assert "can_edit" in replay and "uploader_id" not in replay
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        assert (
            json.loads(
                db.execute("SELECT data FROM objects WHERE id=?", (rid,)).fetchone()[0]
            )
            == original
        )
        assert db.execute("SELECT COUNT(*) FROM objects").fetchone()[0] == count


def test_feedback_validation_batch_atomicity_and_wire_types(server, pdf):
    import httpx

    admin, owner, other, item, _ = setup_resource(server, pdf)
    rid = item["id"]
    manage = "/admin/resources/" + rid
    before = data(admin.get(manage))
    for reason in [
        "联系 owner@example.test",
        "Traceback: /private/tmp/secret",
        "ValueError: private diagnostic",
    ]:
        assert (
            admin.post(
                manage + "/review", json={"decision": "rejected", "reason": reason}
            ).status_code
            == 422
        )
        assert data(admin.get(manage)) == before
    # Real SQLite fault after resource put: state, feedback and audit must roll back together.
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        audit_count = db.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
        db.execute(
            "CREATE TRIGGER reject_audit_fault BEFORE INSERT ON audit WHEN NEW.action='resource.reject' BEGIN SELECT RAISE(ABORT, 'private diagnostic fault'); END"
        )
    failed = admin.post(
        manage + "/review", json={"decision": "rejected", "reason": "事务失败不应保留"}
    )
    assert failed.status_code == 500 and "private diagnostic" not in failed.text
    assert data(admin.get(manage)) == before
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == audit_count
        db.execute("DROP TRIGGER reject_audit_fault")
    result = data(
        admin.post(
            "/admin/resources/batch",
            json={
                "resource_ids": [rid, "missing"],
                "action": "reject",
                "reason": "缺少答案来源",
            },
        )
    )
    assert result["success_ids"] == [rid] and len(result["failures"]) == 1
    rejected = data(owner.get("/users/me/resources/" + rid))
    assert (
        rejected["review_status"] == "rejected" and rejected["visibility"] == "hidden"
    )
    assert (
        rejected["review_reason"] == "缺少答案来源"
        and rejected["visibility_reason"] is None
    )
    audit = data(admin.get("/admin/audit"))["items"][0]
    assert (
        audit["action"] == "resource.reject"
        and audit["reason"] == rejected["review_reason"]
    )
    spec = httpx.get(server.url + "/openapi.json", trust_env=False).json()
    schemas = spec["components"]["schemas"]
    assert not PRIVATE & schemas["Resource"]["properties"].keys()
    for name in ["OwnResource", "AdminResource"]:
        assert {
            "review_reason",
            "visibility_reason",
            "safety_reason",
            "can_edit",
            "can_withdraw",
        } <= set(schemas[name]["required"])
        assert schemas[name]["properties"]["can_edit"]["type"] == "boolean"
    assert "uploader" not in schemas["OwnResource"]["properties"]
    assert set(schemas["Uploader"]["properties"]) == {"id", "display_name"}
    for path, expected in [
        ("/api/v1/resources/{id}", "Resource"),
        ("/api/v1/users/me/resources/{id}", "OwnResource"),
        ("/api/v1/admin/resources/{id}", "AdminResource"),
    ]:
        response = spec["paths"][path]["get"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]["$ref"].split("/")[-1]
        assert schemas[response]["properties"]["data"]["$ref"].endswith("/" + expected)

    _, admin_file = upload(admin, pdf)
    body = {
        **fields(
            (
                data(admin.get("/catalog"))["colleges"][0],
                None,
                data(admin.get("/courses"))["items"][0],
                data(admin.get("/catalog"))["resource_types"][0],
            ),
            admin_file["file_id"],
        )
    }
    # Course fixture spans both colleges, so either active college is valid.
    created = data(
        admin.post(
            "/admin/resources", json=body, headers={"Idempotency-Key": "admin-scoped"}
        ),
        201,
    )
    assert created["uploader"]["id"] == data(admin.get("/auth/me"))["id"]
    assert created["can_withdraw"] is True
    assert (
        admin.post(
            "/resources", json=body, headers={"Idempotency-Key": "admin-scoped"}
        ).status_code
        == 409
    )
    own_created = data(
        admin.post(
            "/resources", json=body, headers={"Idempotency-Key": "admin-own-scope"}
        ),
        201,
    )
    assert "uploader" not in own_created and own_created["can_edit"] is True
