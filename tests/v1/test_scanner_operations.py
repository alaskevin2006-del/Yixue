"""The wrapper contract and real App upload transitions are separate assertions."""

import os
import subprocess
import time
from pathlib import Path

import pytest

from conftest import ROOT, PYTHON, data, fields, taxonomy, upload

WRAPPER = ROOT / "ops/scan_file.py"
MARKER = b"YIXUE_HARMLESS_CUSTOM_SIGNATURE_20261201"


@pytest.fixture
def scanner(tmp_path):
    engine = Path(
        os.environ.get(
            "YIXUE_TEST_CLAMSCAN", ROOT / ".local/tools/clamav/runtime/bin/clamscan"
        )
    )
    if not engine.is_file():
        pytest.skip("Real ClamAV required: set YIXUE_TEST_CLAMSCAN")
    database = tmp_path / "signatures"
    database.mkdir()
    (database / "harmless.ndb").write_text(
        "Yixue.Harmless.Test:0:*:" + MARKER.hex() + "\n"
    )
    config = {
        "YIXUE_SCANNER": str(WRAPPER),
        "YIXUE_CLAMSCAN": str(engine),
        "YIXUE_CLAMAV_DATABASE": str(database),
    }
    certificates = engine.parent.parent / "etc/certs"
    if certificates.is_dir():
        config["CVD_CERTS_DIR"] = str(certificates)
    return config


def test_wrapper_real_clamav_clean_signature_missing_db_and_engine(
    scanner, pdf, tmp_path
):
    clean = tmp_path / "clean.pdf"
    marked = tmp_path / "marked.pdf"
    clean.write_bytes(pdf)
    marked.write_bytes(pdf + b"\n% " + MARKER + b"\n")

    def run(path, **overrides):
        assert WRAPPER.is_file(), "scanner wrapper is not implemented"
        return subprocess.run(
            [str(WRAPPER), str(path)],
            env={**os.environ, **scanner, **overrides},
            capture_output=True,
            text=True,
            timeout=30,
        )

    assert run(clean).returncode == 0
    rejected = run(marked)
    assert rejected.returncode == 1 and "rejected" in rejected.stdout
    assert run(clean, YIXUE_CLAMAV_DATABASE=str(tmp_path / "absent")).returncode == 2
    empty = tmp_path / "empty"
    empty.mkdir()
    assert run(clean, YIXUE_CLAMAV_DATABASE=str(empty)).returncode == 2
    assert run(clean, YIXUE_CLAMSCAN=str(tmp_path / "missing-engine")).returncode == 2
    invalid = Path(scanner["YIXUE_CLAMAV_DATABASE"]) / "harmless.ndb"
    invalid.write_text("not a signature\n")
    assert run(clean).returncode == 2


def test_app_scanner_rejects_attachment_and_fails_closed(
    server, scanner, pdf, tmp_path
):
    assert WRAPPER.is_file(), "scanner wrapper is not implemented"
    server.env.update(scanner)
    server.restart()
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)
    _, clean = upload(admin, pdf)
    assert clean["status"] == "ready"
    plan, marked = upload(admin, pdf + b"\n% " + MARKER + b"\n")
    assert marked["status"] == "failed" and marked["file_id"] is None
    denied = admin.post(
        "/resources",
        json=fields(tax, plan["upload_id"]),
        headers={"Idempotency-Key": "rejected-signature"},
    )
    assert denied.status_code == 409
    for name, value in [
        ("YIXUE_CLAMAV_DATABASE", str(tmp_path / "missing-db")),
        ("YIXUE_CLAMSCAN", str(tmp_path / "missing-engine")),
        ("YIXUE_SCANNER", str(tmp_path / "missing-wrapper")),
    ]:
        server.env.update(scanner)
        server.env[name] = value
        server.restart()
        _, result = upload(admin, pdf)
        assert result["status"] == "failed" and result["file_id"] is None


@pytest.mark.parametrize("failure", ["unexpected_exit", "zero_scanned", "timeout"])
def test_wrapper_failure_injection_is_closed(tmp_path, pdf, failure):
    """Supplemental process fault injection; this is NOT evidence of real ClamAV detection."""
    engine = tmp_path / "injected_engine"
    body = {
        "unexpected_exit": "print('Scanned files: 1'); raise SystemExit(42)",
        "zero_scanned": "print('Scanned files: 0')",
        "timeout": "import time; time.sleep(60)",
    }[failure]
    engine.write_text("#!" + PYTHON + "\n" + body + "\n")
    engine.chmod(0o700)
    database = tmp_path / "db"
    database.mkdir()
    (database / "injected.ndb").write_text("unused by fault injector")
    path = tmp_path / "clean.pdf"
    path.write_bytes(pdf)
    started = time.monotonic()
    result = subprocess.run(
        [str(WRAPPER), str(path)],
        env={
            **os.environ,
            "YIXUE_CLAMSCAN": str(engine),
            "YIXUE_CLAMAV_DATABASE": str(database),
        },
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 2
    assert time.monotonic() - started < 30
