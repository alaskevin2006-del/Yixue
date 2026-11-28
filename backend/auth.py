import secrets
import time
import re
import smtplib
import ssl
import os
import hmac
from urllib.parse import unquote
from email.message import EmailMessage
from fastapi import HTTPException
from .core import *


def fail(status, code, message):
    raise HTTPException(status, {"code": code, "message": message, "data": None})


def user_view(row):
    return {
        "id": row["id"],
        "email": row["email"],
        "role": row["role"],
        "display_name": row["email"].split("@")[0],
    }


def principal(request, c):
    token = request.cookies.get("yixue_session", "")
    row = c.execute(
        "SELECT users.* FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.hash=? AND sessions.expires>?",
        (digest(token), time.time()),
    ).fetchone()
    if not row:
        fail(401, "UNAUTHENTICATED", "请先登录")
    return user_view(row)


def admin(user):
    if user["role"] != "admin":
        fail(403, "FORBIDDEN", "需要管理员权限")


def send_code(email, code):
    msg = EmailMessage()
    msg["From"] = os.environ.get("YIXUE_SMTP_FROM", "noreply@example.test")
    msg["To"] = email
    msg["Subject"] = "逸学登录验证码"
    msg.set_content("验证码：" + code + "\n五分钟内有效，仅限使用一次。")
    cls = smtplib.SMTP_SSL if SMTP_MODE == "tls" else smtplib.SMTP
    with cls(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
        if SMTP_MODE == "starttls":
            smtp.starttls(context=ssl.create_default_context())
        if os.environ.get("YIXUE_SMTP_USER"):
            smtp.login(os.environ["YIXUE_SMTP_USER"], os.environ["YIXUE_SMTP_PASSWORD"])
        smtp.send_message(msg)


def start(body, request):
    email = str(body.get("email", "")).strip().lower()
    if (
        not re.fullmatch(r"[a-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[a-z0-9.-]+", email)
        or email.split("@")[-1] not in DOMAINS
        or len(email) > 254
    ):
        fail(422, "VALIDATION_ERROR", "请使用允许的校内邮箱")
    target = body.get("return_to", "/")
    if (
        not isinstance(target, str)
        or not target.startswith("/")
        or target.startswith("//")
        or "\\" in target
        or any(ord(x) < 32 for x in target)
        or unquote(target).startswith("//")
        or "\\" in unquote(target)
        or any(ord(x) < 32 for x in unquote(target))
    ):
        fail(422, "VALIDATION_ERROR", "回跳地址必须是合法站内路径")
    now = time.time()
    code = "".join(secrets.choice("0123456789") for _ in range(6))
    ident = uid("ch")
    ip = request.client.host
    with db() as c:
        recent = c.execute(
            "SELECT created FROM challenges WHERE email=? ORDER BY created DESC LIMIT 1",
            (email,),
        ).fetchone()
        if recent and now - recent[0] < 30:
            fail(429, "RATE_LIMITED", "请等待 30 秒后重发")
        count = c.execute(
            "SELECT count(*) FROM challenges WHERE ip=? AND created>?", (ip, now - 3600)
        ).fetchone()[0]
        if count >= 60:
            fail(429, "RATE_LIMITED", "请求过于频繁，请稍后再试")
        c.execute("UPDATE challenges SET consumed=1 WHERE email=?", (email,))
        c.execute(
            "INSERT INTO challenges(id,email,hash,created,expires,return_to,ip) VALUES(?,?,?,?,?,?,?)",
            (ident, email, digest(ident + code), now, now + 300, target, ip),
        )
    try:
        send_code(email, code)
    except Exception:
        with db() as c:
            c.execute("UPDATE challenges SET consumed=1 WHERE id=?", (ident,))
        fail(503, "UNAVAILABLE", "邮件发送失败，请稍后重试")
    with db() as c:
        c.execute("UPDATE challenges SET delivered=1 WHERE id=?", (ident,))
    return {
        "mode": "code",
        "challenge_id": ident,
        "expires_in": 300,
        "resend_after": 30,
    }


def verify(body, response):
    error = None
    token = secrets.token_urlsafe(32)
    with db() as c:
        row = c.execute(
            "SELECT * FROM challenges WHERE id=?", (str(body.get("challenge_id", "")),)
        ).fetchone()
        if (
            not row
            or row["consumed"]
            or not row["delivered"]
            or row["expires"] <= time.time()
        ):
            error = (400, "INVALID_CODE", "验证码已失效，请重新发送")
        elif row["attempts"] >= 5:
            error = (429, "RATE_LIMITED", "验证码尝试次数已达上限")
        elif not hmac.compare_digest(
            row["hash"], digest(row["id"] + str(body.get("code", "")))
        ):
            c.execute(
                "UPDATE challenges SET attempts=attempts+1 WHERE id=?", (row["id"],)
            )
            error = (400, "INVALID_CODE", "验证码错误")
        else:
            c.execute("UPDATE challenges SET consumed=1 WHERE id=?", (row["id"],))
            c.execute(
                "INSERT OR IGNORE INTO users(id,email,role) VALUES(?,?,?)",
                (
                    uid("u"),
                    row["email"],
                    "admin" if row["email"] in ADMIN_EMAILS else "user",
                ),
            )
            user = user_view(
                c.execute(
                    "SELECT * FROM users WHERE email=?", (row["email"],)
                ).fetchone()
            )
            c.execute(
                "INSERT INTO sessions VALUES(?,?,?)",
                (digest(token), user["id"], time.time() + 86400),
            )
    if error:
        fail(*error)
    response.set_cookie(
        "yixue_session",
        token,
        max_age=86400,
        httponly=True,
        secure=PRODUCTION,
        samesite="lax",
        path="/",
    )
    return user
