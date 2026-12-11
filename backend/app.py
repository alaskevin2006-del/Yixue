"""V1 HTTP entry point. All business writes and their audits commit atomically."""

import json
import os
import time
import hmac
import sqlite3
from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from .core import *
from . import accounts, auth, domain as d, files as f

app = FastAPI(title="Yixue V1 isolated backend", version="1.0.0")


def ok(data):
    return {"code": "OK", "message": "success", "data": data}


@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    detail = (
        exc.detail
        if isinstance(exc.detail, dict)
        else {
            "code": "NOT_FOUND" if exc.status_code == 404 else "VALIDATION_ERROR",
            "message": str(exc.detail),
            "data": None,
        }
    )
    headers = {"Cache-Control": "no-store"}
    if exc.status_code == 429:
        headers["Retry-After"] = "30"
    if exc.status_code == 416:
        headers["Accept-Ranges"] = "bytes"
    return JSONResponse(detail, status_code=exc.status_code, headers=headers)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(
        {"code": "VALIDATION_ERROR", "message": "请求格式不正确", "data": None},
        status_code=422,
    )


@app.middleware("http")
async def protect(request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if (origin and origin not in ORIGINS) or request.headers.get(
            "sec-fetch-site"
        ) == "cross-site":
            return JSONResponse(
                {"code": "FORBIDDEN", "message": "请求来源不允许", "data": None},
                status_code=403,
            )
    try:
        response = await call_next(request)
    except Exception:
        # Never put secrets, request bodies or exception details into HTTP logs.
        return JSONResponse(
            {"code": "SERVER_ERROR", "message": "服务暂时不可用", "data": None},
            status_code=500,
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/healthz")
def health():
    with db() as c:
        c.execute("SELECT 1")
    return {
        "status": "ok",
        "environment": "production" if PRODUCTION else "development",
    }


async def upload_content(ident, request):
    with db() as c:
        obj = d.required(c, "upload", ident)
        if (
            not hmac.compare_digest(
                obj["token_hash"], digest(request.headers.get("x-upload-token", ""))
            )
            or obj["expires"] < time.time()
        ):
            auth.fail(403, "FORBIDDEN", "上传授权无效或已过期")
        if obj["status"] != "uploading" or obj["received"]:
            auth.fail(409, "STATE_CONFLICT", "上传已完成，不能覆盖")
        expected = obj["size_bytes"]
    temp = FILES / (uid("part") + ".part")
    size = 0
    try:
        with temp.open("xb") as output:
            os.chmod(temp, 0o600)
            async for chunk in request.stream():
                size += len(chunk)
                if size > expected or size > MAX_FILE:
                    auth.fail(413, "FILE_TOO_LARGE", "实际传输超过声明大小")
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        if size != expected:
            auth.fail(422, "VALIDATION_ERROR", "文件传输不完整")
        with db() as c:
            current = d.required(c, "upload", ident)
            if (
                current["status"] != "uploading"
                or current["received"]
                or current["expires"] < time.time()
            ):
                auth.fail(409, "STATE_CONFLICT", "上传状态已变化")
            os.replace(temp, FILES / ident)
            current["received"] = True
            put(c, "upload", current)
        return ok(None)
    finally:
        temp.unlink(missing_ok=True)


def dispatch(request, response, body):
    path = request.url.path.removeprefix("/api/v1/").strip("/").split("/")
    method = request.method
    q = request.query_params
    if path == ["auth", "methods"] and method == "GET":
        return ok({"email": EMAIL_LOGIN, "password": PASSWORD_LOGIN})
    if path == ["auth", "password"] and method == "POST":
        return ok(accounts.login(body, request, response))
    if path == ["auth", "start"] and method == "POST":
        return ok(auth.start(body, request))
    if path == ["auth", "verify"] and method == "POST":
        return ok(auth.verify(body, request, response))
    if path == ["auth", "registration"] and method == "GET":
        return ok(auth.registration_info(request))
    if path == ["auth", "register"] and method == "POST":
        return ok(auth.register(body, request, response))
    if path == ["admin", "accounts"] and method == "POST":
        result = accounts.create_batch(body, request)
        response.status_code = 201
        return ok(result)
    with db() as c:
        user = auth.principal(request, c)
        if path == ["auth", "me"] and method == "GET":
            return ok(user)
        if path == ["auth", "change-password"] and method == "POST":
            accounts.change_password(c, user, body, request, response)
            return ok(None)
        if path == ["auth", "logout"] and method == "POST":
            c.execute(
                "DELETE FROM sessions WHERE hash=?",
                (digest(request.cookies.get("yixue_session", "")),),
            )
            response.delete_cookie("yixue_session", path="/")
            return ok(None)
        if path[0] == "admin":
            auth.admin(user)
        if path == ["admin", "accounts"] and method == "GET":
            return ok(accounts.list_accounts(c, q))
        if path[:2] == ["admin", "accounts"] and len(path) >= 3:
            if len(path) == 3 and method == "PATCH":
                return ok(accounts.set_active(c, user, path[2], body))
            if len(path) == 4 and path[3] == "reset-password" and method == "POST":
                return ok(accounts.reset_password(c, user, path[2]))
        if path == ["catalog"] and method == "GET":
            return ok(
                {
                    "colleges": [x for x in rows(c, "college") if x["active"]],
                    "resource_types": [x for x in rows(c, "type") if x["active"]],
                    "grades": [
                        {"value": i, "label": label}
                        for i, label in enumerate(["大一", "大二", "大三", "大四"], 1)
                    ],
                    "semesters": [
                        {"value": "first", "label": "上学期"},
                        {"value": "second", "label": "下学期"},
                    ],
                    "years": sorted(
                        {r["year"] for r in rows(c, "resource") if r.get("year")},
                        reverse=True,
                    ),
                }
            )
        if path[0] == "courses" and method == "GET":
            if len(path) == 2:
                return ok(d.selected(c, "course", path[1]))
            return ok(
                d.page(
                    d.filtered(c, [x for x in rows(c, "course") if x["active"]], q), q
                )
            )
        if path[:2] == ["uploads", "config"] and method == "GET":
            return ok(
                {
                    "max_file_size_bytes": MAX_FILE,
                    "allowed_extensions": list(f.TYPES),
                    "max_attachments": MAX_ATTACHMENTS,
                }
            )
        if path == ["uploads", "presign"] and method == "POST":
            return ok(f.plan(c, body, user))
        if path[0] == "uploads" and len(path) >= 2:
            obj = f.owned(c, path[1], user)
            if len(path) == 3 and path[2] == "complete" and method == "POST":
                return ok(f.complete(c, obj))
            if len(path) == 2 and method == "GET":
                return ok(f.state(obj))
            if len(path) == 2 and method == "DELETE":
                if any(obj["id"] in x["file_ids"] for x in rows(c, "resource")):
                    auth.fail(409, "STATE_CONFLICT", "附件已关联资料，不能删除")
                c.execute("DELETE FROM objects WHERE id=?", (obj["id"],))
                (FILES / obj["id"]).unlink(missing_ok=True)
                return ok(None)
        if path[0] == "files" and len(path) == 3:
            if path[2] == "preview" and method == "GET":
                return ok(f.access(c, q.get("resource_id"), path[1], user, "preview"))
            if path[2] == "download" and method == "POST":
                return ok(
                    f.access(c, body.get("resource_id"), path[1], user, "download")
                )
        if path[0] == "file-content" and len(path) == 2 and method == "GET":
            return f.stream(c, path[1], user, request)
        own = path[:3] == ["users", "me", "resources"]
        management = path[:2] == ["admin", "resources"]
        public = path[0] == "resources"
        if own or management or public:
            rest = path[3:] if own else path[2:] if management else path[1:]
            if rest == ["batch"] and management and method == "POST":
                identifiers = d.ids(body.get("resource_ids"), "资料", 100)
                if not identifiers:
                    auth.fail(422, "VALIDATION_ERROR", "请选择资料")
                success = []
                failures = []
                for ident in identifiers:
                    c.execute("SAVEPOINT item")
                    try:
                        obj = d.required(c, "resource", ident)
                        action = body.get("action")
                        if action == "update_categories":
                            categories = body.get("categories")
                            if not isinstance(categories, dict) or set(categories) - {
                                "college_ids",
                                "course_id",
                                "type_id",
                                "grades",
                                "semester",
                                "year",
                            }:
                                auth.fail(422, "VALIDATION_ERROR", "分类字段不正确")
                            d.edit_resource(c, obj, categories, user, True)
                        else:
                            d.moderate(c, obj, action, body, user)
                        success.append(ident)
                        c.execute("RELEASE item")
                    except HTTPException as exc:
                        c.execute("ROLLBACK TO item")
                        c.execute("RELEASE item")
                        failures.append(
                            {
                                "id": ident,
                                "code": exc.detail["code"],
                                "message": exc.detail["message"],
                            }
                        )
                return ok({"success_ids": success, "failures": failures})
            if not rest:
                if method == "POST" and not own:
                    result = d.create_resource(
                        c,
                        body,
                        user,
                        request.headers.get("idempotency-key"),
                        management,
                    )
                    response.status_code = 201
                    return ok(result)
                if method == "GET":
                    items = d.resource_candidates(c, q)
                    if own:
                        items = [x for x in items if x["owner_id"] == user["id"]]
                    elif not management:
                        items = [x for x in items if d.visible(x, user)]
                    return ok(
                        d.page(
                            [
                                d.view(
                                    c,
                                    x,
                                    private=(
                                        "admin"
                                        if management
                                        else "own" if own else False
                                    ),
                                    user=user,
                                )
                                for x in d.filtered(c, items, q)
                            ],
                            q,
                        )
                    )
            if rest:
                obj = d.required(c, "resource", rest[0])
                if own and obj["owner_id"] != user["id"]:
                    auth.fail(403, "FORBIDDEN", "仅本人可操作")
                if public and not d.visible(obj, user):
                    auth.fail(404, "NOT_FOUND", "资料不存在或不可见")
                if len(rest) == 1:
                    if method == "GET":
                        return ok(
                            d.view(
                                c,
                                obj,
                                private=(
                                    "admin" if management else "own" if own else False
                                ),
                                user=user,
                            )
                        )
                    if method == "PATCH" and (own or management):
                        return ok(
                            d.view(
                                c,
                                d.edit_resource(c, obj, body, user, management),
                                private="admin" if management else "own",
                                user=user,
                            )
                        )
                if own and rest[1:] == ["withdraw"] and method == "POST":
                    if not d.resource_permissions(obj, user)["can_withdraw"]:
                        auth.fail(409, "STATE_CONFLICT", "资料已撤回")
                    obj.update(
                        visibility="withdrawn",
                        visibility_reason=None,
                        updated_at=stamp(),
                    )
                    put(c, "resource", obj)
                    audit(c, user, "resource.withdraw", obj["id"])
                    return ok(d.view(c, obj, private="own", user=user))
                if management and rest[1:] == ["review"] and method == "POST":
                    if body.get("decision") not in ("approved", "rejected"):
                        auth.fail(422, "VALIDATION_ERROR", "审核决定不正确")
                    return ok(
                        d.view(
                            c,
                            d.moderate(
                                c,
                                obj,
                                (
                                    "approve"
                                    if body["decision"] == "approved"
                                    else "reject"
                                ),
                                body,
                                user,
                            ),
                            private="admin" if management else "own",
                            user=user,
                        )
                    )
                if management and rest[1:] == ["visibility"] and method == "PATCH":
                    if body.get("visibility") not in ("published", "hidden"):
                        auth.fail(422, "VALIDATION_ERROR", "展示状态不正确")
                    return ok(
                        d.view(
                            c,
                            d.moderate(
                                c,
                                obj,
                                (
                                    "publish"
                                    if body["visibility"] == "published"
                                    else "hide"
                                ),
                                body,
                                user,
                            ),
                            private="admin" if management else "own",
                            user=user,
                        )
                    )
        request_admin = path[:2] == ["admin", "requests"]
        if path[0] == "requests" or request_admin:
            rest = path[2:] if request_admin else path[1:]
            if not rest:
                if method == "GET":
                    items = rows(c, "request")
                    if not request_admin and not q.get("status"):
                        items = [x for x in items if x["status"] == "open"]
                    return ok(
                        d.page(
                            [d.view(c, x, "request") for x in d.filtered(c, items, q)],
                            q,
                        )
                    )
                if request_admin and method == "POST":
                    obj = d.validate_fields(c, body, request=True)
                    obj.update(
                        id=uid("req"),
                        status="open",
                        created_at=stamp(),
                        updated_at=stamp(),
                    )
                    put(c, "request", obj)
                    audit(c, user, "request.create", obj["id"])
                    response.status_code = 201
                    return ok(d.view(c, obj, "request"))
            if len(rest) == 1:
                obj = d.required(c, "request", rest[0])
                if method == "GET":
                    return ok(d.view(c, obj, "request"))
                if request_admin and method == "PATCH":
                    obj = d.validate_fields(c, body, request=True, previous=obj)
                    obj["updated_at"] = stamp()
                    put(c, "request", obj)
                    audit(c, user, "request.edit", obj["id"])
                    return ok(d.view(c, obj, "request"))
        if path == ["admin", "dashboard"] and method == "GET":
            resources = rows(c, "resource")
            return ok(
                {
                    "resource_count": len(resources),
                    "pending_count": sum(
                        x["review_status"] == "pending" for x in resources
                    ),
                    "open_request_count": sum(
                        x["status"] == "open" for x in rows(c, "request")
                    ),
                }
            )
        if path == ["admin", "audit"] and method == "GET":
            return ok(
                d.page(
                    [
                        dict(x)
                        for x in c.execute("SELECT * FROM audit ORDER BY id DESC")
                    ],
                    q,
                )
            )
        if (
            len(path) >= 2
            and path[0] == "admin"
            and path[1] in ("colleges", "courses", "resource-types")
        ):
            kind = {
                "colleges": "college",
                "courses": "course",
                "resource-types": "type",
            }[path[1]]
            if len(path) == 2 and method == "GET":
                return ok(d.page(d.filtered(c, rows(c, kind), q), q))
            if (len(path) == 2 and method == "POST") or (
                len(path) == 3 and method == "PATCH"
            ):
                previous = d.required(c, kind, path[2]) if len(path) == 3 else None
                allowed = {"name", "active"} | (
                    {"college_ids", "aliases"} if kind == "course" else set()
                )
                if set(body) - allowed:
                    auth.fail(422, "VALIDATION_ERROR", "分类字段不正确")
                obj = {**(previous or {"id": uid(kind), "active": True}), **body}
                obj["name"] = d.text(obj.get("name"), "名称", True, 100)
                if type(obj["active"]) is not bool:
                    auth.fail(422, "VALIDATION_ERROR", "active 必须是布尔值")
                if any(
                    x["id"] != obj["id"]
                    and x["name"].casefold() == obj["name"].casefold()
                    for x in rows(c, kind)
                ):
                    auth.fail(409, "DUPLICATE_CATEGORY", "分类名称重复")
                if kind == "course":
                    obj["college_ids"] = d.ids(obj.get("college_ids"), "学院")
                    obj["aliases"] = d.ids(obj.get("aliases", []), "别名", 30)
                    if not obj["college_ids"]:
                        auth.fail(422, "VALIDATION_ERROR", "至少选择一个学院")
                    for ident in obj["college_ids"]:
                        d.selected(c, "college", ident)
                put(c, kind, obj)
                audit(
                    c, user, kind + ".edit" if previous else kind + ".create", obj["id"]
                )
                response.status_code = 200 if previous else 201
                return ok(obj)
        auth.fail(404, "NOT_FOUND", "接口不存在")


async def endpoint(request: Request, response: Response):
    if request.method == "PUT" and request.url.path.endswith("/content"):
        return await upload_content(request.path_params["id"], request)
    body = {}
    if request.method in ("POST", "PATCH"):
        chunks = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > 1024 * 1024:
                auth.fail(413, "FILE_TOO_LARGE", "请求体过大")
            chunks.append(chunk)
        raw = b"".join(chunks)
        if raw:
            if not request.headers.get("content-type", "").startswith(
                "application/json"
            ):
                auth.fail(415, "UNSUPPORTED_FILE_TYPE", "需要 JSON 请求体")
            try:
                body = json.loads(raw)
            except ValueError:
                auth.fail(422, "VALIDATION_ERROR", "JSON 格式不正确")
            if not isinstance(body, dict):
                auth.fail(422, "VALIDATION_ERROR", "需要 JSON 对象")
    return await run_in_threadpool(dispatch, request, response, body)


ROUTES = {
    "/auth/methods": ["GET"],
    "/auth/password": ["POST"],
    "/auth/change-password": ["POST"],
    "/auth/start": ["POST"],
    "/auth/verify": ["POST"],
    "/auth/registration": ["GET"],
    "/auth/register": ["POST"],
    "/auth/me": ["GET"],
    "/auth/logout": ["POST"],
    "/catalog": ["GET"],
    "/courses": ["GET"],
    "/courses/{id}": ["GET"],
    "/resources": ["GET", "POST"],
    "/resources/{id}": ["GET"],
    "/users/me/resources": ["GET"],
    "/users/me/resources/{id}": ["GET", "PATCH"],
    "/users/me/resources/{id}/withdraw": ["POST"],
    "/requests": ["GET"],
    "/requests/{id}": ["GET"],
    "/uploads/config": ["GET"],
    "/uploads/presign": ["POST"],
    "/uploads/{id}": ["GET", "DELETE"],
    "/uploads/{id}/complete": ["POST"],
    "/uploads/{id}/content": ["PUT"],
    "/files/{id}/preview": ["GET"],
    "/files/{id}/download": ["POST"],
    "/file-content/{token}": ["GET"],
    "/admin/dashboard": ["GET"],
    "/admin/accounts": ["GET", "POST"],
    "/admin/accounts/{id}": ["PATCH"],
    "/admin/accounts/{id}/reset-password": ["POST"],
    "/admin/audit": ["GET"],
    "/admin/resources": ["GET", "POST"],
    "/admin/resources/batch": ["POST"],
    "/admin/resources/{id}": ["GET", "PATCH"],
    "/admin/resources/{id}/review": ["POST"],
    "/admin/resources/{id}/visibility": ["PATCH"],
    "/admin/requests": ["GET", "POST"],
    "/admin/requests/{id}": ["GET", "PATCH"],
}
for segment in ("colleges", "courses", "resource-types"):
    ROUTES["/admin/" + segment] = ["GET", "POST"]
    ROUTES["/admin/" + segment + "/{id}"] = ["PATCH"]
for path, methods in ROUTES.items():
    for method in methods:
        app.add_api_route(
            "/api/v1" + path,
            endpoint,
            methods=[method],
            operation_id=method.lower()
            + "_"
            + path.strip("/").replace("/", "_").replace("{", "").replace("}", ""),
        )

from .schema import install

install(app)
