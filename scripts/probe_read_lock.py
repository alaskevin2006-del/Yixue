"""Explicit diagnostic, not a passing release gate. Baseline returns exit 2.

The read-only-only candidate made this pass but worsened burst load; its patch
was rejected. This reproducer preserves evidence for a future bounded fix.
"""

import concurrent.futures
import json
import io
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/v1"))
import sqlite3
from conftest import Server, data, taxonomy, upload, fields
from pypdf import PdfWriter


def test_resource_read_uses_snapshot_while_another_writer_is_reserved(server, pdf):
    user = server.login("admin@example.test")
    tax = taxonomy(user)
    _, attachment = upload(user, pdf)
    resource = data(
        user.post(
            "/resources",
            json=fields(tax, attachment["file_id"]),
            headers={"Idempotency-Key": "read-concurrency"},
        ),
        201,
    )
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as writer:
        writer.execute("BEGIN IMMEDIATE")
        pending = json.loads(
            writer.execute(
                "SELECT data FROM objects WHERE id=?", (resource["id"],)
            ).fetchone()[0]
        )
        pending["id"] = "uncommitted-resource"
        writer.execute(
            "INSERT INTO objects(kind,id,data) VALUES(?,?,?)",
            ("resource", pending["id"], json.dumps(pending)),
        )
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            request = pool.submit(user.get, "/resources")
            completed_without_writer_release = False
            try:
                response = request.result(timeout=1)
                completed_without_writer_release = True
            except concurrent.futures.TimeoutError:
                pass
            finally:
                writer.rollback()
                response = request.result(timeout=15)
    assert (
        completed_without_writer_release
    ), "read-only GET waited for an unrelated writer reservation"
    assert {item["id"] for item in data(response)["items"]} == {resource["id"]}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="yixue-lock-probe-") as directory:
        server = Server(Path(directory))
        try:
            writer = PdfWriter()
            writer.add_blank_page(width=300, height=400)
            output = io.BytesIO()
            writer.write(output)
            try:
                test_resource_read_uses_snapshot_while_another_writer_is_reserved(
                    server, output.getvalue()
                )
            except AssertionError:
                print(
                    "CONFIRMED: baseline metadata GET waits for writer reservation; candidate patch was rejected on load evidence."
                )
                raise SystemExit(2)
            print("Metadata read completed without waiting for writer reservation.")
        finally:
            server.close()
