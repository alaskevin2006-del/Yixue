"""Offline operations around real App-created data; no external services."""

import fcntl
import hashlib
import json
import os
import sqlite3
import subprocess
import pytest

from conftest import ROOT, PYTHON, data, fields, taxonomy, upload


def backup_cli(*args):
    return subprocess.run(
        [PYTHON, "-m", "backend.backup", *map(str, args)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=30,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )


def test_backup_requires_stopped_writers_and_explicit_ack(server, tmp_path):
    source = server.env["YIXUE_DATA_DIR"]
    target = tmp_path / "backup"
    result = backup_cli("backup", source, target, "--writes-stopped")
    assert result.returncode != 0
    assert "writers are running" in result.stderr
    assert not target.exists()
    server.stop()
    result = backup_cli("backup", source, target)
    assert result.returncode != 0 and "--writes-stopped" in result.stderr
    assert not target.exists()
    result = backup_cli("backup", source, target, "--writes-stopped")
    assert result.returncode == 0, result.stderr


def test_app_refuses_backup_lock_before_any_database_write(server):
    server.stop()
    folder = server.folder / "data"
    before = (folder / "v1.sqlite3").read_bytes()
    with (folder / ".runtime.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run(
            [PYTHON, "-c", "import backend.core"],
            cwd=ROOT,
            env=server.env,
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        assert "offline operation" in result.stderr
        assert (folder / "v1.sqlite3").read_bytes() == before


def test_app_backup_restore_snapshot_over_http(server, pdf, tmp_path):
    admin = server.login("admin@example.test")
    owner = server.login("owner@example.test")
    reader = server.login("reader@example.test")
    tax = taxonomy(admin)
    _, ready = upload(owner, pdf)
    fid = ready["file_id"]
    body = fields(tax, fid)
    visible = data(
        owner.post(
            "/resources", json=body, headers={"Idempotency-Key": "before-visible"}
        ),
        201,
    )
    hidden = data(
        owner.post(
            "/resources",
            json={**body, "title": "备份前隐藏"},
            headers={"Idempotency-Key": "before-hidden"},
        ),
        201,
    )
    data(
        admin.patch(
            "/admin/resources/" + hidden["id"] + "/visibility",
            json={"visibility": "hidden", "reason": "恢复验证"},
        )
    )
    audit_before = data(admin.get("/admin/audit"))["total"]
    source = server.folder / "data"
    backup = tmp_path / "backup"
    restored = tmp_path / "restored"
    server.stop()
    result = backup_cli("backup", source, backup, "--writes-stopped")
    assert result.returncode == 0, result.stderr
    manifest = json.loads((backup / "manifest.json").read_text())
    assert manifest["files"][fid]["sha256"] == hashlib.sha256(pdf).hexdigest()
    assert (backup.stat().st_mode & 0o777) == 0o700
    assert ((backup / "v1.sqlite3").stat().st_mode & 0o777) == 0o600
    server.start()
    after = data(
        owner.post(
            "/resources",
            json={**body, "title": "备份后新增"},
            headers={"Idempotency-Key": "after"},
        ),
        201,
    )
    data(
        owner.patch(
            "/users/me/resources/" + visible["id"], json={"title": "备份后改名"}
        )
    )
    server.stop()
    result = backup_cli("restore", backup, restored)
    assert result.returncode == 0, result.stderr
    moved_source = tmp_path / "source-moved-away"
    moved_backup = tmp_path / "backup-moved-away"
    source.rename(moved_source)
    backup.rename(moved_backup)
    assert not source.exists() and not backup.exists()
    server.env["YIXUE_DATA_DIR"] = str(restored)
    server.start()
    assert data(reader.get("/resources/" + visible["id"]))["title"] == body["title"]
    assert reader.get("/resources/" + hidden["id"]).status_code == 404
    assert data(admin.get("/admin/resources/" + hidden["id"]))["visibility"] == "hidden"
    assert reader.get("/resources/" + after["id"]).status_code == 404
    assert data(admin.get("/admin/audit"))["total"] == audit_before
    grant = data(
        reader.get("/files/" + fid + "/preview", params={"resource_id": visible["id"]})
    )
    actual = reader.get(grant["url"].removeprefix("/api/v1"))
    assert actual.status_code == 200 and actual.content == pdf
    assert (
        hashlib.sha256(actual.content).hexdigest() == manifest["files"][fid]["sha256"]
    )
    download = data(
        reader.post("/files/" + fid + "/download", json={"resource_id": visible["id"]})
    )
    downloaded = reader.get(download["url"].removeprefix("/api/v1"))
    assert downloaded.status_code == 200 and downloaded.content == pdf
    assert "attachment" in downloaded.headers["content-disposition"]
    assert (
        hashlib.sha256(downloaded.content).hexdigest()
        == manifest["files"][fid]["sha256"]
    )
    assert not source.exists() and not backup.exists()
    (tmp_path / "restore-isolation-result.json").write_text(
        json.dumps(
            {
                "old_source_absent_before_and_after_http": True,
                "old_backup_absent_before_and_after_http": True,
                "restored_app_root": "restored",
                "old_title_retained": True,
                "hidden_public_status": 404,
                "hidden_admin_visibility": "hidden",
                "after_backup_resource_status": 404,
                "audit_count_at_backup_and_restore": audit_before,
                "preview_status": actual.status_code,
                "download_status": downloaded.status_code,
                "download_bytes": len(downloaded.content),
                "download_sha256": hashlib.sha256(downloaded.content).hexdigest(),
                "manifest_sha256": manifest["files"][fid]["sha256"],
            },
            indent=2,
        )
        + "\n"
    )
    assert backup_cli("restore", moved_backup, restored).returncode != 0
    (moved_backup / "files" / fid).write_bytes(b"tampered")
    rejected = tmp_path / "rejected"
    result = backup_cli("restore", moved_backup, rejected)
    assert result.returncode != 0 and "mismatch" in result.stderr
    assert not rejected.exists()


def test_backup_rejects_missing_attachment_and_symlinks(server, pdf, tmp_path):
    admin = server.login("admin@example.test")
    _, ready = upload(admin, pdf)
    fid = ready["file_id"]
    data(
        admin.post(
            "/resources",
            json=fields(taxonomy(admin), fid),
            headers={"Idempotency-Key": "missing"},
        ),
        201,
    )
    server.stop()
    source = server.folder / "data"
    (source / "files" / fid).unlink()
    result = backup_cli("backup", source, tmp_path / "missing", "--writes-stopped")
    assert result.returncode != 0 and "missing attachment" in result.stderr
    (source / "files" / fid).symlink_to(tmp_path / "server.log")
    result = backup_cli("backup", source, tmp_path / "symlink", "--writes-stopped")
    assert result.returncode != 0 and "regular file" in result.stderr


@pytest.mark.parametrize("damage", ["database", "missing", "extra", "path"])
def test_restore_rejects_corrupt_or_unexpected_backup(server, tmp_path, damage):
    server.stop()
    source, backup = server.folder / "data", tmp_path / "backup"
    result = backup_cli("backup", source, backup, "--writes-stopped")
    assert result.returncode == 0, result.stderr
    if damage == "database":
        with (backup / "v1.sqlite3").open("ab") as out:
            out.write(b"corruption")
    elif damage == "missing":
        (backup / "v1.sqlite3").unlink()
    elif damage == "extra":
        (backup / "files/unknown").write_text("extra")
    else:
        manifest = json.loads((backup / "manifest.json").read_text())
        manifest["files"]["../escape"] = {"size_bytes": 0, "sha256": "0" * 64}
        (backup / "manifest.json").write_text(json.dumps(manifest))
    destination = tmp_path / "new"
    assert backup_cli("restore", backup, destination).returncode != 0
    assert not destination.exists()


def test_interrupted_restore_cannot_be_started_or_backed_up(server, tmp_path):
    server.stop()
    root = server.folder / "data"
    (root / ".restore-in-progress").touch()
    before = (root / "v1.sqlite3").read_bytes()
    result = subprocess.run(
        [PYTHON, "-c", "import backend.core"],
        cwd=ROOT,
        env=server.env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0 and "Incomplete restore" in result.stderr
    assert (root / "v1.sqlite3").read_bytes() == before
    assert (
        backup_cli("backup", root, tmp_path / "backup", "--writes-stopped").returncode
        != 0
    )


def test_backup_includes_committed_wal_without_changing_source_mode(server, tmp_path):
    server.stop()
    source, backup = server.folder / "data", tmp_path / "backup"
    # Supplemental offline DB fixture, not a change to the runtime journal mode.
    with sqlite3.connect(source / "v1.sqlite3") as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute(
            "INSERT INTO audit(actor,action,target,at) VALUES('fixture','wal','fixture','now')"
        )
        connection.commit()
        assert (source / "v1.sqlite3-wal").stat().st_size > 0
        result = backup_cli("backup", source, backup, "--writes-stopped")
        assert result.returncode == 0, result.stderr
        assert backup_cli("verify", backup).returncode == 0
        assert {p.name for p in backup.iterdir()} == {
            "v1.sqlite3",
            "files",
            "manifest.json",
        }
        with sqlite3.connect(backup / "v1.sqlite3") as snapshot:
            assert snapshot.execute("SELECT action FROM audit").fetchall() == [("wal",)]
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_backup_preserves_nested_inspection_crash_leftover(server, pdf, tmp_path):
    server.stop()
    source, backup, restored = (
        server.folder / "data",
        tmp_path / "backup",
        tmp_path / "restored",
    )
    # Same basename family as inspect_archive; simulate a killed process leaving
    # an unreferenced nested-document file before its finally cleanup executes.
    name = "inspect_0123456789abcdef01234567.tmp"
    (source / "files" / name).write_bytes(pdf)
    result = backup_cli("backup", source, backup, "--writes-stopped")
    assert result.returncode == 0, result.stderr
    manifest = json.loads((backup / "manifest.json").read_text())
    assert manifest["files"][name] == {
        "size_bytes": len(pdf),
        "sha256": hashlib.sha256(pdf).hexdigest(),
    }
    result = backup_cli("restore", backup, restored)
    assert result.returncode == 0, result.stderr
    assert (restored / "files" / name).read_bytes() == pdf
