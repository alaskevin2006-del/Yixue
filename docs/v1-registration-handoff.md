# V1 邮箱验证后的首次注册

2026-11-28，基于 `612984f91f2ca4464e8e41f6bd8abcf74cb3d4d7`，本独立工作区 `codex/v1-backend` 的本地增量。未推送、合并、部署、外发邮件、读取生产凭证或使用真实课件。

## 当前行为

未登录用户访问站内页，原始 path/query/hash 随邮箱验证请求保存。必须先通过实际随机 OTP 验证邮箱控制权；默认学生域严格为 `mail2.sysu.edu.cn`，后缀本身不能登录。隔离测试显式使用 `example.test` 和仅回环接收的 SMTP。

- 旧账号：OTP 成功后建立会话，直接回到原页，保留原 ID、角色和昵称；历史无昵称用户显示邮箱前缀。
- 新邮箱：OTP 成功后进入真实 `/register` 页面，预填可编辑昵称。只需点击“确认并进入”，无需密码、第二次 OTP 或额外身份字段。确认前不建用户、不发站内会话；注册页可刷新继续。
- 已有会话：访问带 `return_to` 的登录页直接回原页，不再发送验证码。

## API 契约变更

路径省略 `/api/v1`，响应仍使用 `{code,message,data}` 信封。此为 `/auth/verify` 的响应结构变更，前后端须同步更新；旧的直接 User 响应不再适用。

| 请求 | 输入 | data |
|---|---|---|
| POST `/auth/start` | `{email,return_to}` | 原验证码 challenge 结构，仍30秒重发 |
| POST `/auth/verify` | `{challenge_id,code}` | 旧账号 `{status:"authenticated",user,return_to}`；新邮箱 `{status:"registration_required",return_to}` |
| GET `/auth/registration` | 待注册 Cookie | `{email,suggested_display_name,return_to,expires_in}` |
| POST `/auth/register` | 待注册 Cookie、`{display_name}` | `{status:"authenticated",user,return_to}` |

昵称去首尾空白后为1–30个字符，拒绝控制/格式字符和额外字段。客户端不能指定邮箱、角色或回跳地址。角色仅取服务端既有用户或管理员 allowlist。新页面、API client/types、Mock、dev_seed、所有真实测试登录 helper 均采用此契约。[OpenAPI](../openapi.json) 已冻结40路径，并与运行时逐对象比较相等。

## 凭据与数据迁移

`yixue_registration` 为随机256位凭据，数据库仅存 SHA-256 摘要。有效期600秒，HttpOnly、SameSite=Lax、生产 Secure，Path 为 `/api/v1/auth`；它不能作为 `yixue_session` 使用，不能访问 catalog、资料或管理接口。GET pending 信息不续期。过期/伪造凭据拒绝；消费后重放拒绝。

`POST /auth/register` 在一个 SQLite `BEGIN IMMEDIATE` 事务中检查凭据、建号或读取并发已建立的原用户、消费凭据、记录新会话；提交成功才返回 Cookie。唯一邮箱约束和事务串行化避免重复账号。并发已有用户的角色/昵称不会被覆盖；验证切换身份会撤销请求携带的旧 session/pending。写请求沿用 Origin 与 Sec-Fetch-Site 检查。

回跳只允许站内路径，拒绝外站、协议相对URL、反斜杠、控制字符及编码绕过；登录/注册自身回跳归一到 `/`。服务端保存并返回原 query/hash，注册提交不能覆盖。

启动迁移只新增 `pending_registrations` 和 nullable `users.display_name`；重复启动安全，旧用户、角色、session、资源数据不清空。维护命令增加删除过期待注册凭据。迁移测试使用启动前真正的旧表结构和既有会话，另有历史无昵称账号通过真实 OTP 直接登录的浏览器回归。

## 验证与复现

首次实现前，5个注册回归在旧代码上均失败（旧verify直接返回User、无注册接口）。实现后扩展为8个后端注册测试，并修改桌面1440×1000、手机390×844的真实浏览器场景。最后全量 **50 passed in 68.17s**，结果记录在 [完整测试日志](evidence/registration-full-tests.log) 与 [摘要](evidence/registration-summary.json)。

真实浏览器关闭 MSW 并阻止 service worker，使用真实回环 HTTP/SMTP、随机邮件 OTP、SQLite、文件上传/检查、PDF预览和下载。两种视口均覆盖：

1. 从运行时创建的开放征集 `/upload?request_id=<id>` 进入；新邮箱验码后站内 catalog 仍401，注册页刷新一次，昵称预填并可修改；注册后完整 URL 与“正在响应征集 · 浏览器联调征集”横幅均保留。
2. 继续合成PDF投稿、详情刷新、预览、原名下载与字节比对、后端重启后仍可访问。
3. 已有会话访问 `/login?return_to=<encoded upload query>` 后直接回该投稿页，横幅保留且 `/auth/start` 次数不增加。
4. 退出后历史无昵称账号真实 OTP 登录直接回同一带 query 投稿页；横幅保留，不出现注册页；整场只有一次注册POST，新账号数据库只有一行。

后端专项涵盖未验证注册拒绝、旧账号错误OTP拒绝、pending刷新/重启、过期/伪造/重复消费、6并发仅1成功、客户端注入邮箱/角色拒绝、CSRF拒绝、域规则重新校验、服务端管理员角色、并发已有身份保留、身份切换旧会话撤销、旧库迁移与安全回跳。生产 Cookie 属性使用明确的本地夹具检查，未运行生产部署或外部SMTP；真实业务集成没有伪造登录替代OTP。

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/v1 -q
cd frontend
npm run build
npm run lint
```

前端 TypeScript、Vite build、ESLint 通过；原有PDF大包提示仍在，不是构建失败。此环境无全局node时使用 [README](../backend/README.md) 中 bundled runtime。

## 演示与证据边界

MSW 新邮箱也走注册页面、支持刷新；演示已有账号直接登录。演示账号留在浏览器存储，页面明确显示“本地演示”。[独立烟测脚本](../scripts/check-registration-mock.py) 及 [日志](evidence/registration-mock-ui.log) 仅验证演示UI，不计入后端接受结果。该脚本先前在退出请求完成前整页导航，已改为等待登录页出现；没有为测试修改产品退出语义。

真实校园邮件投递、生产 HTTPS/反向代理/扫描器、真机移动端及生产容量仍未验。注册截图与DB/邮件/Cookie/证书私钥仅保留在忽略或临时目录，不提交。
