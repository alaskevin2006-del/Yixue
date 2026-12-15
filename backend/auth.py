import secrets
import time
import hmac
from urllib.parse import unquote, urlsplit
import posixpath
import unicodedata
from fastapi import HTTPException
from .core import *
from .identity import normalize_email, STUDENT_MESSAGE
from .mail import send_code as deliver_code


def fail(status, code, message):
    raise HTTPException(status, {"code": code, "message": message, "data": None})


def user_view(row):
    return {
        "id": row["id"],
        "email": row["email"],
        "role": row["role"],
        "display_name": row["display_name"] or row["email"].split("@")[0],
    }


def principal(request, c):
    token = request.cookies.get("yixue_session", "")
    row = c.execute(
        "SELECT users.* FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.hash=? AND sessions.expires>?",
        (digest(token), time.time()),
    ).fetchone()
    if not row or not row["active"]:
        fail(401, "UNAUTHENTICATED", "请先登录")
    try:
        normalize_email(row["email"], DOMAINS)
    except ValueError:
        fail(401, "UNAUTHENTICATED", STUDENT_MESSAGE)
    return user_view(row)


def admin(user):
    if user["role"] != "admin":
        fail(403, "FORBIDDEN", "需要管理员权限")


def send_code(email, code):
    deliver_code(MAIL_CONFIG, email, code)


def require_email_login():
    if not EMAIL_LOGIN:
        fail(404, "NOT_FOUND", "当前仅支持管理员分配的密码登录")


def start(body, request):
    require_email_login()
    try:
        email = normalize_email(body.get("email"), DOMAINS)
    except ValueError:
        fail(422, "VALIDATION_ERROR", STUDENT_MESSAGE)
    target = safe_return_to(body.get("return_to", "/"), strict=True)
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


def verify(body, request, response):
    require_email_login()
    error = None
    result = None
    with db() as c:
        row = c.execute(
            "SELECT * FROM challenges WHERE id=?", (str(body.get("challenge_id", "")),)
        ).fetchone()
        try:
            admitted_email = normalize_email(row["email"], DOMAINS) if row else None
        except ValueError:
            admitted_email = None
        if row and admitted_email is None:
            c.execute("UPDATE challenges SET consumed=1 WHERE id=?", (row["id"],))
            error = (403, "FORBIDDEN", STUDENT_MESSAGE)
        elif (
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
            existing = c.execute(
                "SELECT * FROM users WHERE email=?", (admitted_email,)
            ).fetchone()
            target = safe_return_to(row["return_to"])
            # Switching identity after OTP retires the previous session/pending grant.
            c.execute(
                "DELETE FROM sessions WHERE hash=?",
                (digest(request.cookies.get("yixue_session", "")),),
            )
            c.execute(
                "UPDATE pending_registrations SET consumed=1 WHERE hash=?",
                (digest(request.cookies.get("yixue_registration", "")),),
            )
            response.delete_cookie("yixue_registration", path="/api/v1/auth")
            if existing and not existing["active"]:
                error = (403, "FORBIDDEN", "账号暂不可用")
            elif existing:
                issue_session(c, existing["id"], request, response)
                result = {
                    "status": "authenticated",
                    "user": user_view(existing),
                    "return_to": target,
                }
            else:
                pending = secrets.token_urlsafe(32)
                c.execute(
                    "INSERT INTO pending_registrations(hash,email,expires,return_to) VALUES(?,?,?,?)",
                    (digest(pending), admitted_email, time.time() + 600, target),
                )
                response.delete_cookie("yixue_session", path="/")
                response.set_cookie(
                    "yixue_registration",
                    pending,
                    max_age=600,
                    httponly=True,
                    secure=SECURE_COOKIES,
                    samesite="lax",
                    path="/api/v1/auth",
                )
                result = {"status": "registration_required", "return_to": target}
    if error:
        fail(*error)
    return result


def safe_return_to(value, strict=False):
    try:
        if not isinstance(value, str) or len(value) > 2048:
            raise ValueError()
        decoded = unquote(unquote(value))
        if (
            not value.startswith("/")
            or decoded.startswith("//")
            or "\\" in decoded
            or any(ord(char) < 32 for char in decoded)
        ):
            raise ValueError()
        parsed = urlsplit(value)
        if parsed.netloc or parsed.scheme:
            raise ValueError()
        if posixpath.normpath(unquote(parsed.path)) in ("/login", "/register"):
            return "/"
        return value
    except ValueError:
        if strict:
            fail(422, "VALIDATION_ERROR", "回跳地址必须是合法站内路径")
        return "/"


def issue_session(c, user_id, request, response):
    token = secrets.token_urlsafe(32)
    c.execute(
        "DELETE FROM sessions WHERE hash=?",
        (digest(request.cookies.get("yixue_session", "")),),
    )
    c.execute(
        "INSERT INTO sessions VALUES(?,?,?)",
        (digest(token), user_id, time.time() + 86400),
    )
    response.set_cookie(
        "yixue_session",
        token,
        max_age=86400,
        httponly=True,
        secure=SECURE_COOKIES,
        samesite="lax",
        path="/",
    )


def pending_registration(c, request):
    row = c.execute(
        "SELECT * FROM pending_registrations WHERE hash=?",
        (digest(request.cookies.get("yixue_registration", "")),),
    ).fetchone()
    if not row or row["expires"] <= time.time():
        fail(401, "REGISTRATION_REQUIRED", "注册凭据已失效，请重新验证邮箱")
    if row["consumed"]:
        fail(409, "REGISTRATION_CONSUMED", "注册已完成，请登录或刷新页面")
    try:
        email = normalize_email(row["email"], DOMAINS)
    except ValueError:
        fail(403, "FORBIDDEN", STUDENT_MESSAGE)
    return row, email


def registration_info(request):
    require_email_login()
    with db() as c:
        row, email = pending_registration(c, request)
        return {
            "email": email,
            "suggested_display_name": email.split("@")[0][:30],
            "return_to": safe_return_to(row["return_to"]),
            "expires_in": max(0, int(row["expires"] - time.time())),
        }


def register(body, request, response):
    require_email_login()
    with db() as c:
        row, email = pending_registration(c, request)
        if set(body) != {"display_name"}:
            fail(422, "VALIDATION_ERROR", "注册只需填写昵称，不能指定邮箱或角色")
        name = body.get("display_name")
        if (
            not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 30
            or any(unicodedata.category(char).startswith("C") for char in name)
        ):
            fail(422, "VALIDATION_ERROR", "昵称应为1至30个字符，不能包含控制字符")
        existing = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if existing and not existing["active"]:
            fail(403, "FORBIDDEN", "账号暂不可用")
        if not existing:
            c.execute(
                "INSERT INTO users(id,email,role,display_name) VALUES(?,?,?,?)",
                (
                    uid("u"),
                    email,
                    "admin" if AUTH_MODE == "email" and email in ADMIN_EMAILS else "user",
                    name.strip(),
                ),
            )
            existing = c.execute(
                "SELECT * FROM users WHERE email=?", (email,)
            ).fetchone()
        c.execute(
            "UPDATE pending_registrations SET consumed=1 WHERE hash=?", (row["hash"],)
        )
        issue_session(c, existing["id"], request, response)
        response.delete_cookie("yixue_registration", path="/api/v1/auth")
        return {
            "status": "authenticated",
            "user": user_view(existing),
            "return_to": safe_return_to(row["return_to"]),
        }
