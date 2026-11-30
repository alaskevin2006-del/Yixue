"""Bound redundant course reads without changing matching or cache lifetime."""
import os
import subprocess

from conftest import PYTHON, ROOT, data, fields, taxonomy, upload


def test_search_course_reads_scale_with_courses_and_refresh_each_call(tmp_path):
    # Real SQLite trace, no mocked get(): N resources sharing a course must not
    # cause N identical SELECT+JSON decodes inside the same search snapshot.
    script = r'''
from backend import core, domain
from starlette.datastructures import QueryParams
with core.db() as conn:
    core.put(conn, "course", {"id": "a", "name": "Anatomy", "aliases": ["Straße", "OLDALIAS"]})
    core.put(conn, "course", {"id": "b", "name": "Physiology", "aliases": []})
    items = [{"id": str(i), "title": "Lecture", "course_id": "a", "created_at": "2026"} for i in range(100)]
    items += [{"id": "other", "title": "Lecture", "course_id": "b", "created_at": "2026"}]
    queries = []
    conn.set_trace_callback(queries.append)
    matches = domain.filtered(conn, items, QueryParams("keyword=STRASSE"))
    assert len(matches) == 100 and "other" not in {x["id"] for x in matches}
    selects = [sql for sql in queries if sql.startswith("SELECT data FROM objects WHERE kind='course'")]
    assert len(selects) <= 2, "duplicate course SELECT count: %d for only 2 courses" % len(selects)
    # A second invocation, even in the same transaction, observes changed data.
    core.put(conn, "course", {"id": "a", "name": "Anatomy", "aliases": ["NEWALIAS"]})
    assert domain.filtered(conn, items, QueryParams("keyword=OLDALIAS")) == []
    assert len(domain.filtered(conn, items, QueryParams("keyword=NEWALIAS"))) == 100
print("course SELECT budget and per-call freshness verified")
'''
    env = {k: v for k, v in os.environ.items() if not k.startswith("YIXUE_")}
    env.update(YIXUE_DATA_DIR=str(tmp_path / "isolated"), YIXUE_ENV="development",
               YIXUE_SMTP_HOST="127.0.0.1", YIXUE_SMTP_MODE="plain",
               PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([PYTHON, "-c", script], cwd=ROOT, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_search_preserves_unicode_alias_boundary_filters_visibility_and_updates(server, pdf):
    admin = server.login("admin@example.test")
    reader = server.login("reader@example.test")
    tax = taxonomy(admin)
    course = tax[2]
    data(admin.patch("/admin/courses/" + course["id"],
                     json={"name": "Anatomy", "aliases": ["Straße", "旧别名"]}))
    _, file = upload(admin, pdf)
    first = data(admin.post("/admin/resources", json={**fields(tax, file["file_id"]),
        "title": "alpha", "year": 2024}, headers={"Idempotency-Key": "course-first"}), 201)
    second = data(admin.post("/admin/resources", json={**fields(tax, file["file_id"]),
        "title": "beta", "year": 2025}, headers={"Idempotency-Key": "course-second"}), 201)
    def search(keyword, **params):
        return data(reader.get("/resources", params={"keyword": keyword, **params}))
    # Explicit expectations cover casefold, aliases and joined-field substring.
    assert {x["id"] for x in search("STRASSE")["items"]} == {first["id"], second["id"]}
    assert [x["id"] for x in search("alpha Anatomy")["items"]] == [first["id"]]
    assert [x["id"] for x in search("旧别名", years=2024)["items"]] == [first["id"]]
    page = search("旧别名", sort="year_desc", page_size=1)
    assert page["total"] == 2 and [x["id"] for x in page["items"]] == [second["id"]]
    data(admin.patch("/admin/resources/" + second["id"] + "/visibility",
                     json={"visibility": "hidden", "reason": "synthetic test"}))
    assert [x["id"] for x in search("旧别名")["items"]] == [first["id"]]
    data(admin.patch("/admin/courses/" + course["id"], json={"aliases": ["新别名"]}))
    assert search("旧别名")["total"] == 0
    assert [x["id"] for x in search("新别名")["items"]] == [first["id"]]
