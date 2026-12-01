"""Resource, taxonomy and moderation rules; callers hold one write transaction."""

import json
import re
from .core import *
from .auth import fail


def required(c, kind, ident):
    value = get(c, kind, ident)
    if not value:
        fail(404, "NOT_FOUND", "记录不存在")
    return value


def selected(c, kind, ident):
    value = required(c, kind, ident)
    if not value.get("active"):
        fail(422, "VALIDATION_ERROR", "分类已停用")
    return value


def text(value, name, required=False, maximum=2000):
    if value is None and not required:
        return None
    if (
        not isinstance(value, str)
        or len(value.strip()) > maximum
        or (required and not value.strip())
    ):
        fail(422, "VALIDATION_ERROR", name + "格式不正确")
    return value.strip()


def ids(value, name, maximum=100):
    if (
        not isinstance(value, list)
        or len(value) > maximum
        or any(not isinstance(x, str) or not x for x in value)
        or len(set(value)) != len(value)
    ):
        fail(422, "VALIDATION_ERROR", name + "格式不正确")
    return value


def validate_fields(c, data, request=False, previous=None):
    out = dict(previous or {})
    out.pop("share_confirmed", None)
    permitted = {
        "title",
        "college_ids",
        "course_id",
        "type_id",
        "grades",
        "semester",
        "year",
        "source",
        "version",
        "description",
        "file_ids",
        "request_id",
        "share_confirmed",
    }
    if request:
        permitted = {
            "title",
            "description",
            "college_ids",
            "course_id",
            "type_id",
            "grades",
            "semester",
            "year",
            "status",
        }
    if set(data) - permitted:
        fail(422, "VALIDATION_ERROR", "包含不可修改字段")
    out.update(data)
    out["title"] = text(out.get("title"), "标题", True, 200)
    out["description"] = text(out.get("description"), "说明", request, 10000)
    out["college_ids"] = ids(out.get("college_ids", []), "学院")
    if not request and not out["college_ids"]:
        fail(422, "VALIDATION_ERROR", "至少选择一个学院")
    for ident in out["college_ids"]:
        if previous and ident in previous.get("college_ids", []):
            required(c, "college", ident)
        else:
            selected(c, "college", ident)
    for field, kind in [("course_id", "course"), ("type_id", "type")]:
        ident = out.get(field)
        if not ident and not request:
            fail(422, "VALIDATION_ERROR", "课程和类型必填")
        if ident:
            obj = (
                required(c, kind, ident)
                if previous and ident == previous.get(field)
                else selected(c, kind, ident)
            )
            if (
                kind == "course"
                and out["college_ids"]
                and not set(out["college_ids"]) & set(obj["college_ids"])
            ):
                fail(422, "VALIDATION_ERROR", "课程与学院无关联")
        out[field] = ident
    grades = out.get("grades", [])
    if (
        not isinstance(grades, list)
        or any(type(x) is not int or x not in (1, 2, 3, 4) for x in grades)
        or len(set(grades)) != len(grades)
    ):
        fail(422, "VALIDATION_ERROR", "年级不正确")
    out["grades"] = grades
    if out.get("semester") not in (None, "first", "second"):
        fail(422, "VALIDATION_ERROR", "学期不正确")
    year = out.get("year")
    if year is not None and (type(year) is not int or year < 1900 or year > 2200):
        fail(422, "VALIDATION_ERROR", "年份不正确")
    out["year"], out["semester"] = year, out.get("semester")
    if request:
        if out.get("status", "open") not in ("open", "closed", "completed"):
            fail(422, "VALIDATION_ERROR", "征集状态不正确")
        out.setdefault("status", "open")
    else:
        for field in ("source", "version"):
            out[field] = text(out.get(field), field, maximum=500)
        out["file_ids"] = ids(out.get("file_ids", []), "附件", MAX_ATTACHMENTS)
        if not out["file_ids"]:
            fail(422, "VALIDATION_ERROR", "至少上传一个文件")
        out.setdefault("request_id", None)
    return out


def attach_check(c, data, user, previous=None):
    if (not previous or data["file_ids"] != previous["file_ids"]) and data.get(
        "share_confirmed"
    ) is not True:
        fail(422, "VALIDATION_ERROR", "请确认分享权限")
    for ident in data["file_ids"]:
        f = get(c, "upload", ident)
        if not f or f["status"] != "ready":
            fail(409, "UPLOAD_NOT_READY", "附件未完成检查")
        if f["owner_id"] != user["id"] and not (
            user["role"] == "admin" and previous and ident in previous["file_ids"]
        ):
            fail(403, "FORBIDDEN", "不能使用他人上传的文件")
    rid = data.get("request_id")
    # Editing an existing response may retain its closed request, but cannot newly bind one.
    if rid and (not previous or rid != previous.get("request_id")):
        req = required(c, "request", rid)
        if req["status"] != "open":
            fail(409, "REQUEST_CLOSED", "征集已关闭或完成")
        for key in ("course_id", "type_id", "semester", "year"):
            if req.get(key) is not None and req[key] != data.get(key):
                fail(422, "VALIDATION_ERROR", "投稿不符合征集约束")
        for key in ("college_ids", "grades"):
            if req.get(key) and not set(req[key]) & set(data[key]):
                fail(422, "VALIDATION_ERROR", "投稿不符合征集约束")


def attachment(f):
    return {
        k: f[k]
        for k in ("id", "filename", "content_type", "size_bytes", "preview_supported")
    }


def resource_permissions(item, user):
    owner = bool(user and item["owner_id"] == user["id"])
    return {
        "can_edit": bool(owner or (user and user["role"] == "admin")),
        "can_withdraw": owner and item["visibility"] != "withdrawn",
    }


def public_reason(value):
    # Moderation text is user-facing. Never reuse internal audit/upload diagnostics.
    if not isinstance(value, str) or not value.strip():
        return None
    if re.search(
        r"@|(?:/[^\s/]+){2}|[A-Za-z]:\\|traceback|stack\s*trace|\b\w*(?:Error|Exception)\b|[\x00-\x08\x0b-\x1f]",
        value,
        re.I,
    ):
        return None
    return value


def view(c, item, kind="resource", private=False, user=None):
    result = {
        k: v
        for k, v in item.items()
        if k
        not in (
            "college_ids",
            "course_id",
            "type_id",
            "file_ids",
            "share_confirmed",
            "owner_id",
            "review_reason",
            "visibility_reason",
            "safety_reason",
            "can_edit",
            "can_withdraw",
            "uploader",
            "uploader_id",
        )
    }
    result["colleges"] = [required(c, "college", i) for i in item["college_ids"]]
    result["course"] = get(c, "course", item.get("course_id"))
    result["resource_type"] = get(c, "type", item.get("type_id"))
    if kind == "resource":
        result["files"] = [
            attachment(required(c, "upload", i)) for i in item["file_ids"]
        ]
        result["file_count"] = len(result["files"])
        if private:
            permissions = resource_permissions(item, user)
            if not permissions["can_edit"]:
                fail(403, "FORBIDDEN", "无权查看投稿信息")
            result.update(permissions)
            result["review_reason"] = (
                public_reason(item.get("review_reason"))
                if item["review_status"] == "rejected"
                else None
            )
            result["visibility_reason"] = (
                public_reason(item.get("visibility_reason"))
                if item["visibility"] == "hidden"
                else None
            )
            # No resource-level safety failure transition exists yet. Historical
            # upload/audit text cannot establish a trustworthy current reason.
            result["safety_reason"] = None
            if private == "admin":
                uploader = c.execute(
                    "SELECT display_name FROM users WHERE id=?", (item["owner_id"],)
                ).fetchone()
                result["uploader"] = {
                    "id": item["owner_id"],
                    "display_name": (uploader["display_name"] if uploader else None)
                    or "未设置昵称",
                }
    else:
        result["submission_count"] = sum(
            1 for r in rows(c, "resource") if r.get("request_id") == item["id"]
        )
    return result


def visible(item, user, private=False):
    return item["safety_status"] == "passed" and (
        item["visibility"] == "published"
        or (private and (item["owner_id"] == user["id"] or user["role"] == "admin"))
    )


def page(items, query):
    try:
        number, size = int(query.get("page", "1")), int(query.get("page_size", "20"))
        if number < 1 or not 1 <= size <= 100:
            raise ValueError()
    except ValueError:
        fail(422, "VALIDATION_ERROR", "分页参数不正确")
    return {
        "items": items[(number - 1) * size : number * size],
        "total": len(items),
        "page": number,
        "page_size": size,
    }


def resource_candidates(c, q):
    """Decode only keyword candidates; the original filters remain authoritative.

    No persisted index/cache: course fields and resource fields are read inside
    the caller's existing transaction. SQLite still scans all resource JSON.
    """
    keyword = q.get("keyword", "").strip().casefold()
    if not keyword:
        return rows(c, "resource")
    # Preserve the original path on SQLite builds without the JSON extension.
    try:
        c.execute("SELECT json_extract('{}', '$')").fetchone()
    except sqlite3.OperationalError:
        return rows(c, "resource")
    courses = {item["id"]: item for item in rows(c, "course")}

    def matches(title, course_id, aliases):
        course = courses.get(course_id, {})
        return (
            keyword
            in " ".join(
                [
                    title,
                    course.get("name", ""),
                    *course.get("aliases", []),
                    *(json.loads(aliases) if aliases is not None else []),
                ]
            ).casefold()
        )

    c.create_function("yixue_resource_match", 3, matches)
    # Some Python/SQLite callback bridges truncate text at NUL. Conservatively
    # retain JSON containing an escaped NUL; the original Python filter decides.
    candidates = c.execute(
        """SELECT data FROM objects WHERE kind='resource'
            AND (instr(data, ?) > 0 OR yixue_resource_match(
                CASE WHEN json_type(data, '$.title') IS NULL
                     THEN coalesce(json_extract(data, '$.name'), '')
                     ELSE json_extract(data, '$.title') END,
                json_extract(data, '$.course_id'),
                json_extract(data, '$.aliases'))) LIMIT 101""",
        (r"\u0000",),
    ).fetchall()
    # Broad queries use the original full result set, never a truncated page.
    # Stop the extra candidate pass early once it cannot meaningfully narrow.
    if len(candidates) > 100:
        return rows(c, "resource")
    return [json.loads(row[0]) for row in candidates]


def filtered(c, items, q):
    keyword = q.get("keyword", "").strip().casefold()
    for key in (
        "college_ids",
        "course_ids",
        "type_ids",
        "grades",
        "semesters",
        "years",
    ):
        vals = q.getlist(key)
        if vals:
            field = {
                "course_ids": "course_id",
                "type_ids": "type_id",
                "semesters": "semester",
                "years": "year",
            }.get(key, key)
            items = [
                i
                for i in items
                if set(vals)
                & {
                    str(x)
                    for x in (
                        i.get(field, [])
                        if isinstance(i.get(field), list)
                        else [i.get(field)]
                    )
                }
            ]
    if keyword:
        # Reuse course data only within this search and its current transaction.
        # A subsequent search must observe category edits immediately.
        courses = {}

        def matches(i):
            course_id = i.get("course_id")
            if course_id not in courses:
                courses[course_id] = get(c, "course", course_id) or {}
            course = courses[course_id]
            return (
                keyword
                in " ".join(
                    [
                        i.get("title", i.get("name", "")),
                        course.get("name", ""),
                        *course.get("aliases", []),
                        *i.get("aliases", []),
                    ]
                ).casefold()
            )

        items = [i for i in items if matches(i)]
    for key in ("review_status", "visibility", "safety_status", "request_id", "status"):
        if q.get(key):
            items = [i for i in items if i.get(key) == q[key]]
    sort = q.get("sort", "latest")
    if sort not in ("latest", "year_desc", "popular"):
        fail(422, "VALIDATION_ERROR", "排序参数不正确")
    key = {"latest": "created_at", "year_desc": "year", "popular": "download_count"}[
        sort
    ]
    return sorted(
        items,
        key=lambda i: (i.get(key) or ("" if key == "created_at" else -1), i["id"]),
        reverse=True,
    )


def create_resource(c, data, user, key, is_admin=False):
    if not key or len(key) > 200:
        fail(422, "VALIDATION_ERROR", "需要 Idempotency-Key")
    hashed = digest(
        json.dumps(data, sort_keys=True, ensure_ascii=False) + str(is_admin)
    )
    cached = c.execute(
        "SELECT hash,response FROM idempotency WHERE user_id=? AND key=?",
        (user["id"], key),
    ).fetchone()
    if cached:
        if cached["hash"] != hashed:
            fail(409, "STATE_CONFLICT", "幂等键已用于不同内容")
        return view(
            c,
            required(c, "resource", json.loads(cached["response"])["id"]),
            private="admin" if is_admin else "own",
            user=user,
        )
    obj = validate_fields(c, data)
    attach_check(c, obj, user)
    obj.update(
        id=uid("res"),
        owner_id=user["id"],
        review_status="approved" if is_admin else "pending",
        safety_status="passed",
        review_reason=None,
        visibility_reason=None,
        visibility="published",
        download_count=0,
        created_at=stamp(),
        updated_at=stamp(),
    )
    put(c, "resource", obj)
    audit(c, user, "resource.create", obj["id"])
    result = view(c, obj, private="admin" if is_admin else "own", user=user)
    c.execute(
        "INSERT INTO idempotency VALUES(?,?,?,?)",
        (user["id"], key, hashed, json.dumps(result)),
    )
    return result


def edit_resource(c, obj, data, user, is_admin=False):
    if not resource_permissions(obj, user)["can_edit"]:
        fail(403, "FORBIDDEN", "无权编辑资料")
    updated = validate_fields(c, data, previous=obj)
    attach_check(c, updated, user, obj)
    if not is_admin:
        updated["review_status"] = "pending"
        updated["review_reason"] = None
    updated["updated_at"] = stamp()
    put(c, "resource", updated)
    audit(c, user, "resource.edit", obj["id"])
    return updated


def moderate(c, obj, action, data, user):
    reason = text(data.get("reason"), "原因", action in ("reject", "hide"))
    if action in ("reject", "hide") and public_reason(reason) is None:
        fail(
            422,
            "VALIDATION_ERROR",
            "原因向投稿人展示，请勿包含邮箱、内部路径或异常诊断",
        )
    if action in ("publish", "approve", "hide") and obj["visibility"] == "withdrawn":
        fail(409, "STATE_CONFLICT", "不能恢复用户已撤回资料")
    if action == "approve":
        obj["review_status"] = "approved"
        obj["review_reason"] = None
    elif action == "reject":
        obj.update(
            review_status="rejected",
            review_reason=reason,
            visibility="withdrawn" if obj["visibility"] == "withdrawn" else "hidden",
        )
    elif action == "hide":
        obj["visibility"] = "hidden"
        obj["visibility_reason"] = reason
    elif action == "publish":
        if obj["safety_status"] != "passed" or obj["review_status"] == "rejected":
            fail(409, "STATE_CONFLICT", "资料当前不可上架")
        obj["visibility"] = "published"
        obj["visibility_reason"] = None
    else:
        fail(422, "VALIDATION_ERROR", "操作不正确")
    obj["updated_at"] = stamp()
    put(c, "resource", obj)
    audit(c, user, "resource." + action, obj["id"], reason)
    return obj
