"""Diagnostic-only ASGI entry point; never used by the production launcher.

Activated only by profile_v1.py in a fresh temporary loopback server. No bodies,
cookies, queries, file capability paths or user identifiers are logged.
"""
import contextvars
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import time

from backend import app as implementation, core, domain, auth

if core.PRODUCTION or not os.environ.get("YIXUE_PROFILE_OUTPUT"):
    raise RuntimeError("Diagnostic launcher requires explicit isolated output")

metrics = contextvars.ContextVar("profile_metrics", default=None)
original_connect = sqlite3.connect


def add(name, value):
    record = metrics.get()
    if record is not None:
        record[name] = record.get(name, 0) + value


class MeasuredConnection(sqlite3.Connection):
    def execute(self, sql, parameters=()):
        start = time.perf_counter()
        cpu = time.thread_time()
        try:
            return super().execute(sql, parameters)
        finally:
            add("sql_calls", 1)
            if sql == "BEGIN IMMEDIATE":
                add("begin_wait_ms", (time.perf_counter() - start) * 1000)
                add("begin_cpu_ms", (time.thread_time() - cpu) * 1000)


def connect(*args, **kwargs):
    kwargs.setdefault("factory", MeasuredConnection)
    return original_connect(*args, **kwargs)


sqlite3.connect = connect
original_db = implementation.db


@contextmanager
def measured_db():
    start = time.perf_counter()
    with original_db() as conn:
        add("db_enter_ms", (time.perf_counter() - start) * 1000)
        held = time.perf_counter()
        try:
            yield conn
        finally:
            add("db_held_ms", (time.perf_counter() - held) * 1000)


implementation.db = measured_db


def timed(original, name):
    def wrapper(*args, **kwargs):
        start, cpu = time.perf_counter(), time.thread_time()
        try:
            return original(*args, **kwargs)
        finally:
            add(name + "_ms", (time.perf_counter() - start) * 1000)
            add(name + "_cpu_ms", (time.thread_time() - cpu) * 1000)
    return wrapper


implementation.rows = timed(implementation.rows, "rows")
domain.filtered = timed(domain.filtered, "filter")
if hasattr(domain, "resource_candidates"):
    domain.resource_candidates = timed(domain.resource_candidates, "candidates")
auth.principal = timed(auth.principal, "principal")
original_pool = implementation.run_in_threadpool


async def measured_pool(fn, *args, **kwargs):
    submitted = time.perf_counter()
    def work():
        add("thread_queue_ms", (time.perf_counter() - submitted) * 1000)
        return timed(fn, "dispatch")(*args, **kwargs)
    return await original_pool(work)


implementation.run_in_threadpool = measured_pool


@implementation.app.get("/__probe/async")
async def lightweight_async():
    return {"ok": True}


@implementation.app.get("/__probe/thread")
async def lightweight_thread():
    return await measured_pool(lambda: {"ok": True})


class ProfileApp:
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await implementation.app(scope, receive, send)
        headers = dict(scope["headers"])
        ident = headers.get(b"x-probe-id", b"").decode("ascii")
        if not ident or not ident.replace("-", "").isalnum():
            return await implementation.app(scope, receive, send)
        record = {"id": ident}
        token = metrics.set(record)
        start = time.perf_counter()
        try:
            if scope["path"] == "/__probe/bare":
                await send({"type": "http.response.start", "status": 200,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": b'{"ok":true}'})
            else:
                await implementation.app(scope, receive, send)
        finally:
            record["asgi_ms"] = (time.perf_counter() - start) * 1000
            metrics.reset(token)
            with Path(os.environ["YIXUE_PROFILE_OUTPUT"]).open("a") as output:
                output.write(json.dumps(record) + "\n")


app = ProfileApp()
