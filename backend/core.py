"""Isolated V1 configuration and transactional SQLite store."""

import os
import json
import sqlite3
import secrets
import hashlib
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone

ROOT = Path(os.environ.get("YIXUE_DATA_DIR", ".local/v1")).resolve()
ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
FILES = ROOT / "files"
FILES.mkdir(exist_ok=True, mode=0o700)
PRODUCTION = os.environ.get("YIXUE_ENV", "development") == "production"
ORIGINS = os.environ.get(
    "YIXUE_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:8000"
).split(",")
DOMAINS = os.environ.get("YIXUE_EMAIL_DOMAINS", "mail2.sysu.edu.cn").split(",")
ADMIN_EMAILS = set(
    filter(None, os.environ.get("YIXUE_ADMIN_EMAILS", "").lower().split(","))
)
MAX_FILE = int(os.environ.get("YIXUE_MAX_FILE_BYTES", 20 * 1024 * 1024))
MAX_ATTACHMENTS = 10
SMTP_HOST = os.environ.get("YIXUE_SMTP_HOST", "127.0.0.1")
SMTP_PORT = int(os.environ.get("YIXUE_SMTP_PORT", "1025"))
SMTP_MODE = os.environ.get("YIXUE_SMTP_MODE", "plain")
if not PRODUCTION and SMTP_HOST not in ("127.0.0.1", "localhost", "::1"):
    raise RuntimeError("Development SMTP must be loopback; real email is disabled")
if PRODUCTION and (
    SMTP_MODE not in ("tls", "starttls")
    or not all(x.startswith("https://") for x in ORIGINS)
    or DOMAINS != ["mail2.sysu.edu.cn"]
    or not os.environ.get("YIXUE_SCANNER")
):
    raise RuntimeError(
        "Production requires explicit HTTPS origins, campus domains, TLS SMTP and scanner"
    )


def uid(prefix):
    return prefix + "_" + secrets.token_hex(12)


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def db():
    conn = sqlite3.connect(ROOT / "v1.sqlite3", timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


with db() as c:
    c.executescript(
        """
    CREATE TABLE IF NOT EXISTS objects(kind TEXT, id TEXT PRIMARY KEY, data TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS objects_kind ON objects(kind);
    CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,role TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY,email TEXT,hash TEXT,created REAL,expires REAL,attempts INTEGER DEFAULT 0,consumed INTEGER DEFAULT 0,delivered INTEGER DEFAULT 0,return_to TEXT,ip TEXT);
    CREATE INDEX IF NOT EXISTS challenge_email ON challenges(email,created);
    CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),expires REAL);
    CREATE TABLE IF NOT EXISTS idempotency(user_id TEXT,key TEXT,hash TEXT,response TEXT,PRIMARY KEY(user_id,key));
    CREATE TABLE IF NOT EXISTS grants(hash TEXT PRIMARY KEY,user_id TEXT,resource_id TEXT,file_id TEXT,mode TEXT,expires REAL);
    CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,actor TEXT,action TEXT,target TEXT,reason TEXT,at TEXT);
    """
    )
os.chmod(ROOT / "v1.sqlite3", 0o600)


def get(c, kind, ident):
    if ident is not None and not isinstance(ident, str):
        from .auth import fail

        fail(422, "VALIDATION_ERROR", "ID 必须是字符串")
    row = c.execute(
        "SELECT data FROM objects WHERE kind=? AND id=?", (kind, ident)
    ).fetchone()
    return json.loads(row[0]) if row else None


def rows(c, kind):
    return [
        json.loads(x[0])
        for x in c.execute("SELECT data FROM objects WHERE kind=?", (kind,))
    ]


def put(c, kind, obj):
    c.execute(
        "INSERT INTO objects(kind,id,data) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
        (kind, obj["id"], json.dumps(obj, ensure_ascii=False)),
    )
    return obj


def audit(c, user, action, target, reason=None):
    c.execute(
        "INSERT INTO audit(actor,action,target,reason,at) VALUES(?,?,?,?,?)",
        (user["id"], action, target, reason, stamp()),
    )
