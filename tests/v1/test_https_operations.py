"""Real Caddy TLS + built frontend + App, isolated CA and harmless ClamAV DB."""

import base64
import hashlib
import json
import os
import re
import ssl
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright, expect

from conftest import ROOT, data, fields, port, taxonomy, upload
from test_scanner_operations import scanner, MARKER


def test_local_https_same_origin_production_app_and_failure_boundaries(
    server, scanner, pdf, tmp_path
):
    caddy = Path(os.environ.get("YIXUE_TEST_CADDY", ROOT / ".local/tools/caddy/caddy"))
    if not caddy.is_file():
        pytest.skip("Real Caddy required: set YIXUE_TEST_CADDY")
    assert (ROOT / "frontend/dist/index.html").is_file(), "Build frontend first"
    config = ROOT / "ops/Caddyfile.local"
    assert config.is_file(), "same-origin HTTPS configuration is not implemented"
    origin = "https://localhost:" + str(port())
    env = {
        **os.environ,
        "YIXUE_LOCAL_ADDRESS": origin,
        "YIXUE_FRONTEND_DIST": str(ROOT / "frontend/dist"),
        "YIXUE_UPSTREAM": server.url,
        "XDG_DATA_HOME": str(tmp_path / "caddy-data"),
        "XDG_CONFIG_HOME": str(tmp_path / "caddy-config"),
    }
    address = "ops-admin@mail2.sysu.edu.cn"  # Synthetic; sent only to loopback sink.
    server.env.update(scanner)
    server.env.update(
        YIXUE_ORIGINS=origin,
        YIXUE_EMAIL_DOMAINS="mail2.sysu.edu.cn",
        YIXUE_ADMIN_EMAILS=address,
    )
    server.restart()
    with (tmp_path / "caddy.log").open("w") as log:
        proxy = subprocess.Popen(
            [str(caddy), "run", "--config", str(config)],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=log,
        )
        try:
            root_ca = tmp_path / "caddy-data/caddy/pki/authorities/local/root.crt"
            for _ in range(100):
                if root_ca.is_file():
                    try:
                        context = ssl.create_default_context(cafile=str(root_ca))
                        if (
                            httpx.get(
                                origin + "/healthz", verify=context, trust_env=False
                            ).status_code
                            == 200
                        ):
                            break
                    except httpx.HTTPError:
                        pass
                assert proxy.poll() is None, (tmp_path / "caddy.log").read_text()
                time.sleep(0.1)
            else:
                pytest.fail((tmp_path / "caddy.log").read_text())
            # No system trust installation or global ignore-certificate-errors.
            with pytest.raises(httpx.ConnectError):
                httpx.get(origin + "/healthz", trust_env=False)
            with httpx.Client(
                base_url=origin + "/api/v1",
                verify=context,
                trust_env=False,
                timeout=30,
                headers={"Origin": origin},
            ) as client:
                challenge = data(
                    client.post(
                        "/auth/start",
                        json={"email": address, "return_to": "/resources"},
                    )
                )
                verified = data(
                    client.post(
                        "/auth/verify",
                        json={
                            "challenge_id": challenge["challenge_id"],
                            "code": server.code(address),
                        },
                    )
                )
                assert verified["status"] == "registration_required"
                mail_count = len(list((server.folder / "mail").glob("*.eml")))
                assert mail_count == 1
                # The local OTP supplies a pending grant. Production mode issues the
                # actual Secure session and handles uploads; SMTP is NEVER contacted.
                server.env.update(
                    YIXUE_ENV="production",
                    YIXUE_SMTP_MODE="tls",
                    YIXUE_SMTP_PORT="465",
                    YIXUE_SMTP_HOST="smtp.config-only-provider.cn",
                    YIXUE_SMTP_FROM="ops@config-only-provider.cn",
                    YIXUE_SMTP_APPROVED_RELAY="true",
                )
                server.restart()
                registration = client.post(
                    "/auth/register", json={"display_name": "HTTPS 隔离管理员"}
                )
                assert data(registration)["user"]["role"] == "admin"
                session_header = next(
                    h
                    for h in registration.headers.get_list("set-cookie")
                    if h.startswith("yixue_session=")
                )
                assert (
                    "Secure" in session_header
                    and "HttpOnly" in session_header
                    and "SameSite=lax" in session_header
                )
                tax = taxonomy(client)
                _, clean = upload(client, pdf)
                assert clean["status"] == "ready"
                resource = data(
                    client.post(
                        "/resources",
                        json=fields(tax, clean["file_id"]),
                        headers={"Idempotency-Key": "https-ops"},
                    ),
                    201,
                )
                _, rejected = upload(client, pdf + b"\n% " + MARKER + b"\n")
                assert rejected["status"] == "failed"
                health = httpx.get(origin + "/healthz", verify=context, trust_env=False)
                assert health.json() == {"status": "ok", "environment": "production"}
                unknown = client.get("/does-not-exist")
                assert (
                    unknown.status_code == 404
                    and "application/json" in unknown.headers["content-type"]
                )
                assert "<!doctype" not in unknown.text.lower()
                assert (
                    client.post(
                        "/auth/logout",
                        json={},
                        headers={"Origin": "https://foreign.invalid"},
                    ).status_code
                    == 403
                )
                grant = data(
                    client.get(
                        "/files/" + clean["file_id"] + "/preview",
                        params={"resource_id": resource["id"]},
                    )
                )
                assert client.get(grant["url"].removeprefix("/api/v1")).content == pdf
                for path in (
                    "/assets/missing.js",
                    "/files/" + clean["file_id"],
                    "/v1.sqlite3",
                    "/.env",
                    "/mockServiceWorker.js",
                ):
                    assert (
                        httpx.get(
                            origin + path, verify=context, trust_env=False
                        ).status_code
                        == 404
                    )
                deep_link = origin + "/resources/" + resource["id"]
                html = httpx.get(deep_link, verify=context, trust_env=False)
                assert (
                    html.status_code == 200
                    and "text/html" in html.headers["content-type"]
                )
                # Pin only this disposable server key in Chromium. HTTPX independently
                # verifies the CA chain and hostname above.
                cert = next(
                    (tmp_path / "caddy-data/caddy/certificates/local/localhost").glob(
                        "*.crt"
                    )
                )
                public = subprocess.check_output(
                    ["openssl", "x509", "-in", str(cert), "-pubkey", "-noout"]
                )
                der = subprocess.run(
                    ["openssl", "pkey", "-pubin", "-outform", "DER"],
                    input=public,
                    capture_output=True,
                    check=True,
                ).stdout
                spki = base64.b64encode(hashlib.sha256(der).digest()).decode()
                with sync_playwright() as p:
                    browser = p.chromium.launch(
                        args=["--ignore-certificate-errors-spki-list=" + spki]
                    )
                    try:
                        for viewport in (
                            {"width": 1440, "height": 1000},
                            {"width": 390, "height": 844},
                        ):
                            browser_context = browser.new_context(
                                viewport=viewport, service_workers="block"
                            )
                            session = next(
                                c
                                for c in client.cookies.jar
                                if c.name == "yixue_session"
                            )
                            browser_context.add_cookies(
                                [
                                    {
                                        "name": session.name,
                                        "value": session.value,
                                        "url": origin,
                                        "secure": True,
                                        "httpOnly": True,
                                        "sameSite": "Lax",
                                    }
                                ]
                            )
                            page = browser_context.new_page()
                            errors, api_calls = [], []
                            page.on("pageerror", lambda exc: errors.append(str(exc)))
                            page.on(
                                "response",
                                lambda r: (
                                    api_calls.append(r.url)
                                    if "/api/v1/" in r.url
                                    else None
                                ),
                            )
                            page.goto(deep_link)
                            expect(
                                page.get_by_role("heading", name=resource["title"])
                            ).to_be_visible()
                            page.reload()
                            expect(
                                page.get_by_role("heading", name=resource["title"])
                            ).to_be_visible()
                            page.get_by_role(
                                "link", name="在线阅读", exact=True
                            ).first.click()
                            expect(
                                page.get_by_role("img", name="PDF 第 1 页")
                            ).to_be_visible(timeout=15000)
                            assert api_calls and all(
                                url.startswith(origin + "/api/v1/") for url in api_calls
                            )
                            assert not errors, errors
                            browser_context.close()
                    finally:
                        browser.close()
                server.restart()
                assert (
                    data(client.get("/resources/" + resource["id"]))["title"]
                    == resource["title"]
                )
                assert len(list((server.folder / "mail").glob("*.eml"))) == mail_count
                server.stop()
                for path in ("/healthz", "/api/v1/resources"):
                    down = httpx.get(origin + path, verify=context, trust_env=False)
                    assert down.status_code == 502
                    assert down.json()["code"] == "UPSTREAM_UNAVAILABLE"
                    assert down.headers["cache-control"] == "no-store"
                assert (
                    httpx.get(deep_link, verify=context, trust_env=False).status_code
                    == 200
                )
                evidence = {
                    "tls_ca_verified": True,
                    "untrusted_ca_rejected": True,
                    "production_app": True,
                    "secure_session": True,
                    "desktop_mobile_deeplink_pdf": True,
                    "same_origin_api": True,
                    "private_paths_404": True,
                    "api_404_json": True,
                    "upstream_down_502_json": True,
                    "restart_persistence": True,
                    "scanner_clean_ready_marker_failed": True,
                    "smtp": "one development loopback delivery; production not contacted",
                    "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
                }
                (tmp_path / "https-result.json").write_text(
                    json.dumps(evidence, indent=2) + "\n"
                )
        finally:
            proxy.terminate()
            proxy.wait(timeout=10)
