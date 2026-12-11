"""Frozen wire schemas for existing frontend plus B3–B9 management APIs."""

from typing import Optional, List, Dict, Literal, Union, Annotated
from pydantic import BaseModel, Field, ConfigDict, create_model, RootModel
from fastapi.openapi.utils import get_openapi


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Start(Input):
    email: str
    return_to: str = "/"


class Verify(Input):
    challenge_id: str
    code: str


class User(BaseModel):
    id: str
    display_name: str
    email: str
    role: Literal["user", "admin"]


class AuthMethods(BaseModel):
    email: bool
    password: bool


class PasswordLogin(Start):
    password: str = Field(min_length=1, max_length=128)


class PasswordChange(Input):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class AccountInput(Input):
    email: str
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=30)
    role: Literal["user", "admin"] = "user"


class AccountBatch(Input):
    accounts: List[AccountInput] = Field(min_length=1, max_length=20)


class AccountStatus(Input):
    active: bool


class ManagedAccount(User):
    active: bool
    has_password: bool


class ProvisionedAccount(BaseModel):
    account: ManagedAccount
    password: str


class ProvisionedBatch(BaseModel):
    items: List[ProvisionedAccount]


class Authenticated(BaseModel):
    status: Literal["authenticated"]
    user: User
    return_to: str


class RegistrationRequired(BaseModel):
    status: Literal["registration_required"]
    return_to: str


class VerifyResult(
    RootModel[
        Annotated[
            Union[Authenticated, RegistrationRequired], Field(discriminator="status")
        ]
    ]
):
    pass


class RegistrationInfo(BaseModel):
    email: str
    suggested_display_name: str
    return_to: str
    expires_in: int


class Register(Input):
    display_name: str = Field(min_length=1, max_length=30)


class Challenge(BaseModel):
    mode: Literal["code"]
    challenge_id: str
    expires_in: int
    resend_after: Literal[30]


class Category(BaseModel):
    id: str
    name: str
    active: bool


class Course(Category):
    college_ids: List[str]
    aliases: List[str]


class GradeChoice(BaseModel):
    value: Literal[1, 2, 3, 4]
    label: str


class SemesterChoice(BaseModel):
    value: Literal["first", "second"]
    label: str


class Catalog(BaseModel):
    colleges: List[Category]
    resource_types: List[Category]
    grades: List[GradeChoice]
    semesters: List[SemesterChoice]
    years: List[int]


class ResourceFields(Input):
    title: str = Field(min_length=1, max_length=200)
    college_ids: List[str] = Field(min_length=1)
    course_id: str
    type_id: str
    grades: List[Literal[1, 2, 3, 4]] = []
    semester: Optional[Literal["first", "second"]] = None
    year: Optional[int] = None
    source: Optional[str] = None
    version: Optional[str] = None
    description: Optional[str] = None
    file_ids: List[str] = Field(min_length=1, max_length=10)
    request_id: Optional[str] = None
    share_confirmed: Literal[True]


class Attachment(BaseModel):
    id: str
    filename: str
    content_type: str
    size_bytes: int
    preview_supported: bool


class Resource(BaseModel):
    id: str
    title: str
    colleges: List[Category]
    course: Course
    resource_type: Category
    grades: List[Literal[1, 2, 3, 4]]
    semester: Optional[Literal["first", "second"]]
    year: Optional[int]
    source: Optional[str]
    version: Optional[str]
    description: Optional[str]
    request_id: Optional[str]
    files: List[Attachment]
    file_count: int
    review_status: Literal["pending", "approved", "rejected"]
    safety_status: Literal["checking", "passed", "failed"]
    visibility: Literal["published", "hidden", "withdrawn"]
    download_count: int
    created_at: str
    updated_at: str


class OwnResource(Resource):
    review_reason: Optional[str]
    visibility_reason: Optional[str]
    safety_reason: Optional[str]
    can_edit: bool
    can_withdraw: bool


class Uploader(BaseModel):
    id: str
    display_name: str


class AdminResource(OwnResource):
    uploader: Uploader


class RequestFields(Input):
    title: str
    description: str
    college_ids: List[str] = []
    course_id: Optional[str] = None
    type_id: Optional[str] = None
    grades: List[Literal[1, 2, 3, 4]] = []
    semester: Optional[Literal["first", "second"]] = None
    year: Optional[int] = None


class RequestItem(BaseModel):
    id: str
    title: str
    description: str
    colleges: List[Category]
    course: Optional[Course]
    resource_type: Optional[Category]
    grades: List[Literal[1, 2, 3, 4]]
    semester: Optional[Literal["first", "second"]]
    year: Optional[int]
    status: Literal["open", "completed", "closed"]
    submission_count: int
    created_at: str
    updated_at: str


class UploadConfig(BaseModel):
    max_file_size_bytes: int
    allowed_extensions: List[str]
    max_attachments: int


class UploadInit(Input):
    filename: str
    size_bytes: int = Field(gt=0)
    content_type: str
    sha256: Optional[str] = None


class UploadPlan(BaseModel):
    upload_id: str
    method: Literal["PUT"]
    url: str
    headers: Dict[str, str]
    expires_at: str


class UploadState(BaseModel):
    upload_id: str
    status: Literal["uploading", "checking", "ready", "failed"]
    file_id: Optional[str]
    filename: str
    reason: Optional[str]


class FileAccess(BaseModel):
    url: str
    expires_at: str
    filename: str
    content_type: str
    size_bytes: int


class FileRequest(Input):
    resource_id: str


class Review(Input):
    decision: Literal["approved", "rejected"]
    reason: Optional[str] = None


class Visibility(Input):
    visibility: Literal["published", "hidden"]
    reason: Optional[str] = None


class Categories(Input):
    college_ids: Optional[List[str]] = None
    course_id: Optional[str] = None
    type_id: Optional[str] = None
    grades: Optional[List[Literal[1, 2, 3, 4]]] = None
    semester: Optional[Literal["first", "second"]] = None
    year: Optional[int] = None


class Batch(Input):
    resource_ids: List[str] = Field(min_length=1, max_length=100)
    action: Literal["approve", "reject", "hide", "publish", "update_categories"]
    reason: Optional[str] = None
    categories: Optional[Categories] = None


class Failure(BaseModel):
    id: str
    code: str
    message: str


class BatchResult(BaseModel):
    success_ids: List[str]
    failures: List[Failure]


class CategoryInput(Input):
    name: str


class CourseInput(CategoryInput):
    college_ids: List[str]
    aliases: List[str] = []


class Dashboard(BaseModel):
    resource_count: int
    pending_count: int
    open_request_count: int


class Audit(BaseModel):
    id: int
    actor: str
    action: str
    target: str
    reason: Optional[str]
    at: str


def partial(name, model, extra=None):
    fields = {k: (v.annotation, None) for k, v in model.model_fields.items()}
    fields.update(extra or {})
    return create_model(name, __base__=Input, **fields)


UpdateResource = partial("UpdateResource", ResourceFields)
UpdateRequest = partial(
    "UpdateRequest",
    RequestFields,
    {"status": (Optional[Literal["open", "closed", "completed"]], None)},
)
UpdateCategory = partial(
    "UpdateCategory", CategoryInput, {"active": (Optional[bool], None)}
)
UpdateCourse = partial("UpdateCourse", CourseInput, {"active": (Optional[bool], None)})


def install(app):
    def schema():
        if app.openapi_schema:
            return app.openapi_schema
        result = get_openapi(title=app.title, version=app.version, routes=app.routes)
        components = result.setdefault("components", {}).setdefault("schemas", {})
        result["components"]["securitySchemes"] = {
            "Session": {"type": "apiKey", "in": "cookie", "name": "yixue_session"},
            "PendingRegistration": {
                "type": "apiKey",
                "in": "cookie",
                "name": "yixue_registration",
            },
        }

        def ref(model):
            if model is None:
                return {"type": "null"}
            definition = model.model_json_schema(
                ref_template="#/components/schemas/{model}"
            )
            components.update(definition.pop("$defs", {}))
            components[model.__name__] = definition
            return {"$ref": "#/components/schemas/" + model.__name__}

        def paged(model):
            return {
                "type": "object",
                "required": ["items", "total", "page", "page_size"],
                "properties": {
                    "items": {"type": "array", "items": ref(model)},
                    "total": {"type": "integer"},
                    "page": {"type": "integer"},
                    "page_size": {"type": "integer"},
                },
            }

        for path, ops in result["paths"].items():
            if not path.startswith("/api/v1/"):
                continue
            short = path[len("/api/v1") :]
            for method, op in ops.items():
                op["tags"] = ["v1"]
                # Stable IDs are the generated frontend function names.
                op["operationId"] = method + "".join(
                    (
                        ("By" + part[1:-1].title())
                        if part.startswith("{")
                        else "".join(word.title() for word in part.split("-"))
                    )
                    for part in short.strip("/").split("/")
                )
                inp = None
                output = None
                is_page = False
                op["security"] = (
                    []
                    if short
                    in (
                        "/auth/start",
                        "/auth/verify",
                        "/auth/methods",
                        "/auth/password",
                    )
                    or short.endswith("/content")
                    else [{"Session": []}]
                )
                if short in ("/auth/registration", "/auth/register"):
                    op["security"] = [{"PendingRegistration": []}]
                op["parameters"] = []
                for name in ("id", "token"):
                    if "{" + name + "}" in short:
                        op["parameters"].append(
                            {
                                "name": name,
                                "in": "path",
                                "required": True,
                                "schema": {"type": "string"},
                            }
                        )
                if short == "/auth/start":
                    inp, output = Start, Challenge
                elif short == "/auth/verify":
                    inp, output = Verify, VerifyResult
                elif short == "/auth/registration":
                    output = RegistrationInfo
                elif short == "/auth/register":
                    inp, output = Register, Authenticated
                elif short == "/auth/me":
                    output = User
                elif short == "/auth/methods":
                    output = AuthMethods
                elif short == "/auth/password":
                    inp, output = PasswordLogin, Authenticated
                elif short == "/auth/change-password":
                    inp = PasswordChange
                elif short == "/admin/accounts":
                    if method == "get":
                        output, is_page = ManagedAccount, True
                    else:
                        inp, output = AccountBatch, ProvisionedBatch
                elif short == "/admin/accounts/{id}":
                    inp, output = AccountStatus, ManagedAccount
                elif short == "/admin/accounts/{id}/reset-password":
                    output = ProvisionedAccount
                elif short == "/catalog":
                    output = Catalog
                elif short == "/uploads/config":
                    output = UploadConfig
                elif short == "/uploads/presign":
                    inp, output = UploadInit, UploadPlan
                elif short.startswith("/uploads/") and not short.endswith("/content"):
                    output = UploadState if method != "delete" else None
                elif short.startswith("/files/"):
                    output = FileAccess
                    if method == "post":
                        inp = FileRequest
                    else:
                        op["parameters"].append(
                            {
                                "name": "resource_id",
                                "in": "query",
                                "required": True,
                                "schema": {"type": "string"},
                            }
                        )
                elif short == "/admin/dashboard":
                    output = Dashboard
                elif short == "/admin/audit":
                    output = Audit
                    is_page = True
                elif short.endswith("/resources/batch"):
                    inp, output = Batch, BatchResult
                elif "/resources" in short:
                    output = (
                        AdminResource
                        if short.startswith("/admin/")
                        else (
                            OwnResource
                            if short.startswith("/users/me/") or method == "post"
                            else Resource
                        )
                    )
                    is_page = method == "get" and short.endswith("/resources")
                    if method == "post" and short.endswith("/resources"):
                        inp = ResourceFields
                    elif method == "patch" and short.endswith("/visibility"):
                        inp = Visibility
                    elif method == "patch":
                        inp = UpdateResource
                    elif method == "post" and short.endswith("/review"):
                        inp = Review
                elif "/requests" in short:
                    output = RequestItem
                    is_page = method == "get" and short.endswith("/requests")
                    if method == "post":
                        inp = RequestFields
                    elif method == "patch":
                        inp = UpdateRequest
                elif "/courses" in short:
                    output = Course
                    is_page = method == "get" and short.endswith("/courses")
                    if method == "post":
                        inp = CourseInput
                    elif method == "patch":
                        inp = UpdateCourse
                elif "/colleges" in short or "/resource-types" in short:
                    output = Category
                    is_page = method == "get"
                    if method == "post":
                        inp = CategoryInput
                    elif method == "patch":
                        inp = UpdateCategory
                if is_page:
                    for name in (
                        "keyword",
                        "sort",
                        "review_status",
                        "visibility",
                        "safety_status",
                        "request_id",
                        "status",
                    ):
                        op["parameters"].append(
                            {
                                "name": name,
                                "in": "query",
                                "schema": {
                                    "type": "string",
                                    **(
                                        {
                                            "enum": {
                                                "sort": [
                                                    "latest",
                                                    "year_desc",
                                                    "popular",
                                                ],
                                                "review_status": [
                                                    "pending",
                                                    "approved",
                                                    "rejected",
                                                ],
                                                "visibility": [
                                                    "published",
                                                    "hidden",
                                                    "withdrawn",
                                                ],
                                                "safety_status": [
                                                    "checking",
                                                    "passed",
                                                    "failed",
                                                ],
                                                "status": [
                                                    "open",
                                                    "completed",
                                                    "closed",
                                                ],
                                            }[name]
                                        }
                                        if name
                                        in (
                                            "sort",
                                            "review_status",
                                            "visibility",
                                            "safety_status",
                                            "status",
                                        )
                                        else {}
                                    ),
                                },
                            }
                        )
                    for name in (
                        "college_ids",
                        "course_ids",
                        "type_ids",
                        "grades",
                        "semesters",
                        "years",
                    ):
                        op["parameters"].append(
                            {
                                "name": name,
                                "in": "query",
                                "style": "form",
                                "explode": True,
                                "schema": {
                                    "type": "array",
                                    "items": (
                                        {"type": "integer", "enum": [1, 2, 3, 4]}
                                        if name == "grades"
                                        else (
                                            {
                                                "type": "string",
                                                "enum": ["first", "second"],
                                            }
                                            if name == "semesters"
                                            else (
                                                {"type": "integer"}
                                                if name == "years"
                                                else {"type": "string"}
                                            )
                                        )
                                    ),
                                },
                            }
                        )
                    for name, default in [("page", 1), ("page_size", 20)]:
                        op["parameters"].append(
                            {
                                "name": name,
                                "in": "query",
                                "schema": {
                                    "type": "integer",
                                    "minimum": 1,
                                    "default": default,
                                    **({"maximum": 100} if name == "page_size" else {}),
                                },
                            }
                        )
                if inp:
                    op["requestBody"] = {
                        "required": True,
                        "content": {"application/json": {"schema": ref(inp)}},
                    }
                if method == "post" and short.endswith("/resources"):
                    op["parameters"].append(
                        {
                            "name": "Idempotency-Key",
                            "in": "header",
                            "required": True,
                            "schema": {"type": "string", "maxLength": 200},
                        }
                    )
                success = (
                    "201"
                    if method == "post"
                    and (
                        short.endswith("/resources")
                        or short
                        in (
                            "/admin/requests",
                            "/admin/courses",
                            "/admin/colleges",
                            "/admin/resource-types",
                            "/admin/accounts",
                        )
                    )
                    else "200"
                )
                data_schema = paged(output) if is_page else ref(output)
                envelope = {
                    "type": "object",
                    "required": ["code", "message", "data"],
                    "properties": {
                        "code": {"const": "OK"},
                        "message": {"type": "string"},
                        "data": data_schema,
                    },
                }
                envelope_name = (
                    output.__name__ + ("Page" if is_page else "") if output else "Null"
                ) + "Response"
                components[envelope_name] = envelope
                op["responses"] = {
                    success: {
                        "description": "Success",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/" + envelope_name
                                }
                            }
                        },
                    }
                }
                error = {
                    "type": "object",
                    "required": ["code", "message", "data"],
                    "properties": {
                        "code": {"type": "string"},
                        "message": {"type": "string"},
                        "data": {"type": "null"},
                    },
                }
                components["ErrorResponse"] = error
                for status in (
                    "400",
                    "401",
                    "403",
                    "404",
                    "409",
                    "413",
                    "415",
                    "416",
                    "422",
                    "429",
                    "500",
                    "503",
                ):
                    op["responses"][status] = {
                        "description": "Business error",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                            }
                        },
                    }
                if short.endswith("/content"):
                    op["parameters"].append(
                        {
                            "name": "X-Upload-Token",
                            "in": "header",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    )
                    op["requestBody"] = {
                        "required": True,
                        "content": {
                            "application/octet-stream": {
                                "schema": {"type": "string", "format": "binary"}
                            }
                        },
                    }
                if short.startswith("/file-content/"):
                    op["parameters"].append(
                        {"name": "Range", "in": "header", "schema": {"type": "string"}}
                    )
                    for status in ("200", "206"):
                        op["responses"][status] = {
                            "description": "Authorized file bytes",
                            "content": {
                                "application/octet-stream": {
                                    "schema": {"type": "string", "format": "binary"}
                                }
                            },
                        }
        app.openapi_schema = result
        return result

    app.openapi = schema
