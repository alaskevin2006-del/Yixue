"""Search candidate completeness and reduced decoding, on real SQLite/HTTP."""
import concurrent.futures
import json
import os
import sqlite3
import subprocess
import time

from conftest import PYTHON, ROOT, data, fields, taxonomy, upload


# This fixture includes legitimate older JSON encodings and resource aliases so
# a raw-text shortcut cannot silently lose Unicode or escaped-title matches.
SETUP = r'''
import json, time
from urllib.parse import urlencode
from backend import app, core, domain
from fastapi import Request, Response
from starlette.datastructures import QueryParams
with core.db() as conn:
    conn.execute("INSERT INTO users(id,email,role) VALUES('user','user@example.test','user')")
    conn.execute("INSERT INTO sessions VALUES(?,?,?)", (core.digest('synthetic-session'), 'user', time.time()+600))
    core.put(conn, "college", {"id":"college", "name":"College", "active":True})
    core.put(conn, "course", {"id":"course-a", "name":"Anatomy", "aliases":["Straße", "旧别名"], "active":True})
    core.put(conn, "course", {"id":"course-b", "name":"Physiology", "aliases":["FİZ", "Cardio"], "active":False})
    core.put(conn, "type", {"id":"type-a", "name":"Lecture", "active":True})
    core.put(conn, "upload", {"id":"file", "filename":"fixture.pdf", "content_type":"application/pdf", "size_bytes":10, "preview_supported":True})
    for i in range(1000):
        item={"id":"resource-%04d"%i, "title":"Load-%05d"%i,
              "description":"not a searchable field", "owner_id":"user" if i%2 else "other",
              "college_ids":["college"], "course_id":"course-a" if i%2 else "course-b",
              "type_id":"type-a", "grades":[1,2] if i%2 else [3],
              "semester":"first" if i%2 else "second", "year":2024+i%3,
              "file_ids":["file"], "created_at":"2026-01-01", "updated_at":"2026-01-01",
              "download_count":i%7, "review_status":"pending", "visibility":"published",
              "safety_status":"passed", "request_id":None}
        if i in (5,6,7,8,9):
            item["title"]={5:"Straße 甲",6:"ＦＯＯ İ Σς",7:'quote " slash \\ tab\t new\nline',8:"alpha",9:"%_' OR 1=1 --"}[i]
            item["aliases"]=["resource-alias", "ß"]
        if i==10:
            item["title"]="left\x00right"
        if i==8:
            item["visibility"]="hidden"
        if i==9:
            item["safety_status"]="failed"
        conn.execute("INSERT INTO objects VALUES(?,?,?)", ("resource",item["id"],json.dumps(item,ensure_ascii=i%2==0)))

def request(query, path="/api/v1/resources"):
    return Request({"type":"http", "method":"GET", "path":path,
        "query_string":urlencode(query,doseq=True).encode(),
        "headers":[(b"cookie",b"yixue_session=synthetic-session")],
        "server":("127.0.0.1",80), "scheme":"http"})
'''


def run_isolated(tmp_path, script):
    env = {k: v for k, v in os.environ.items() if not k.startswith("YIXUE_")}
    env.update(YIXUE_DATA_DIR=str(tmp_path / "data"), YIXUE_ENV="development",
               YIXUE_EMAIL_DOMAINS="example.test", YIXUE_SMTP_HOST="127.0.0.1",
               YIXUE_SMTP_MODE="plain", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([PYTHON, "-c", SETUP + script], cwd=ROOT, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_unique_search_does_not_decode_every_resource(tmp_path):
    run_isolated(tmp_path, r'''
original_loads = json.loads
resource_decodes = []
def observed_loads(*args, **kwargs):
    value = original_loads(*args, **kwargs)
    if isinstance(value, dict) and value.get("id", "").startswith("resource-"):
        resource_decodes.append(value["id"])
    return value
json.loads = observed_loads
try:
    result = app.dispatch(request({"keyword":"Load-00037"}), Response(), {})["data"]
finally:
    json.loads = original_loads
assert result["total"]==1 and result["items"][0]["id"]=="resource-0037"
# One exact match plus the conservative NUL record; never decode all 1000.
assert len(resource_decodes)<=2, "decoded %d resources for one match plus one NUL guard" % len(resource_decodes)
print("at most two resources decoded, including the NUL guard")
''')


def test_candidate_queries_match_original_pipeline_for_unicode_filters_and_pages(tmp_path):
    # The reference explicitly uses ALL rows as the pre-change pipeline did.
    # Only the optimized candidate input differs; production filtered/view/page
    # continue to define final output, and literal Unicode cases are also tested.
    run_isolated(tmp_path, r'''
queries=[]
for keyword in ["", "Load-00037", "load", "STRASSE", "甲", "旧别名", "FİZ", "i\u0307", "Σ", "σ", "ＦＯＯ", "foo", "resource-alias", "alpha Anatomy", "Anatomy Straße", "quote \"", "slash \\", "tab\t", "%_' OR 1=1 --", "not a searchable field", "\x00", "right", "left\x00right"]:
    for sort in ["latest", "year_desc", "popular"]:
        queries.append({"keyword":keyword,"sort":sort,"page_size":3,"page":1})
        queries.append({"keyword":keyword,"sort":sort,"page_size":3,"page":2})
queries += [
 {"keyword":"load", "grades":["1","3"], "years":["2024","2026"], "semesters":"first", "college_ids":"college", "type_ids":"type-a", "course_ids":["course-a","course-b"]},
 {"keyword":"Anatomy", "visibility":"hidden"},
 {"keyword":"Load-00037", "review_status":"approved"},
]
for mode in ["public","own","admin"]:
    with core.db() as conn:
        conn.execute("UPDATE users SET role=? WHERE id='user'", ("admin" if mode=="admin" else "user",))
    for query in queries:
        req=request(query, {"public":"/api/v1/resources","own":"/api/v1/users/me/resources","admin":"/api/v1/admin/resources"}[mode])
        with core.db() as conn:
            all_items=core.rows(conn,"resource")
            user={"id":"user","role":"admin" if mode=="admin" else "user"}
            visible=all_items if mode=="admin" else [x for x in all_items if (x["owner_id"]=="user" if mode=="own" else domain.visible(x,user))]
            expected=domain.page([domain.view(conn,x,private=mode if mode!="public" else False,user=user) for x in domain.filtered(conn,visible,req.query_params)], req.query_params)
        actual=app.dispatch(req, Response(), {})["data"]
        assert actual==expected, (mode,query,[x["id"] for x in actual["items"]],[x["id"] for x in expected["items"]])
assert app.dispatch(request({"keyword":"STRASSE"}),Response(),{})["data"]["total"]==499
assert app.dispatch(request({"keyword":"not a searchable field"}),Response(),{})["data"]["total"]==0
print(str(len(queries)*3)+" public/own/admin queries match the pre-change all-row pipeline")
''')


def test_candidates_cold_warm_and_concurrent_http_writes_preserve_visibility_and_audit(server, pdf):
    admin = server.login("admin@example.test")
    reader = server.login("reader@example.test")
    tax = taxonomy(admin)
    _, file = upload(admin, pdf)
    body = {**fields(tax, file["file_id"]), "title":"Cold-Hot-Target"}
    item = data(admin.post("/admin/resources", json=body,
                          headers={"Idempotency-Key":"candidate-write"}), 201)
    rid, cid = item["id"], tax[2]["id"]
    def search(keyword):
        return data(reader.get("/resources", params={"keyword":keyword}))
    for _ in range(2):
        server.restart()  # Process-cold; this does not evict the OS page cache.
        first = search("cold-hot-target")
        assert first["total"]==1 and first["items"][0]["id"]==rid
        for _ in range(5):
            assert search("cold-hot-target")==first
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as conn:
        audit_before = conn.execute("SELECT count(*) FROM audit").fetchone()[0]
    def writer():
        for i in range(12):
            data(admin.patch("/admin/courses/"+cid, json={"aliases":["CandidateAlias-%02d"%i]}))
            data(admin.patch("/admin/resources/"+rid+"/visibility",
                json={"visibility":"hidden" if i%2 else "published","reason":"synthetic race"}))
        return True
    def reads():
        for _ in range(36):
            found=search("Cold-Hot-Target")
            assert found["total"] in (0,1)
            assert all(x["id"]==rid and x["visibility"]=="published" for x in found["items"])
        return True
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        writing, reading=pool.submit(writer),pool.submit(reads)
        assert writing.result(timeout=30) and reading.result(timeout=30)
    # After writes commit, no stale candidate or permission result may survive.
    assert search("Cold-Hot-Target")["total"]==0
    data(admin.patch("/admin/resources/"+rid+"/visibility", json={"visibility":"published"}))
    assert search("CandidateAlias-11")["total"]==1
    assert search("CandidateAlias-00")["total"]==0
    # Replaying the original idempotency key must not create a second resource/audit.
    assert data(admin.post("/admin/resources", json=body,
        headers={"Idempotency-Key":"candidate-write"}),201)["id"]==rid
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as conn:
        assert conn.execute("SELECT count(*) FROM audit").fetchone()[0] == audit_before+25
        assert conn.execute("SELECT count(*) FROM objects WHERE kind='resource'").fetchone()[0]==1


def test_missing_sqlite_json_support_falls_back_without_losing_results(tmp_path):
    run_isolated(tmp_path, r'''
with core.db() as conn:
    class WithoutJson:
        def execute(self, statement, *args):
            if statement == "SELECT json_extract('{}', '$')":
                raise core.sqlite3.OperationalError("no such function: json_extract")
            return conn.execute(statement, *args)
    query=QueryParams("keyword=Load-00037")
    candidates=domain.resource_candidates(WithoutJson(),query)
    assert len(candidates)==1000
    assert [i["id"] for i in domain.filtered(conn,candidates,query)]==["resource-0037"]
print("missing optional JSON capability preserves original result set")
''')
