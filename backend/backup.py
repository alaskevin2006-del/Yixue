"""Offline SQLite + private-file snapshot. Never imports core or starts the App."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from .runtime_lock import acquire


def regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected regular file: " + path.name)
    return path


def metadata(path):
    digest = hashlib.sha256()
    with regular(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"size_bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def private_files(folder):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("expected private files directory")
    result = {}
    for path in sorted(folder.iterdir()):
        # Preserve both upload fragments and nested-inspection crash leftovers.
        if not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.(?:part|tmp))?", path.name):
            raise ValueError("invalid private filename")
        result[path.name] = metadata(path)
    return result


def readonly(path):
    return sqlite3.connect(regular(path).resolve().as_uri() + "?mode=ro", uri=True)


def check_database(path, files):
    conn = readonly(path)
    try:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity mismatch")
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("SQLite foreign key mismatch")
        uploads = {
            ident: json.loads(raw)
            for ident, raw in conn.execute(
                "SELECT id,data FROM objects WHERE kind='upload'"
            )
        }
        for (raw,) in conn.execute("SELECT data FROM objects WHERE kind='resource'"):
            for ident in json.loads(raw).get("file_ids", []):
                if ident not in files or ident not in uploads:
                    raise ValueError("missing attachment: " + ident)
                if uploads[ident]["status"] != "ready":
                    raise ValueError("resource attachment is not ready")
        for ident, upload in uploads.items():
            if upload["status"] == "ready":
                if ident not in files:
                    raise ValueError("missing attachment: " + ident)
                if files[ident]["size_bytes"] != upload["size_bytes"]:
                    raise ValueError("attachment size mismatch: " + ident)
                expected = upload.get("expected_sha256")
                if expected and files[ident]["sha256"] != expected:
                    raise ValueError("attachment SHA256 mismatch: " + ident)
    finally:
        conn.close()


def copy_private(source, target):
    with regular(source).open("rb") as incoming, target.open("xb") as outgoing:
        os.chmod(target, 0o600)
        shutil.copyfileobj(incoming, outgoing)
        outgoing.flush()
        os.fsync(outgoing.fileno())


def disjoint(source, target):
    if source == target or source in target.parents or target in source.parents:
        raise ValueError("source and destination must be separate directories")
    if target.exists() or target.is_symlink():
        raise ValueError("destination must be a NEW directory")


def backup(source, target, writes_stopped):
    if not writes_stopped:
        raise ValueError("stop all writers, then supply --writes-stopped")
    disjoint(source, target)
    with acquire(source, exclusive=True):
        if (source / ".restore-in-progress").exists():
            raise ValueError("incomplete restore cannot be backed up")
        files = private_files(source / "files")
        check_database(source / "v1.sqlite3", files)
        target.mkdir(mode=0o700)
        (target / "files").mkdir(mode=0o700)
        # SQLite's backup API also includes committed WAL contents.
        original = readonly(source / "v1.sqlite3")
        snapshot = sqlite3.connect(target / "v1.sqlite3")
        try:
            os.chmod(target / "v1.sqlite3", 0o600)
            original.backup(snapshot)
            # A standalone snapshot must not require WAL/SHM sidecars. This affects
            # only the new backup database; the source journal mode is unchanged.
            if snapshot.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                raise ValueError("could not make standalone SQLite snapshot")
        finally:
            snapshot.close()
            original.close()
        # Some SQLite builds leave the new snapshot's unused shared-memory file
        # after leaving WAL mode. No connection to this private snapshot remains.
        (target / "v1.sqlite3-shm").unlink(missing_ok=True)
        if (target / "v1.sqlite3-wal").exists():
            raise ValueError("snapshot unexpectedly requires a WAL sidecar")
        for name in files:
            copy_private(source / "files" / name, target / "files" / name)
        if private_files(target / "files") != files:
            raise ValueError("copied attachment mismatch")
        check_database(target / "v1.sqlite3", files)
        manifest = {
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "database": metadata(target / "v1.sqlite3"),
            "files": files,
        }
        with (target / "manifest.json").open("x") as out:
            os.chmod(target / "manifest.json", 0o600)
            json.dump(manifest, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        return manifest


def validate(source):
    manifest = json.loads(regular(source / "manifest.json").read_text())
    if manifest.get("version") != 1:
        raise ValueError("unsupported backup version")
    if {p.name for p in source.iterdir()} != {"manifest.json", "v1.sqlite3", "files"}:
        raise ValueError("backup members mismatch")
    if metadata(source / "v1.sqlite3") != manifest["database"]:
        raise ValueError("database checksum mismatch")
    files = private_files(source / "files")
    if files != manifest["files"]:
        raise ValueError("attachment manifest mismatch")
    check_database(source / "v1.sqlite3", files)
    return manifest


def restore(source, target):
    disjoint(source, target)
    manifest = validate(source)  # Reject corrupt input before creating destination.
    target.mkdir(mode=0o700)
    marker = target / ".restore-in-progress"
    marker.touch(mode=0o600, exist_ok=False)
    with acquire(target, exclusive=True):
        (target / "files").mkdir(mode=0o700)
        copy_private(source / "v1.sqlite3", target / "v1.sqlite3")
        for name in manifest["files"]:
            copy_private(source / "files" / name, target / "files" / name)
        if (
            metadata(target / "v1.sqlite3") != manifest["database"]
            or private_files(target / "files") != manifest["files"]
        ):
            raise ValueError("restored content mismatch")
        check_database(target / "v1.sqlite3", manifest["files"])
        marker.unlink()  # Any interrupted restore remains unstartable.
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "restore", "verify"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, nargs="?")
    parser.add_argument("--writes-stopped", action="store_true")
    args = parser.parse_args()
    try:
        source = args.source.resolve()
        if args.operation == "verify":
            result = validate(source)
        else:
            if args.destination is None:
                parser.error("destination is required")
            if args.destination.is_symlink():
                raise ValueError("destination must be a NEW directory")
            target = args.destination.resolve()
            result = (
                backup(source, target, args.writes_stopped)
                if args.operation == "backup"
                else restore(source, target)
            )
        print(
            json.dumps(
                {
                    "status": "ok",
                    "operation": args.operation,
                    "files": len(result["files"]),
                    "database": result["database"],
                }
            )
        )
        return 0
    except (
        OSError,
        ValueError,
        RuntimeError,
        sqlite3.Error,
        KeyError,
        TypeError,
    ) as exc:
        print("Operation refused: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
