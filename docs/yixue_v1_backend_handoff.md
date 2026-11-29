# 逸学 V1 前后端联调交接

本交接记录当前 React 前端实际发出的请求、依赖的字段和联调顺序。项目范围见同分支的 [逸学 V1 开发计划](./yixue_v1_development_plan_updated.md)，前端代码位于 [`frontend-v1` 的 `frontend/` 目录](https://github.com/alaskevin2006-del/Yixue/tree/frontend-v1/frontend)。接口路径以 `frontend/src/api/client.ts` 为准，数据结构见 `frontend/src/api/types.ts`，上传流程见 `frontend/src/api/upload.ts`。

本分支已于 2026-11-28 接入真实后端与首次注册；运行方法见 [backend/README](../backend/README.md)，本次认证契约变更见 [注册交接](v1-registration-handoff.md)。以下 Mock 启动仅用于演示。

## 从本地开始

在 `frontend-v1` 分支进入 `frontend/`，执行 `npm ci` 和 `npm run dev`。默认由 MSW 提供本地演示，可使用 `student@example.test` 和验证码 `123456`。演示投稿、文件和登录验证码由本地 Mock 管理，正式邮件发送、会话、附件存储和审核需要后端接入。

联调时在 `frontend/.env.local` 写入以下配置，将端口换成后端实际监听端口，然后重启 Vite。

```dotenv
VITE_ENABLE_MOCKS=false
YIXUE_API_PROXY=http://127.0.0.1:8000
```

浏览器统一请求同源 `/api/v1`，Vite 开发环境代理到后端。生产环境也需要在站点同源转发 `/api/v1`，并让前端页面的直接访问和刷新回退到 `index.html`。对外分享链接可通过 `VITE_SITE_URL` 指定正式站点域名。

## 公共响应和会话

- API 路径都带 `/api/v1`。下表省略这个前缀。
- 成功响应为 `{"code":"OK","message":"success","data":...}`。退出和取消上传可返回 `data: null`，前端仍需要 JSON 成功响应。
- 错误使用合适的 HTTP 状态和 `{ code, message, data }` 结构。表单会直接展示 `message`。未登录用 `401`，权限不足用 `403`，重发过快用 `429`。
- 分页响应中的 `data` 为 `{ items, total, page, page_size }`。`total` 是当前筛选后的总量，`page` 从 1 开始。
- 登录成功后由后端设置会话 Cookie。前端使用同源 Cookie 请求。未登录访问受保护页面会进入 `/login`，成功后回到原页面。

## 邮箱验证码

| 请求 | 前端传入 | 前端使用的响应 |
| --- | --- | --- |
| `POST /auth/start` | `{ email, return_to }` | `{ mode: "code", challenge_id, expires_in, resend_after }` |
| `POST /auth/verify` | `{ challenge_id, code }` | 旧账号 `{ status: "authenticated", user, return_to }` 并设置会话；新邮箱 `{ status: "registration_required", return_to }` 并设置待注册 Cookie |
| `GET /auth/registration` | 待注册 Cookie | `{ email, suggested_display_name, return_to, expires_in }` |
| `POST /auth/register` | `{ display_name }` 与待注册 Cookie | `{ status: "authenticated", user, return_to }`，原子建号并设置会话 |
| `GET /auth/me` | 当前会话 Cookie | 同一用户对象，`role` 为 `user` 或 `admin`，未登录返回 `401` |
| `POST /auth/logout` | 当前会话 Cookie | 清除会话并返回成功 JSON |

`expires_in` 和 `resend_after` 以秒为单位。当前产品需要 **30 秒重发间隔**，本地 Mock 已执行这个限制。正式环境请在服务端同样按 30 秒限流，并返回 `resend_after: 30`，页面按接口值倒计时。校内邮箱范围、验证码有效期、错误次数限制由后端实现；新邮箱验证后只获得10分钟待注册凭据，确认昵称才建号，其中有效期以 `expires_in` 告知前端。

## 资料与征集接口

| 请求 | 用途与关键字段 |
| --- | --- |
| `GET /catalog` | 返回 `colleges`、`resource_types`、`grades`、`semesters`，可选 `years`。分类项为 `{ id, name, active }`，年级和学期选项为 `{ value, label }`。 |
| `GET /courses`、`GET /courses/:id` | 资料筛选和投稿选课。课程记录另含 `college_ids` 和 `aliases`。列表支持 `keyword`、`college_ids` 和分页。 |
| `GET /resources`、`GET /resources/:id` | 首页、资料索引和详情。详情另含 `description` 和 `request_id`。 |
| `GET /requests`、`GET /requests/:id` | 资料征集与详情。列表支持 `status`、`keyword`、`college_ids` 和分页。状态为 `open`、`completed`、`closed`。 |
| `GET /admin/dashboard` | 当前管理端所需汇总 `{ resource_count, pending_count, open_request_count }`。 |

资料索引使用 `keyword`、`sort`、`page` 和 `page_size`。排序为 `latest`、`year_desc` 或 `popular`。多选条件使用可重复查询参数 `college_ids`、`course_ids`、`type_ids`、`grades`、`semesters`、`years`，例如 `college_ids=cs&college_ids=se`。前端从列表的 `total` 读取学院入口数量及征集各状态数量，有些统计查询会传 `page_size=1`。

资料的 `title` 用于标题展示，附件的 `filename` 保存上传原名，用于附件展示和下载。文件大小传整数 `size_bytes`，前端负责单位换算。资料 `files` 中每项需提供 `id`、`filename`、`content_type`、`size_bytes` 和 `preview_supported`。如附件不能下载，显式返回 `download_supported: false`。`archive_code` 可选，有值时优先展示。年份用数字或 `null`，学期用 `first`、`second` 或 `null`，日期使用可解析的 ISO 8601 字符串。

征集详情的 `colleges`、`course`、`resource_type`、`grades`、`semester` 和 `year` 用于预填投稿。可关联投稿的征集必须仍为 `open`，提交时需要后端重新校验。

## 投稿、文件检查与发布

| 步骤 | 请求 | 前后端约定 |
| --- | --- | --- |
| 获取上传限制 | `GET /uploads/config` | 返回 `max_file_size_bytes`、`allowed_extensions`、`max_attachments`。 |
| 申请上传计划 | `POST /uploads/presign` | 请求 `{ filename, size_bytes, content_type }`。返回 `{ upload_id, method, url, headers, expires_at, form_fields? }`。 |
| 上传文件 | 按上传计划访问 `url` | `PUT` 发送原始文件，`POST` 使用 `form_fields` 和名为 `file` 的表单字段。前端按计划附上 `headers`。 |
| 确认传输 | `POST /uploads/:id/complete` | 允许空请求体或 `{}`，返回 `{ upload_id, status, file_id, filename, reason }`。 |
| 查询检查结果 | `GET /uploads/:id` | `checking` 时前端每 2 秒轮询，最多 25 次。`ready` 必须带 `file_id`，`failed` 建议提供可展示的 `reason`。 |
| 移除或失败清理 | `DELETE /uploads/:id` | 清理未发布上传，返回成功 JSON。 |
| 提交资料 | `POST /resources` | JSON 提交资料字段，带 `Idempotency-Key` 请求头，成功返回 `ResourceDetail`。 |

提交资料包含 `title`、`college_ids`、`course_id`、`type_id`、`grades`、`semester`、`year`、`source`、`version`、`description`、`file_ids`、`request_id` 和 `share_confirmed: true`。服务端需确认文件已检查通过且归当前用户所有，确认课程、学院与征集关系有效。前端对相同表单重试会沿用同一个幂等键，后端应返回原提交结果，避免生成重复资料。响应包含 `visibility`、`safety_status` 和 `review_status`，提交结果页按可见性和审核状态显示提示。

## 预览和下载

- `GET /files/:id/preview?resource_id=...` 申请预览链接。
- `POST /files/:id/download` 使用 `{ resource_id }` 申请下载链接。
- 两者返回 `{ url, expires_at, filename, content_type, size_bytes }`。`url` 可为同源路径或可访问的临时链接。签发前检查会话、资料可见性及附件归属。
- 如使用跨域对象存储，放行前端来源对签名地址的上传和预览请求。PDF 在线阅读需要能读取 PDF 响应，支持 Range 请求可避免打开大文件时一次性加载全部内容。
- 跨域下载地址的响应应设置 `Content-Disposition: attachment` 并带原始文件名，以便浏览器按附件保存。

## 推荐的联调顺序

1. 打通邮件验证码、会话 Cookie、登录回跳和退出，确认 30 秒内服务端拒绝重发。
2. 联调首页、学院筛选、资料分页和征集状态总数，核对空列表和 `401` 场景。
3. 走通征集详情 → 响应投稿 → 上传检查 → 提交，验证失败提示、移除文件及同键重试。
4. 用提交后的资料检查标题与原始文件名分别显示，验证 PDF 预览、下载和详情直链刷新。

当前接口类型由前端手写。后端确定 OpenAPI 后，优先对齐正式字段、枚举和错误响应，再用生成类型替换手写契约。

---

## 2026-11-28：本地真实 V1 后端交付补充

本分支 `codex/v1-backend` 基于已核实前端 `d9282d95f17f84716b758bd73775d39da69ae018`；本交接与方案原文取自 docs 分支 `d7426db671c509f8296ab843d4261e3f9eb4a77c`。旧项目目录及远程分支未修改。

- [启动与隔离收信命令](../backend/README.md)
- [B3–B9 逐契约验收矩阵](./v1-backend-acceptance.md)
- [输入差异、范围与剩余项](./v1-backend-progress.md)
- [集市当前/历史认证及许可核对](./v1-auth-source-review.md)
- [冻结 OpenAPI](../openapi.json)
- [最终全量测试日志](./evidence/all-tests.log)、[前端构建与 lint](./evidence/frontend-checks.log)

本轮认证已经用户确认：学校分配的 `NetID@mail2.sysu.edu.cn` 邮箱收验证码；不是共享集市登录态，也不是校园邮箱密码登录。生产默认且仅允许学生精确域，合成测试域需要显式隔离配置。随机短期验证码、30 秒重发、五次尝试限制、单次消费、Cookie 会话均由后端执行。

实际文件存储位于私有目录，SQLite 持久化；上传完成不信任客户端声明，必须验证实际字节/格式与归属。普通待审投稿安全检查后公开；编辑、拒绝、隐藏、撤回及批处理遵循附录状态规则。已签发的文件访问 URL 在读取时再次检查会话与资源状态。

前端关闭 Mock 的桌面/手机视口主链已实际执行，PDF.js 官方 legacy 构建解决现有浏览器缺少 Map upsert 的渲染错误。本人管理及完整后台接口已有后端 HTTP 验证，原前端尚无对应完整管理页面。

校园邮件实投、生产杀毒器、生产容量、云存储、真机与正式部署未验；未发真实邮件、导入真实课件、读取生产凭证、推送或合并。运行时测试数据、邮箱原件、token 与私有文件不提交仓库。

### 同日增量：学生域与发件配置收紧

[统一邮箱规则](../backend/identity.py) 同时覆盖发码、验码及每次会话检查，遗留校外session拒绝、校外challenge消费失效；生产默认精确学生域不变，合成域仅隔离开发配置。登录页显式说明仅支持 `@mail2.sysu.edu.cn`，校外地址展示后端友好错误。

[SMTP适配器](../backend/mail.py) 为隐式TLS显式传入默认可信SSLContext；STARTTLS同样验证证书及主机名，认证在TLS完成后进行。生产校验host、port、From和用户名/密码配对；无认证relay需显式声明已批准。`python -m backend.mail --diagnose` 仅静态校验当前环境，不联系外部服务、不发信、不输出凭证。

配置接通说明见 [README](../backend/README.md#发件配置最短接通路径)。本轮仍未获正式SMTP配置、未校园实投，未推送/部署。

## 2026-11-29 B11增量

此前“OpenAPI部分类型过宽、未接Orval”的记录已由本地B11增量推进：生成调用进入现有页面，冻结/生成检查、重复键筛选、null与文件链均有新增回归。当前实现和证据以 [B11生成契约交接](v1-b11-generated-contract.md) 为准；原独立frontend-v1版本及生产未验边界不变。
