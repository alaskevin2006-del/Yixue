# 逸学 V1 本地后端

独立实现 FastAPI + SQLite + 私有本地文件；实际 React 前端 `frontend/` 用同源 `/api/v1` 代理联调。无万能验证码、无预置账号密码、无生产凭证。默认仅允许 `NetID@mail2.sysu.edu.cn`，本轮只验证邮箱控制权，不共享集市/UniSSO 登录态。

## 安装

在独立克隆 `Yixue-v1-backend` 根目录，Python 3.9+、Node 22.13+/24：

```sh
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-lock.txt
.venv/bin/python -m playwright install chromium
cd frontend
npm ci
cd ..
```

`requirements-lock.txt` 为本次完整本地验证环境的精确版本；最小运行依赖见 `requirements.txt`，开发依赖见 `requirements-dev.txt`。前端沿用原 `package-lock.json`。

## 隔离联调（真实持久化与实际 SMTP 收信，不外发）

终端一：

```sh
.venv/bin/python -m backend.dev_smtp --directory .local/mail
```

终端二：显式测试域只用于此隔离实例。allowlist 邮箱首次验证后确认昵称完成注册，服务端授予管理员身份；用户名本身不授予权限。

```sh
export YIXUE_ENV=development
export YIXUE_DATA_DIR=.local/v1
export YIXUE_EMAIL_DOMAINS=example.test
export YIXUE_ADMIN_EMAILS=admin@example.test
export YIXUE_SMTP_HOST=127.0.0.1
export YIXUE_SMTP_PORT=1025
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

终端三：可选地通过真实 HTTP 创建合成学院/课程/征集，无课件导入；脚本会拒绝重复填充。

```sh
YIXUE_ENV=development YIXUE_EMAIL_DOMAINS=example.test \
  .venv/bin/python -m backend.dev_seed
```

终端四：

```sh
cd frontend
VITE_ENABLE_MOCKS=false YIXUE_API_PROXY=http://127.0.0.1:8000 npm run dev
```

打开 http://127.0.0.1:5173，输入任意 `@example.test` 合成邮箱并点击发送验证码。只在本机操作员终端读隔离收件箱：

```sh
.venv/bin/python -m backend.dev_inbox student@example.test
```

把实际收到的随机验证码填入前端。旧账号直接返回原页；新邮箱进入 `/register`，昵称自动预填且可修改，点击“确认并进入”后返回原页，无需第二次验证码或密码。注册确认前没有站内访问权限；注册页刷新可在10分钟内继续。没有 HTTP 验证码查询口，也没有固定密码/验证码。合成邮件 `.local/mail`、DB `.local/v1/v1.sqlite3`、私有文件 `.local/v1/files` 均不提交。

默认配置不设置 `YIXUE_EMAIL_DOMAINS` 时精确允许 `mail2.sysu.edu.cn`；开发 SMTP 即使接收校园格式地址也只落本地收件箱，不实投。本轮未使用正式发信服务。生产模板仅说明配置，不能直接部署或作为发信授权。

## 验证与维护

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/v1 -q
cd frontend
npm run build
npm run lint
```

浏览器测试优先用 PATH 中 `node`，或 `YIXUE_NODE=/absolute/path/node`。需要允许绑定回环端口、启动 Chromium。测试以随机端口起后端/SMTP，前端测试使用5178并强制关闭 Mock，端口冲突会失败。真实30秒重发测试会实际等待。

```sh
.venv/bin/python -m backend.maintenance
```

维护只删除过期超过24小时且没有任何资料引用的上传、孤立临时文件和过期授权；不删除资料引用的文件。生产运行前需要单独安排。

访问 `/openapi.json` 获得当前 schema，仓库根 `openapi.json` 为冻结副本。所有写入经 SQLite `BEGIN IMMEDIATE` 事务；幂等键绑定用户和请求内容；批处理逐项 savepoint，返回成功与失败明细。私有文件路径不暴露。上传计划是短期能力token，完成后不可覆盖；文件读取还需会话且实时重查归属/状态。

## 生产边界

- 配置分离见 `development.env.example` 与 `production.env.example`。生产要求HTTPS来源、Secure Cookie、SMTP TLS、学生精确域和扫描器；环境变量凭证不放仓库。
- 文件上限20MiB、最多10附件；PDF/PNG/JPEG可预览；DOCX/PPTX/XLSX/ZIP仅下载，旧二进制Office不支持。
- 默认开发检查为文件格式/完整性/活动内容/压缩包边界校验。生产需实际扫描器；外部扫描失败或超时不放行。
- 目前本地私有磁盘方案，不是云对象存储；本地同源HTTPS、停写备份/新目录恢复和真实ClamAV接线已验，正式部署/官方病毒库/生产容量仍未验，见 [运维验收](../docs/v1-operations-acceptance.md)。
- 不默认记录 HTTP access log，避免把短期下载token写入日志。部署时反向代理也应脱敏该路径。
- 完整状态、证据及不能核验项见 [验收矩阵](../docs/v1-backend-acceptance.md) 与 [进度](../docs/v1-backend-progress.md)。

## 当前工作区的 Node 运行时

本机当前 shell 没有全局 `node/npm`。本次实际使用 Codex bundled Node 24.22.3；无需更改系统安装即可启动已安装好的前端：

```sh
cd /Users/s18859psp/Documents/ChatGPT/yixue/Yixue-v1-backend/frontend
VITE_ENABLE_MOCKS=false YIXUE_API_PROXY=http://127.0.0.1:8000 \
  /Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node \
  node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173
```

本次前端安装最终通过 `pnpm dlx npm@11.6.2 ci --ignore-scripts` 严格使用原 npm lock；未提交 pnpm lock，未变更前端依赖版本声明或 npm lock。

## 发件配置最短接通路径

先向**允许为逸学代发邮件**的服务取得 SMTP host、port、TLS方式（`tls` 隐式TLS或 `starttls`）、发件邮箱、SMTP用户名与授权码；若使用已获批准且无需认证的 relay，显式设 `YIXUE_SMTP_APPROVED_RELAY=true` 并同时留空用户名和密码。自有发件域按该服务商要求完成域名/DNS验证。通过部署环境的 secret 注入配置，**不要使用学生邮箱登录密码**，不要提交授权码。生产会拒绝缺失/占位host、不合法From、明文SMTP以及不成对的认证信息；开发仍只允许回环SMTP。配置仅代表可尝试连接，正式接通还需获准后验证投递、退信和校园收件策略，本轮没有实投。

检查当前进程环境中的发件配置（不读取 `.env`，不查DNS、不连接、不发信，不输出host、发件邮箱、用户名、密码或验证码）：

```sh
.venv/bin/python -m backend.mail --diagnose
```

不传参数也只做同样的离线检查。非零退出表示配置无效；`configuration_valid_not_delivery_verified` 仅表示配置通过静态校验。环境参数模板见 `production.env.example`，隐式TLS与STARTTLS均使用默认可信CA并验证主机名，不能通过关闭校验绕过证书错误。

邮箱域限制在发码、消费验证码和每次读取会话时共同执行。生产固定为 `mail2.sysu.edu.cn`，拒绝其他域与伪后缀；历史校外挑战不能创建账号、历史校外session也不能继续访问。大小写与首尾空白统一规范，隔离测试仍需显式 `example.test` 配置。

## 管理员分配的密码账号

正式环境暂未接入 SMTP 时可设置 `YIXUE_AUTH_MODE=password`。该模式关闭验证码与首次注册接口，继续要求站内会话和精确校内邮箱域。启用自主注册时，先配置并验证正式 SMTP，再设置 `YIXUE_AUTH_MODE=both`，同时保留原有密码登录及管理员账号。混合模式下，自助注册只创建普通用户，不使用 `YIXUE_ADMIN_EMAILS` 提权；现有角色不变。上线后检查 `GET /api/v1/auth/methods` 是否同时返回 `email: true` 和 `password: true`，再从登录页点「注册新账号」用校邮验收。默认 `email` 保持既有邮箱流程。启用密码登录时会话 Cookie 始终带 `Secure`，正式环境须配置 HTTPS 来源及附件扫描器。

旧测试密码可在切换前用新版本执行 `python -m backend.accounts migrate-test-credentials --revoke-sessions`。仅对此次迁移进程提供旧 `YIXUE_TEST_CREDENTIALS`，保留原用户 ID、角色和已设置的数据库密码。成功迁移过的旧哈希在首次密码验证后提升迭代次数。`--revoke-sessions` 会注销旧会话及临时访问凭据，以便重新签发安全 Cookie。迁移确认后从服务配置移除旧测试凭据。

管理员通过「账号管理」批量创建账号、重置密码、启停账号。生成密码仅在操作结果中显示一次。用户可在个人中心凭当前密码修改密码。重置、改密或停用会撤销目标账号的既有会话。

## 邮箱验证与首次注册

`POST /auth/verify` 现在返回带 `status` 的分支结构，不再直接返回 User；前后端需同步更新。新增 `GET /auth/registration`、`POST /auth/register`。详见 [注册交接](../docs/v1-registration-handoff.md)。启动时只增补 `users.display_name` 和 `pending_registrations`，不清空旧用户或会话；已有用户不会重新注册。服务端邮箱域校验与真实 OTP 证明邮箱控制权共同执行，不能仅凭后缀登录。

## B11 生成契约

当前前端已使用Orval生成调用与类型。更改schema后先运行 `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/freeze-openapi.py`，再在frontend运行 `npm run api:generate`。提交前运行冻结 `--check`、`npm run api:check`、`npm run test:api` 及build/lint。生成依赖要求Node>=22.18.0，详见 [B11交接](../docs/v1-b11-generated-contract.md)。旧独立frontend-v1不能直接消费当前verify分支契约。

## 100用户隔离压测

本机可重跑脚本为 `scripts/load_v1.py`，仅自行启动回环服务和临时数据库，不接受远程URL。实测错峰负载达到本地搜索目标，但100在途突发未达到P95≤300ms；候选只读事务变更因退化已撤回。命令、完整数据和边界见 [压测报告](../docs/v1-load100-report.md)。

最新性能定位与最小搜索修正见 [100会话定位报告](../docs/v1-load100-profile.md)：重复课程读取已减少，57项功能回归通过；100在途搜索P95≤300ms仍未验收通过。

有界候选查询与最新61项回归见 [候选查询增量](../docs/v1-search-candidates.md)。100突发搜索P95仍高于300ms；局部改善不是性能验收通过。

## 本地运维增量（2026-12-01）

当前全量80项通过，新增同源HTTPS、停写锁、SQLite+附件清单备份/新目录恢复、真实ClamAV包装器与App上传验收。使用命令、配置、工具来源及限制见 [ops说明](../ops/README.md) 和 [验收报告](../docs/v1-operations-acceptance.md)。运行中的App会拒绝离线备份；停掉所有写入者后还需显式 `--writes-stopped`。不要删除锁或恢复中断标记来绕过保护。

## 本人投稿与管理 UI（2026-12-01）

真实前端现已接入个人中心→我的投稿（详情/编辑/撤回）及管理员资料管理、批量操作与录入、学院/课程/类型管理、征集管理、审计。沿用生成API、真实权限和现有状态规则。验证命令、证据矩阵及本人审核原因字段等现有接口缺口见 [UI验收报告](../docs/v1-management-ui-acceptance.md)。

私有资料原契约的原因、操作许可和管理员投稿人字段已接入；公开查询不带这些字段。原因生命周期、旧数据兼容及新增验证见 [私有资料契约收尾](../docs/v1-private-resource-contract.md)。
