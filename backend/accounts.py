"""Password authentication and administrator-managed campus accounts."""

import argparse
import hashlib
import hmac
import json
import os
import secrets
import time
import unicodedata

from . import auth
from .core import DOMAINS, PASSWORD_LOGIN, audit, db, digest, uid
from .domain import page
from .identity import STUDENT_MESSAGE, normalize_email

ITERATIONS = 600_000
LEGACY_ITERATIONS = 200_000
WINDOW = 300
PER_ACCOUNT = 8
PER_IP = 100
MAX_BATCH = 20
INVALID_CREDENTIALS = "邮箱或密码错误，或账号暂不可用"


def require_password_login():
    if not PASSWORD_LOGIN:
        auth.fail(404, "NOT_FOUND", "当前未启用密码登录")


def encode_hash(iterations, salt, result):
    return f"pbkdf2_sha256${iterations}${salt.hex()}${result.hex()}"


def derive(password, salt, iterations):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)


def hash_password(password):
    salt = secrets.token_bytes(16)
    return encode_hash(ITERATIONS, salt, derive(password, salt, ITERATIONS))


def verify_password(password, stored):
    if not stored:
        derive(password, bytes(16), ITERATIONS)
        return False
    algorithm, rounds, salt, result = stored.split("$")
    iterations = int(rounds)
    if algorithm != "pbkdf2_sha256" or iterations not in (
        ITERATIONS,
        LEGACY_ITERATIONS,
    ):
        return False
    return hmac.compare_digest(
        derive(password, bytes.fromhex(salt), iterations), bytes.fromhex(result)
    )


def password_input(value, minimum=1):
    return (
        isinstance(value, str)
        and minimum <= len(value) <= 128
        and not any(unicodedata.category(char).startswith("C") for char in value)
    )


def account_row(c, *, email):
    return c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()


def reserve_attempt(email, request):
    """Record attempts before work without holding SQLite's write lock during PBKDF2."""
    account = digest(email)
    ip = digest(request.client.host)
    now = time.time()
    ident = uid("login")
    with db() as c:
        c.execute("DELETE FROM password_attempts WHERE created<=?", (now - WINDOW,))
        for column, value, limit in (
            ("account", account, PER_ACCOUNT),
            ("ip", ip, PER_IP),
        ):
            count = c.execute(
                f"SELECT count(*) FROM password_attempts WHERE {column}=?", (value,)
            ).fetchone()[0]
            if count >= limit:
                auth.fail(429, "RATE_LIMITED", "尝试次数过多，请稍后重试")
        c.execute(
            "INSERT INTO password_attempts VALUES(?,?,?,?)", (ident, account, ip, now)
        )
        return ident, account_row(c, email=email)


def login(body, request, response):
    require_password_login()
    try:
        email = normalize_email(body.get("email"), DOMAINS)
    except ValueError:
        auth.fail(422, "VALIDATION_ERROR", STUDENT_MESSAGE)
    password = body.get("password")
    if set(body) - {"email", "password", "return_to"} or not password_input(password):
        auth.fail(422, "VALIDATION_ERROR", "请填写有效的密码")
    target = auth.safe_return_to(body.get("return_to", "/"), strict=True)
    attempt, candidate = reserve_attempt(email, request)
    stored = candidate["password_hash"] if candidate and candidate["active"] else None
    if not verify_password(password, stored):
        auth.fail(401, "INVALID_CREDENTIALS", INVALID_CREDENTIALS)
    upgraded = (
        hash_password(password)
        if stored.split("$")[1] == str(LEGACY_ITERATIONS)
        else None
    )
    with db() as c:
        row = account_row(c, email=email)
        if not row or not row["active"] or row["password_hash"] != stored:
            auth.fail(401, "INVALID_CREDENTIALS", INVALID_CREDENTIALS)
        if upgraded:
            c.execute(
                "UPDATE users SET password_hash=? WHERE id=?", (upgraded, row["id"])
            )
        c.execute("DELETE FROM password_attempts WHERE id=?", (attempt,))
        pending = request.cookies.get("yixue_registration")
        if pending:
            c.execute(
                "UPDATE pending_registrations SET consumed=1 WHERE hash=?",
                (digest(pending),),
            )
            response.delete_cookie(
                "yixue_registration", path="/api/v1/auth", secure=True
            )
        auth.issue_session(c, row["id"], request, response)
        return {
            "status": "authenticated",
            "user": auth.user_view(row),
            "return_to": target,
        }


def managed_view(row):
    return {
        **auth.user_view(row),
        "active": bool(row["active"]),
        "has_password": bool(row["has_password"]),
    }


MANAGED_COLUMNS = (
    "id,email,role,display_name,active,password_hash IS NOT NULL AS has_password"
)


def list_accounts(c, query):
    require_password_login()
    term = query.get("keyword", "").strip().lower()
    rows = c.execute(
        f"SELECT {MANAGED_COLUMNS} FROM users WHERE instr(email,?) OR instr(lower(coalesce(display_name,'')),?) ORDER BY email",
        (term, term),
    )
    return page([managed_view(row) for row in rows], query)


def get_account(c, ident):
    row = c.execute(
        f"SELECT {MANAGED_COLUMNS} FROM users WHERE id=?", (ident,)
    ).fetchone()
    if not row:
        auth.fail(404, "NOT_FOUND", "账号不存在")
    return row


def create_batch(body, request):
    require_password_login()
    with db() as c:
        auth.admin(auth.principal(request, c))
    entries = body.get("accounts")
    if (
        set(body) != {"accounts"}
        or not isinstance(entries, list)
        or not 1 <= len(entries) <= MAX_BATCH
    ):
        auth.fail(422, "VALIDATION_ERROR", f"每次请填写 1 至 {MAX_BATCH} 个账号")
    prepared = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - {
            "email",
            "display_name",
            "role",
        }:
            auth.fail(422, "VALIDATION_ERROR", "账号字段不正确")
        try:
            email = normalize_email(entry.get("email"), DOMAINS)
        except ValueError:
            auth.fail(422, "VALIDATION_ERROR", STUDENT_MESSAGE)
        name = entry.get("display_name")
        if name is None:
            name = email.split("@")[0][:30]
        role = entry.get("role", "user")
        if (
            not password_input(name, 1)
            or not 1 <= len(name.strip()) <= 30
            or role not in ("admin", "user")
        ):
            auth.fail(422, "VALIDATION_ERROR", "昵称或账号角色不正确")
        if email in prepared:
            auth.fail(422, "VALIDATION_ERROR", "批次中有重复邮箱")
        prepared[email] = (name.strip(), role)
    passwords = {email: secrets.token_urlsafe(18) for email in prepared}
    hashes = {email: hash_password(password) for email, password in passwords.items()}
    result = []
    with db() as c:
        admin = auth.principal(request, c)
        auth.admin(admin)
        for email, (name, role) in prepared.items():
            if account_row(c, email=email):
                auth.fail(409, "DUPLICATE_ACCOUNT", f"账号已存在：{email}")
            ident = uid("u")
            c.execute(
                "INSERT INTO users(id,email,role,display_name,password_hash) VALUES(?,?,?,?,?)",
                (ident, email, role, name, hashes[email]),
            )
            audit(c, admin, "account.create", ident)
            result.append(
                {
                    "account": managed_view(get_account(c, ident)),
                    "password": passwords[email],
                }
            )
    return {"items": result}


def invalidate_sessions(c, ident):
    c.execute("DELETE FROM sessions WHERE user_id=?", (ident,))
    c.execute("DELETE FROM grants WHERE user_id=?", (ident,))


def set_active(c, admin, ident, body):
    require_password_login()
    account = get_account(c, ident)
    active = body.get("active")
    if set(body) != {"active"} or type(active) is not bool:
        auth.fail(422, "VALIDATION_ERROR", "请选择有效的账号状态")
    if ident == admin["id"] and not active:
        auth.fail(409, "STATE_CONFLICT", "不能停用自己的管理员账号")
    if bool(account["active"]) != active:
        c.execute("UPDATE users SET active=? WHERE id=?", (active, ident))
        if not active:
            invalidate_sessions(c, ident)
        audit(c, admin, "account.enable" if active else "account.disable", ident)
    return managed_view(get_account(c, ident))


def reset_password(c, admin, ident):
    require_password_login()
    account = get_account(c, ident)
    if ident == admin["id"]:
        auth.fail(409, "STATE_CONFLICT", "请在个人中心修改自己的密码")
    password = secrets.token_urlsafe(18)
    c.execute(
        "UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), ident)
    )
    invalidate_sessions(c, ident)
    c.execute(
        "DELETE FROM password_attempts WHERE account=?", (digest(account["email"]),)
    )
    audit(c, admin, "account.reset-password", ident)
    return {"account": managed_view(get_account(c, ident)), "password": password}


def change_password(c, user, body, request, response):
    require_password_login()
    current = body.get("current_password")
    new = body.get("new_password")
    if (
        set(body) != {"current_password", "new_password"}
        or not password_input(current)
        or not password_input(new, 12)
    ):
        auth.fail(422, "VALIDATION_ERROR", "新密码需为 12 至 128 个字符")
    if current == new:
        auth.fail(422, "VALIDATION_ERROR", "新密码需与当前密码不同")
    row = account_row(c, email=user["email"])
    if not verify_password(current, row["password_hash"]):
        auth.fail(422, "INVALID_CREDENTIALS", "当前密码错误")
    c.execute(
        "UPDATE users SET password_hash=? WHERE id=?", (hash_password(new), user["id"])
    )
    invalidate_sessions(c, user["id"])
    audit(c, user, "account.change-password", user["id"])
    auth.issue_session(c, user["id"], request, response)


def migrate_test_credentials(revoke_sessions=False):
    source = json.loads(os.environ["YIXUE_TEST_CREDENTIALS"])
    if not isinstance(source, dict) or not source:
        raise ValueError("No legacy credentials supplied")
    count = 0
    with db() as c:
        for address, entry in source.items():
            email = normalize_email(address, DOMAINS)
            salt, result = bytes.fromhex(entry["salt"]), bytes.fromhex(entry["hash"])
            if len(salt) != 16 or len(result) != 32 or not account_row(c, email=email):
                raise ValueError(
                    "Legacy credential record does not match an existing account"
                )
            found = c.execute(
                "UPDATE users SET password_hash=? WHERE email=? AND password_hash IS NULL",
                (encode_hash(LEGACY_ITERATIONS, salt, result), email),
            )
            count += found.rowcount
        if revoke_sessions:
            ready_admin = c.execute(
                "SELECT 1 FROM users WHERE role='admin' AND active=1 AND password_hash IS NOT NULL LIMIT 1"
            ).fetchone()
            if not ready_admin:
                raise RuntimeError(
                    "A password-enabled administrator is required before cutover"
                )
            for table in ("sessions", "grants", "pending_registrations"):
                c.execute(f"DELETE FROM {table}")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["migrate-test-credentials"])
    parser.add_argument("--revoke-sessions", action="store_true")
    args = parser.parse_args()
    count = migrate_test_credentials(revoke_sessions=args.revoke_sessions)
    print(f"Imported {count} legacy password hashes")
