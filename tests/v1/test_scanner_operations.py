"""The wrapper contract and real App upload transitions are separate assertions."""

import os
import subprocess
import time
import io
import hashlib
import json
import zipfile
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


@pytest.mark.parametrize(
    "case,limits,diagnostic",
    [
        (
            "outer_file_size",
            ["--max-filesize=1024"],
            "Heuristics.Limits.Exceeded.MaxFileSize",
        ),
        (
            "inner_expansion",
            ["--max-filesize=1048576", "--max-scansize=6000"],
            "Heuristics.Limits.Exceeded.MaxScanSize",
        ),
    ],
)
def test_real_clamav_zip_limits_reject_app_publication(
    server, scanner, tmp_path, case, limits, diagnostic
):
    """Real engine limits on benign text; no production scanner parameter interface."""
    text = "\n".join(
        hashlib.sha256(str(i).encode()).hexdigest() for i in range(128)
    ).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("benign.txt", text)
    content = buffer.getvalue()
    assert MARKER not in content and MARKER not in text
    assert 1024 < len(content) < 6000 < len(text) < 1048576
    assert len(text) < len(content) * 100  # Below App's archive expansion guard.
    server.env.update(scanner)
    server.restart()
    admin = server.login("admin@example.test")
    tax = taxonomy(admin)

    def upload_zip():
        plan = data(
            admin.post(
                "/uploads/presign",
                json={
                    "filename": "benign.zip",
                    "size_bytes": len(content),
                    "content_type": "application/zip",
                },
            )
        )
        response = admin.put(
            plan["url"].removeprefix("/api/v1"),
            content=content,
            headers=plan["headers"],
        )
        assert response.status_code == 200
        return plan, data(
            admin.post("/uploads/" + plan["upload_id"] + "/complete", json={})
        )

    # Identical bytes pass structural checks and the actual scanner at normal limits.
    _, normal = upload_zip()
    assert normal["status"] == "ready"
    data(
        admin.post(
            "/resources",
            json=fields(tax, normal["file_id"]),
            headers={"Idempotency-Key": "normal-limit-control"},
        ),
        201,
    )
    launcher = tmp_path / "low_limit_engine"
    engine_log = tmp_path / "real-engine.jsonl"
    launcher.write_text(
        "#!"
        + PYTHON
        + "\n"
        + "import sys, subprocess, json, hashlib\nfrom pathlib import Path\n"
        + "engine = "
        + repr(scanner["YIXUE_CLAMSCAN"])
        + "\n"
        + "limits = "
        + repr(limits)
        + "\n"
        + "r = subprocess.run([engine, '--archive-verbose', *limits, *sys.argv[1:]], capture_output=True, text=True)\n"
        + "p = Path(sys.argv[-1])\n"
        + "record = {'exit_code': r.returncode, 'limits': limits, 'alert_exceeds_max': '--alert-exceeds-max=yes' in sys.argv, 'input_bytes': p.stat().st_size, 'input_sha256': hashlib.sha256(p.read_bytes()).hexdigest(), 'stdout': r.stdout.replace(str(p), '<input>'), 'stderr': r.stderr.replace(str(p), '<input>')}\n"
        + "with open("
        + repr(str(engine_log))
        + ", 'a') as out: out.write(json.dumps(record) + '\\n')\n"
        + "sys.stdout.write(r.stdout); sys.stderr.write(r.stderr); raise SystemExit(r.returncode)\n"
    )
    launcher.chmod(0o700)
    server.env["YIXUE_CLAMSCAN"] = str(launcher)
    server.restart()
    plan, failed = upload_zip()
    calls = [json.loads(line) for line in engine_log.read_text().splitlines()]
    assert len(calls) == 1  # Demonstrates App actually reached the scanner on the ZIP.
    call = calls[0]
    assert call["input_sha256"] == hashlib.sha256(content).hexdigest()
    assert call["input_bytes"] == len(content) and call["alert_exceeds_max"]
    assert call["exit_code"] != 0 and diagnostic + " FOUND" in call["stdout"]
    if case == "inner_expansion":
        assert "ZIP:benign.txt: " + diagnostic + " FOUND" in call["stdout"]
        assert "MaxFileSize FOUND" not in call["stdout"]
    else:
        assert "MaxScanSize FOUND" not in call["stdout"]
    assert failed["status"] == "failed" and failed["file_id"] is None
    denied = admin.post(
        "/resources",
        json=fields(tax, plan["upload_id"]),
        headers={"Idempotency-Key": "limited-" + case},
    )
    assert denied.status_code == 409
    assert denied.json()["code"] == "UPLOAD_NOT_READY"
    (tmp_path / "scanner-limit-result.json").write_text(
        json.dumps(
            {
                "case": case,
                "zip_bytes": len(content),
                "member_bytes": len(text),
                "normal_limit_app_status": normal["status"],
                "normal_limit_publish_status": 201,
                "limited_app_status": failed["status"],
                "limited_publish_status": denied.status_code,
                "limited_publish_code": denied.json()["code"],
                "real_engine": call,
            },
            indent=2,
        )
        + "\n"
    )
