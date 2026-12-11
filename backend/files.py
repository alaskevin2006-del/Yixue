"""Private local storage. Transport completion is never trusted without inspection."""

import io
import logging
import os
import re
import time
import secrets
import hashlib
import subprocess
import zipfile
from xml.etree import ElementTree
from urllib.parse import quote
from pathlib import Path
from pypdf import PdfReader
from PIL import Image
from fastapi.responses import StreamingResponse
from .core import *
from .auth import fail
from .domain import required, visible

LOGGER = logging.getLogger("yixue.files")


class ScannerUnavailableError(RuntimeError):
    """Raised when the external scanner fails to run, times out, or returns an operational error."""

TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".zip": "application/zip",
}


def plan(c, body, user):
    name = body.get("filename")
    if (
        not isinstance(name, str)
        or not name
        or len(name) > 200
        or "/" in name
        or "\\" in name
        or any(ord(x) < 32 for x in name)
    ):
        fail(422, "VALIDATION_ERROR", "文件名不正确")
    ext = Path(name).suffix.lower()
    if ext not in TYPES or body.get("content_type") not in (
        TYPES.get(ext),
        "application/octet-stream",
    ):
        fail(415, "UNSUPPORTED_FILE_TYPE", "文件格式不在允许范围内")
    size = body.get("size_bytes")
    if type(size) is not int or size <= 0:
        fail(422, "VALIDATION_ERROR", "文件大小不正确")
    if size > MAX_FILE:
        fail(413, "FILE_TOO_LARGE", "文件超过大小限制")
    expected = body.get("sha256")
    if expected and not re.fullmatch("[a-f0-9]{64}", expected):
        fail(422, "VALIDATION_ERROR", "SHA256 不正确")
    ident = uid("file")
    token = secrets.token_urlsafe(32)
    expiry = time.time() + 900
    obj = {
        "id": ident,
        "upload_id": ident,
        "owner_id": user["id"],
        "filename": name,
        "size_bytes": size,
        "content_type": TYPES[ext],
        "preview_supported": ext in (".pdf", ".png", ".jpg", ".jpeg"),
        "status": "uploading",
        "file_id": None,
        "reason": None,
        "token_hash": digest(token),
        "expires": expiry,
        "expected_sha256": expected,
        "received": False,
    }
    put(c, "upload", obj)
    return {
        "upload_id": ident,
        "method": "PUT",
        "url": "/api/v1/uploads/" + ident + "/content",
        "headers": {"X-Upload-Token": token, "Content-Type": TYPES[ext]},
        "expires_at": datetime.fromtimestamp(expiry, timezone.utc).isoformat(),
    }


def state(obj):
    return {k: obj[k] for k in ("upload_id", "status", "file_id", "filename", "reason")}


def owned(c, ident, user):
    obj = required(c, "upload", ident)
    if obj["owner_id"] != user["id"]:
        fail(403, "FORBIDDEN", "无权访问该上传")
    return obj


def inspect_file(path, obj):
    content = path.read_bytes()
    if len(content) != obj["size_bytes"]:
        raise ValueError("文件大小不一致")
    if (
        obj.get("expected_sha256")
        and hashlib.sha256(content).hexdigest() != obj["expected_sha256"]
    ):
        raise ValueError("文件校验和不一致")
    if obj["content_type"] == "application/pdf":
        if not content.startswith(b"%PDF-") or b"%%EOF" not in content[-1024:]:
            raise ValueError("PDF 格式不完整")
        pdf = PdfReader(io.BytesIO(content), strict=True)
        if pdf.is_encrypted or not len(pdf.pages):
            raise ValueError("不支持加密或空白 PDF")
        # Reject active actions and embedded files, including compressed object streams.
        forbidden = {
            "/JavaScript",
            "/JS",
            "/OpenAction",
            "/AA",
            "/Launch",
            "/EmbeddedFiles",
            "/RichMedia",
            "/XFA",
            "/SubmitForm",
            "/ImportData",
        }
        visited = set()

        def walk(value, depth=0):
            if depth > 100:
                raise ValueError("PDF 对象嵌套过深")
            if hasattr(value, "idnum"):
                key = (value.idnum, value.generation)
                if key in visited:
                    return
                visited.add(key)
                value = value.get_object()
            if isinstance(value, dict):
                if forbidden & set(map(str, value.keys())):
                    raise ValueError("PDF 包含活动内容或嵌入附件")
                for child in value.values():
                    walk(child, depth + 1)
            elif isinstance(value, list):
                for child in value:
                    walk(child, depth + 1)

        walk(pdf.trailer)
    elif obj["content_type"].startswith("image/"):
        with Image.open(io.BytesIO(content)) as img:
            if (
                img.format not in ("PNG", "JPEG")
                or Image.MIME[img.format] != obj["content_type"]
            ):
                raise ValueError("文件内容类型不一致")
            img.verify()
    else:
        inspect_archive(content, Path(obj["filename"]).suffix.lower())
    scanner = os.environ.get("YIXUE_SCANNER")
    if scanner:
        # Executable path only: no shell interpolation or user-supplied arguments.
        try:
            result = subprocess.run([scanner, str(path)], capture_output=True, timeout=30)
        except subprocess.TimeoutExpired as exc:
            raise ScannerUnavailableError("scanner_timeout") from exc
        except OSError as exc:
            raise ScannerUnavailableError(f"scanner_os_error:{type(exc).__name__}") from exc
        if result.returncode == 1:
            raise ValueError("安全扫描未通过")
        if result.returncode != 0:
            raise ScannerUnavailableError(f"scanner_exit_{result.returncode}")


def inspect_archive(content, extension, depth=0):
    if depth > 2:
        raise ValueError("压缩包层数过多")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        members = archive.infolist()
        if (
            not members
            or len(members) > 300
            or sum(x.file_size for x in members) > MAX_FILE * 3
        ):
            raise ValueError("压缩包展开规模超限")
        names = [x.filename for x in members]
        if len(set(names)) != len(names):
            raise ValueError("压缩包含重名文件")
        office = extension != ".zip"
        prefix = {
            ".docx": "word/document.xml",
            ".pptx": "ppt/presentation.xml",
            ".xlsx": "xl/workbook.xml",
        }.get(extension)
        if office and ("[Content_Types].xml" not in names or prefix not in names):
            raise ValueError("Office 结构不正确")
        if any(
            x.file_size > MAX_FILE or x.file_size > max(1, x.compress_size) * 100
            for x in members
        ):
            raise ValueError("压缩比超限")
        if office:
            expected = {
                ".docx": "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document",
                ".pptx": "{http://schemas.openxmlformats.org/presentationml/2006/main}presentation",
                ".xlsx": "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}workbook",
            }[extension]
            main_xml = archive.read(prefix)
            if b"<!DOCTYPE" in main_xml.upper() or b"<!ENTITY" in main_xml.upper():
                raise ValueError("XML 实体不允许")
            if ElementTree.fromstring(main_xml).tag != expected:
                raise ValueError("Office 主文档类型不正确")
        for item in members:
            name = item.filename
            if (
                name.startswith("/")
                or "\\" in name
                or ".." in Path(name).parts
                or ":" in name
                or item.flag_bits & 1
                or (item.external_attr >> 16) & 0o170000 == 0o120000
            ):
                raise ValueError("压缩包路径或加密格式不允许")
            if item.is_dir():
                continue
            if (
                item.file_size > MAX_FILE
                or item.file_size > max(1, item.compress_size) * 100
            ):
                raise ValueError("压缩比超限")
            blob = archive.read(item)
            lower = name.lower()
            suffix = Path(lower).suffix
            if office:
                if any(
                    x in lower
                    for x in ("vbaproject", "embeddings/", "activex/", "macrosheet")
                ) or suffix in (
                    ".exe",
                    ".js",
                    ".vbs",
                    ".html",
                    ".hta",
                    ".bat",
                    ".cmd",
                    ".ps1",
                ):
                    raise ValueError("Office 活动内容不允许")
                if suffix == ".xml" or lower.endswith(".rels"):
                    if b"<!DOCTYPE" in blob.upper() or b"<!ENTITY" in blob.upper():
                        raise ValueError("XML 实体不允许")
                    root = ElementTree.fromstring(blob)
                    if lower.endswith(".rels") and any(
                        x.attrib.get("TargetMode") == "External" for x in root.iter()
                    ):
                        raise ValueError("外部关系不允许")
            elif suffix in (".zip", ".docx", ".pptx", ".xlsx"):
                inspect_archive(blob, suffix, depth + 1)
            elif suffix in (".pdf", ".png", ".jpg", ".jpeg"):
                # Reuse the same full parser and safety policy for nested documents.
                nested = FILES / (uid("inspect") + ".tmp")
                try:
                    nested.write_bytes(blob)
                    inspect_file(
                        nested,
                        {
                            "size_bytes": len(blob),
                            "content_type": TYPES[suffix],
                            "filename": name,
                        },
                    )
                finally:
                    nested.unlink(missing_ok=True)
            elif suffix in (".txt", ".md", ".csv"):
                value = blob.decode("utf-8")
                if "\x00" in value:
                    raise ValueError("文本含二进制内容")
            else:
                raise ValueError("压缩包含不支持的内容")


def complete(c, obj):
    if obj["status"] in ("ready", "failed"):
        return state(obj)
    path = FILES / obj["id"]
    if not obj["received"] or not path.is_file():
        fail(409, "UPLOAD_NOT_READY", "文件尚未完整传输")
    started = time.monotonic()
    try:
        inspect_file(path, obj)
        obj.update(status="ready", file_id=obj["id"])
    except ScannerUnavailableError as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        LOGGER.warning(
            "upload_inspect_failed upload_id=%s category=scanner_unavailable detail=%s elapsed_ms=%d",
            obj["id"],
            str(exc),
            elapsed_ms,
        )
        obj.update(
            status="failed",
            reason="文件安全扫描服务暂不可用，请稍后重试",
        )
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        LOGGER.warning(
            "upload_inspect_failed upload_id=%s category=content_rejected exc=%s elapsed_ms=%d",
            obj["id"],
            type(exc).__name__,
            elapsed_ms,
        )
        obj.update(
            status="failed",
            reason="文件内容检查未通过，可能格式损坏、含活动内容或与声明不符",
        )
    put(c, "upload", obj)
    return state(obj)


def authorize(c, resource_id, file_id, user):
    if not isinstance(resource_id, str) or not resource_id:
        fail(422, "VALIDATION_ERROR", "需要 resource_id")
    resource = required(c, "resource", resource_id)
    if file_id not in resource["file_ids"] or not visible(resource, user, True):
        fail(404, "NOT_FOUND", "资料或附件不可访问")
    obj = required(c, "upload", file_id)
    if obj["status"] != "ready":
        fail(409, "UPLOAD_NOT_READY", "文件不可访问")
    return resource, obj


def access(c, resource_id, file_id, user, mode):
    resource, obj = authorize(c, resource_id, file_id, user)
    if mode == "preview" and not obj["preview_supported"]:
        fail(415, "UNSUPPORTED_FILE_TYPE", "不支持预览")
    token = secrets.token_urlsafe(32)
    expiry = time.time() + 120
    c.execute(
        "INSERT INTO grants VALUES(?,?,?,?,?,?)",
        (digest(token), user["id"], resource_id, file_id, mode, expiry),
    )
    if mode == "download":
        resource["download_count"] += 1
        put(c, "resource", resource)
    return {
        "url": "/api/v1/file-content/" + token,
        "expires_at": datetime.fromtimestamp(expiry, timezone.utc).isoformat(),
        **{k: obj[k] for k in ("filename", "content_type", "size_bytes")},
    }


def stream(c, token, user, request):
    grant = c.execute(
        "SELECT * FROM grants WHERE hash=? AND user_id=? AND expires>?",
        (digest(token), user["id"], time.time()),
    ).fetchone()
    if not grant:
        fail(404, "NOT_FOUND", "授权链接已过期")
    _, obj = authorize(c, grant["resource_id"], grant["file_id"], user)
    path = FILES / obj["id"]
    size = path.stat().st_size
    start, end, status = 0, size - 1, 200
    range_value = request.headers.get("range")
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox",
        "Content-Disposition": (
            "attachment" if grant["mode"] == "download" else "inline"
        )
        + "; filename*=UTF-8''"
        + quote(obj["filename"]),
    }
    if range_value:
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_value)
        if not match or not any(match.groups()):
            fail(416, "INVALID_RANGE", "Range 不正确")
        a, b = match.groups()
        if a:
            start = int(a)
            end = min(int(b), size - 1) if b else size - 1
        else:
            start = max(0, size - int(b))
        if start >= size or start > end:
            fail(416, "INVALID_RANGE", "Range 超出文件范围")
        status = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)

    def chunks():
        with path.open("rb") as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(
        chunks(), status_code=status, media_type=obj["content_type"], headers=headers
    )
