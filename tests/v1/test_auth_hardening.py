"""Domain revalidation and mail transport regressions; no external network."""

import json
import os
import sqlite3
import ssl
import secrets
import subprocess
from unittest.mock import patch

import pytest
from conftest import PYTHON, ROOT, data, complete_login


def test_student_domain_at_start_and_legacy_challenge_session(server):
    old_session = server.login("legacy@example.test")
    anonymous = server.client()
    legacy = data(
        anonymous.post("/auth/start", json={"email": "challenge@example.test"})
    )
    old_code = server.code("challenge@example.test")
    server.env["YIXUE_EMAIL_DOMAINS"] = "mail2.sysu.edu.cn"
    server.restart()
    assert old_session.get("/auth/me").status_code == 401
    assert old_session.get("/catalog").status_code == 401
    response = anonymous.post(
        "/auth/verify", json={"challenge_id": legacy["challenge_id"], "code": old_code}
    )
    assert response.status_code == 403
    with sqlite3.connect(server.folder / "data/v1.sqlite3") as c:
        assert (
            c.execute(
                "SELECT consumed FROM challenges WHERE id=?", (legacy["challenge_id"],)
            ).fetchone()[0]
            == 1
        )
        assert (
            c.execute(
                "SELECT count(*) FROM users WHERE email=?", ("challenge@example.test",)
            ).fetchone()[0]
            == 0
        )
    for address in (
        "external@example.test",
        "user@sysu.edu.cn",
        "user@mail2.sysu.edu.cn.evil.test",
        "user@evilmail2.sysu.edu.cn",
        "user@sub.mail2.sysu.edu.cn",
        "user@mail2.sysu.edu.cn@evil.test",
    ):
        response = anonymous.post("/auth/start", json={"email": address})
        assert response.status_code == 422
        assert "mail2.sysu.edu.cn" in response.json()["message"]
    challenge = data(
        anonymous.post("/auth/start", json={"email": "  NetID@MAIL2.SYSU.EDU.CN  "})
    )
    user = data(
        anonymous.post(
            "/auth/verify",
            json={
                "challenge_id": challenge["challenge_id"],
                "code": server.code("netid@mail2.sysu.edu.cn"),
            },
        )
    )
    user = complete_login(anonymous, user)
    assert user["email"] == "netid@mail2.sysu.edu.cn"
    assert data(anonymous.get("/auth/me"))["email"] == user["email"]


def production_env():
    return {
        "YIXUE_ENV": "production",
        "YIXUE_SMTP_HOST": "smtp.config-only-provider.cn",
        "YIXUE_SMTP_PORT": "465",
        "YIXUE_SMTP_MODE": "tls",
        "YIXUE_SMTP_FROM": "noreply@config-only-sender.cn",
        "YIXUE_SMTP_USER": "test-operator",
        "YIXUE_SMTP_PASSWORD": secrets.token_urlsafe(24),
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"YIXUE_SMTP_HOST": ""},
        {"YIXUE_SMTP_HOST": "REPLACE_WITH_APPROVED_SMTP_HOST"},
        {"YIXUE_SMTP_HOST": "smtp.example.com"},
        {"YIXUE_SMTP_FROM": ""},
        {"YIXUE_SMTP_FROM": "sender@example.com"},
        {"YIXUE_SMTP_FROM": "Name <sender@example.test>"},
        {"YIXUE_SMTP_FROM": "bad\r\nBcc: x@y.test"},
        {"YIXUE_SMTP_PASSWORD": ""},
        {"YIXUE_SMTP_USER": ""},
        {"YIXUE_SMTP_USER": "", "YIXUE_SMTP_PASSWORD": ""},
        {"YIXUE_SMTP_MODE": "plain"},
        {"YIXUE_SMTP_PORT": "0"},
    ],
)
def test_production_mail_configuration_fails_closed(changes):
    from backend.mail import MailConfig

    with pytest.raises(ValueError):
        MailConfig.from_env({**production_env(), **changes})


def test_relay_requires_explicit_approval_and_no_partial_credentials():
    from backend.mail import MailConfig

    env = {
        **production_env(),
        "YIXUE_SMTP_USER": "",
        "YIXUE_SMTP_PASSWORD": "",
        "YIXUE_SMTP_APPROVED_RELAY": "true",
    }
    assert MailConfig.from_env(env).username == ""
    with pytest.raises(ValueError):
        MailConfig.from_env({**env, "YIXUE_SMTP_USER": "incomplete"})
    with pytest.raises(ValueError):
        MailConfig.from_env({**env, "YIXUE_SMTP_APPROVED_RELAY": "yes"})
    with pytest.raises(ValueError):
        MailConfig.from_env({"YIXUE_SMTP_HOST": "smtp.config-only-provider.cn"})


@pytest.mark.parametrize("mode", ["tls", "starttls"])
def test_mail_tls_context_validates_certificate_and_hostname(mode):
    from backend.mail import MailConfig, send_code

    cfg = MailConfig.from_env({**production_env(), "YIXUE_SMTP_MODE": mode})
    with patch("backend.mail.smtplib.SMTP_SSL") as implicit, patch(
        "backend.mail.smtplib.SMTP"
    ) as explicit:
        send_code(cfg, "synthetic@example.test", "generated-test-code")
        adapter = implicit if mode == "tls" else explicit
        connection = adapter.return_value.__enter__.return_value
        context = (
            adapter.call_args.kwargs["context"]
            if mode == "tls"
            else connection.starttls.call_args.kwargs["context"]
        )
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        connection.login.assert_called_once_with(cfg.username, cfg.password)
        connection.send_message.assert_called_once()


def test_diagnostic_does_not_connect_or_print_secrets():
    env = {k: v for k, v in os.environ.items() if not k.startswith("YIXUE_")}
    env.update(production_env())
    # Synthetic configuration only: the diagnostic must not resolve or connect to this host.
    result = subprocess.run(
        [PYTHON, "-m", "backend.mail", "--diagnose"],
        cwd=ROOT,
        env={**env, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["network_contacted"] is False and report["message_sent"] is False
    assert report["status"] == "configuration_valid_not_delivery_verified"
    for value in (
        env["YIXUE_SMTP_PASSWORD"],
        "test-operator",
        "noreply@config-only-sender.cn",
        "smtp.config-only-provider.cn",
    ):
        assert value not in result.stdout + result.stderr
    result = subprocess.run(
        [PYTHON, "-m", "backend.mail", "--diagnose"],
        cwd=ROOT,
        env={**env, "YIXUE_SMTP_PASSWORD": ""},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "test-operator" not in result.stdout + result.stderr


@pytest.fixture
def local_certificate(tmp_path):
    config = tmp_path / "openssl.cnf"
    config.write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=localhost\n[ext]\nsubjectAltName=DNS:localhost\nbasicConstraints=critical,CA:TRUE\nkeyUsage=digitalSignature,keyEncipherment,keyCertSign\nextendedKeyUsage=serverAuth\n"
    )
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-config",
            str(config),
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    key.chmod(0o600)
    return cert, key


@pytest.mark.parametrize("mode", ["tls", "starttls"])
@pytest.mark.parametrize("case", ["trusted", "untrusted", "hostname_mismatch"])
def test_real_loopback_smtp_tls(local_certificate, monkeypatch, mode, case):
    from aiosmtpd.controller import Controller
    from backend.mail import MailConfig, send_code
    from conftest import port

    cert, key = local_certificate
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(str(cert), str(key))
    messages = []

    class Sink:
        async def handle_DATA(self, server, session, envelope):
            messages.append(envelope.content)
            return "250 Accepted in isolated TLS sink"

    number = port()
    settings = (
        {"ssl_context": tls}
        if mode == "tls"
        else {"tls_context": tls, "require_starttls": True}
    )
    sink = Controller(Sink(), hostname="127.0.0.1", port=number, **settings)
    sink.start()
    try:
        # Trust the ephemeral CA only in this client context, never in the OS store.
        default_context = ssl.create_default_context

        def isolated_context():
            context = default_context()
            if case != "untrusted":
                context.load_verify_locations(cafile=str(cert))
            return context

        monkeypatch.setattr("backend.mail.ssl.create_default_context", isolated_context)
        config = MailConfig.from_env(
            {
                "YIXUE_SMTP_HOST": (
                    "127.0.0.1" if case == "hostname_mismatch" else "localhost"
                ),
                "YIXUE_SMTP_PORT": str(number),
                "YIXUE_SMTP_MODE": mode,
            }
        )
        if case == "trusted":
            send_code(config, "synthetic@example.test", "runtime-generated-content")
            assert len(messages) == 1
        else:
            with pytest.raises(ssl.SSLCertVerificationError):
                send_code(config, "synthetic@example.test", "never-delivered")
            assert not messages
    finally:
        sink.stop()


def test_production_default_domain_and_forbidden_test_domain(tmp_path):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("YIXUE_")}
    configured = {
        **clean,
        **production_env(),
        "PYTHONDONTWRITEBYTECODE": "1",
        "YIXUE_DATA_DIR": str(tmp_path / "production-config-only"),
        "YIXUE_ORIGINS": "https://config-only-frontend.cn",
        "YIXUE_SCANNER": "/configured-but-not-executed/scanner",
    }
    result = subprocess.run(
        [
            PYTHON,
            "-c",
            'from backend.core import DOMAINS; assert DOMAINS == ["mail2.sysu.edu.cn"]',
        ],
        cwd=ROOT,
        env=configured,
        capture_output=True,
    )
    assert result.returncode == 0
    result = subprocess.run(
        [PYTHON, "-c", "import backend.core"],
        cwd=ROOT,
        env={**configured, "YIXUE_EMAIL_DOMAINS": "example.test"},
        capture_output=True,
    )
    assert result.returncode != 0
