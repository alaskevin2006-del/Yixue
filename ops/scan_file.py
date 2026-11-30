#!/usr/bin/env python3
"""ClamAV adapter: 0 clean, 1 rejected, 2 unavailable. No shell or file deletion."""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def scan(path):
    engine = Path(os.environ.get("YIXUE_CLAMSCAN", ""))
    database = Path(os.environ.get("YIXUE_CLAMAV_DATABASE", ""))
    if (
        not engine.is_absolute()
        or not engine.is_file()
        or not os.access(engine, os.X_OK)
    ):
        return 2
    if (
        not database.is_absolute()
        or not database.is_dir()
        or not any(database.iterdir())
    ):
        return 2
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        return 2
    # Disable the engine's skip-as-clean time limit. The process timeout rejects instead.
    # Temporary unpacked private content is owner-only and removed on normal completion.
    with tempfile.TemporaryDirectory(prefix="yixue-scan-") as scratch:
        result = subprocess.run(
            [
                str(engine),
                "--database=" + str(database),
                "--stdout",
                "--alert-exceeds-max=yes",
                "--max-scantime=0",
                "--follow-file-symlinks=0",
                "--follow-dir-symlinks=0",
                "--tempdir=" + scratch,
                "--",
                str(path.resolve()),
            ],
            env={**os.environ, "LC_ALL": "C"},
            capture_output=True,
            text=True,
            timeout=25,
        )
    if result.returncode == 1:
        return 1
    if result.returncode != 0 or not re.search(
        r"Scanned files:\s*[1-9][0-9]*\b", result.stdout
    ):
        return 2
    return 0


def main():
    try:
        status = scan(Path(sys.argv[1])) if len(sys.argv) == 2 else 2
    except (OSError, ValueError, subprocess.SubprocessError):
        status = 2
    print({0: "clean", 1: "rejected", 2: "scanner unavailable"}[status])
    return status


if __name__ == "__main__":
    raise SystemExit(main())
