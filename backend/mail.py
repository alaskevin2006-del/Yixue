"""Environment-configured SMTP transport and offline, secret-free diagnostics."""

import argparse
from dataclasses import dataclass, field
import ipaddress
import json
import os
import re
import smtplib
import ssl
from email.message import EmailMessage

LOOPBACK = ("127.0.0.1", "localhost", "::1")


def valid_domain(value):
    return (
        len(value) <= 253
        and "." in value
        and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in value.lower().split(".")
        )
    )


def placeholder(value):
    lower = value.lower()
    return (
        "replace" in lower
        or "placeholder" in lower
        or "changeme" in lower
        or any(
            lower == d or lower.endswith("." + d)
            for d in ("example.com", "example.org", "example.net", "test", "invalid")
        )
    )


@dataclass(frozen=True)
class MailConfig:
    host: str = field(repr=False)
    port: int
    mode: str
    sender: str = field(repr=False)
    username: str = field(repr=False)
    password: str = field(repr=False)
    approved_relay: bool
    production: bool

    @classmethod
    def from_env(cls, env):
        production = env.get("YIXUE_ENV", "development") == "production"
        host = env.get("YIXUE_SMTP_HOST", "" if production else "127.0.0.1").strip()
        mode = env.get("YIXUE_SMTP_MODE", "plain").strip()
        try:
            port = int(env.get("YIXUE_SMTP_PORT", "" if production else "1025"))
        except (ValueError, TypeError):
            raise ValueError("YIXUE_SMTP_PORT must be an explicit valid port") from None
        if not 1 <= port <= 65535:
            raise ValueError("YIXUE_SMTP_PORT must be between 1 and 65535")
        if mode not in ("plain", "tls", "starttls") or (production and mode == "plain"):
            raise ValueError("YIXUE_SMTP_MODE requires tls or starttls in production")
        if not production and host not in LOOPBACK:
            raise ValueError(
                "Development SMTP must be loopback; real email is disabled"
            )
        if production:
            try:
                ipaddress.ip_address(host)
                valid_host = True
            except ValueError:
                valid_host = valid_domain(host)
            if not host or not valid_host or placeholder(host) or host in LOOPBACK:
                raise ValueError(
                    "YIXUE_SMTP_HOST requires an approved non-placeholder host"
                )
        sender = env.get(
            "YIXUE_SMTP_FROM", "" if production else "noreply@example.test"
        ).strip()
        parts = sender.split("@")
        if (
            len(parts) != 2
            or len(sender) > 254
            or not 1 <= len(parts[0]) <= 64
            or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+", parts[0])
            or parts[0].startswith(".")
            or parts[0].endswith(".")
            or ".." in parts[0]
            or not valid_domain(parts[-1])
            or (production and (placeholder(sender) or placeholder(parts[-1])))
        ):
            raise ValueError(
                "YIXUE_SMTP_FROM requires one valid bare sender email address"
            )
        username = env.get("YIXUE_SMTP_USER", "").strip()
        password = env.get("YIXUE_SMTP_PASSWORD", "")
        if bool(username) != bool(password.strip()):
            raise ValueError("SMTP username and password must be supplied together")
        relay = env.get("YIXUE_SMTP_APPROVED_RELAY", "false")
        if relay not in ("true", "false"):
            raise ValueError("YIXUE_SMTP_APPROVED_RELAY must be true or false")
        if production and not username and relay != "true":
            raise ValueError(
                "SMTP authentication is required unless an approved relay is explicitly configured"
            )
        return cls(
            host, port, mode, sender, username, password, relay == "true", production
        )


def send_code(config, recipient, code):
    msg = EmailMessage()
    msg["From"] = config.sender
    msg["To"] = recipient
    msg["Subject"] = "逸学登录验证码"
    msg.set_content("验证码：" + code + "\n五分钟内有效，仅限使用一次。")
    if config.mode == "tls":
        connection = smtplib.SMTP_SSL(
            config.host, config.port, timeout=10, context=ssl.create_default_context()
        )
    else:
        connection = smtplib.SMTP(config.host, config.port, timeout=10)
    with connection as smtp:
        if config.mode == "starttls":
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        if config.username:
            smtp.login(config.username, config.password)
        smtp.send_message(msg)


def diagnose(env):
    try:
        config = MailConfig.from_env(env)
    except ValueError as exc:
        return {
            "status": "configuration_invalid",
            "error": str(exc),
            "network_contacted": False,
            "message_sent": False,
        }, 1
    return {
        "status": "configuration_valid_not_delivery_verified",
        "environment": "production" if config.production else "development",
        "tls_mode": config.mode,
        "authentication_configured": bool(config.username),
        "approved_relay": config.approved_relay,
        "network_contacted": False,
        "message_sent": False,
    }, 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Validate current SMTP environment without DNS, connection or mail delivery"
    )
    parser.add_argument(
        "--diagnose",
        action="store_true",
        help="Offline configuration validation (the default)",
    )
    parser.parse_args()
    report, status = diagnose(os.environ)
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(status)
