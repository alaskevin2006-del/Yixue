# V1 非压测运维验收（2026-12-01）

基于 `a0cef247545673fa0b778bf8a87c21b4d981ef87`，在 `fyq-后端` 同一工作区完成。当前本地全量 **80 passed in 116.83s，无 skip，exit 0**；前端生成调用的真实 HTTP 测试 **3/3，exit 0**。本轮完成同源 HTTPS、真实 App 数据的停写备份/新目录恢复、真实 ClamAV 接线及异常拒绝。所有业务数据、邮件、签名、CA 均为隔离测试材料，没有外部部署、真实邮件、真实账号、push 或借用生产凭据。

运行入口见 [ops/README](../ops/README.md)。源 App 的查询、事务策略和日志模式没有调整；100用户突发搜索 P95≤300ms 仍为 **FAIL**，历史结论见 [只读实验撤回报告](v1-resource-readonly-experiment.md)。本轮只随全量测试运行原有轻量烟测，另存结果并恢复历史 `local-load.json`，没有继续压测调优。

## B3–B11 核对

逐接口历史矩阵见 [后端验收](v1-backend-acceptance.md)，本轮以当前源码、冻结契约和80项当前回归为准，不使用历史18/42/52/61项结果替代当前证据。

| 项目 | 当前后端与证据 | 当前 UI / 外部边界 |
|---|---|---|
| B3 认证 | 独立邮箱 OTP、精确校园域、30秒重发、单次消费、尝试上限、首次昵称注册、会话/CSRF/安全回跳；HTTP/SMTP/浏览器回归通过 | 当前登录注册页已接；不共享集市登录态，不实现 UniSSO。正式 SMTP/校园投递未验 |
| B4 分类课程 | 分类目录、跨学院课程、别名、停用与历史关联；HTTP及前端筛选测试通过 | 当前查询/投稿选课已接 |
| B5 资料查询 | 搜索、多维过滤、排序分页、详情、可见性、本人资料 API；冷/热与并发写入回归仍通过 | 当前搜索/详情已接；本人资料完整管理页未接。性能目标未通过 |
| B6 文件 | 私有存储、上传状态、实际格式/字节校验、扫描、授权预览/下载、Range、过期清理；新增真实 ClamAV 与恢复后文件字节验证 | 当前上传/PDF/下载已接；复杂真实课件、云存储、正式病毒库覆盖/更新未验 |
| B7 投稿管理 | 分享确认、文件归属、安全状态、幂等、本人编辑/撤回、征集约束；真实 HTTP 与竞态回归通过 | 投稿已接；本人编辑/撤回完整 UI 未接 |
| B8 征集 | 列表/详情、状态、关联响应、投稿预填与关闭约束；HTTP/浏览器通过 | 当前征集到投稿主链已接 |
| B9 管理 | dashboard、资料导入/编辑/审核/显隐/批处理、分类课程类型与征集管理、同事务审计；HTTP通过，恢复后审计/隐藏状态保留 | 当前 UI 只有管理工作台摘要；完整后台仍需前端接入 |
| B10 错误 | 统一信封、401/403/409/422/429等真实响应及前端 transport；新增代理未知 API JSON404、断后端JSON502 | 表单展示服务端 message；不是每个 code 都有专属页面交互 |
| B11 契约 | 冻结 OpenAPI与运行时 **40 paths** 相同，Orval8.50.0可重复生成，当前22个前端调用使用生成代码；枚举/null/重复键/幂等/原始字节检查通过 | 以当前 `frontend/` 为准；旧独立 frontend-v1 不兼容新的 verify 分支契约 |

## 实跑运维链

### 同源 HTTPS

[测试](../tests/v1/test_https_operations.py) 实际启动 Caddy2.11.9、构建后的前端、FastAPI、SQLite、SMTP sink 与 ClamAV1.5.5。绑定 localhost/127.0.0.1，数据目录与 frontend/dist 分离。HTTPX 使用明确的内部 CA 验证证书链与主机名，默认未信任 CA 请求确实失败；没有安装系统信任。Chromium只固定该临时证书的 SPKI，桌面1440×1000和手机390×844均实际读取 API、刷新详情直链并渲染 PDF。

开发模式先经真实回环 SMTP 收取一次随机 OTP、获得待注册凭据；随后原隔离目录重启为 `YIXUE_ENV=production`，通过实际注册接口获得 **Secure/HttpOnly/SameSite=Lax** 会话，再执行分类创建、干净PDF上传、资料创建、标记PDF拒绝和文件授权。生产 SMTP 是语法有效但**不联系**的配置夹具，没有真实 relay 获批或投递的含义；测试期间收件箱一直只有那一封开发邮件。

验证了跨源写入403、未知API JSON404、缺失asset/私有路径/MSW worker404，重启后会话和资料保留。停止 App 后 `/healthz` 与 API 均为 JSON502/no-store，页面仍可返回静态应用。健康端点只证明 App/数据库连接，不代表其他依赖健康。结果见 [HTTPS记录](evidence/ops-https-result-20261201.json)。

### 停写与恢复

[11项测试](../tests/v1/test_operations.py) 使用 App 经真实 HTTP 创建的合成 PDF、公开/隐藏资料和审计记录：

- App/维护进程导入数据库前持有共享生命周期锁；备份排他锁拒绝运行中的写入者。离线锁存在时 App 启动被拒绝，数据库字节不变。显式 `--writes-stopped` 不能绕过锁。
- 停 App 后，SQLite backup API 与私有文件清单共同生成快照；SHA-256、字节数、引用、完整性及外键校验通过。
- 重启源 App，新增资料并修改原标题；再次停止后恢复到新目录，重启实际 App，以原持久会话通过 HTTP 验证旧标题、原 PDF 精确字节/哈希、隐藏资料对普通用户404、管理员所见hidden、审计计数等于备份时、备份后新增资料不存在。
- 拒绝已有目标、附件篡改、数据库篡改、缺失文件、额外文件、清单路径逃逸和 symlink。恢复中断标记阻止启动/备份。
- 补充离线 WAL 夹具验证已提交但未 checkpoint 的内容被带入独立副本，源 journal_mode 保持 WAL。这不是产品启用 WAL。初次实现暴露副本无法独立读取，随后转换**副本**为DELETE并清理其已关闭连接遗留的SHM，最终10项通过。

锁属于 POSIX advisory 协议；不遵守锁的外部 SQLite/文件写入者必须由操作员停掉。清单提供完整性校验，不提供备份加密/签名认证。未做真实生产数据恢复、跨机器灾备、掉电耐久或容量验收。

### 扫描器

[包装器与 App 测试](../tests/v1/test_scanner_operations.py) 分开记录，不能把包装器结果冒充 App 验收。实际引擎使用仅含一个无害 ASCII 标记的自定义 NDB：干净PDF退出0；带标记PDF退出1；无/空/损坏库、缺引擎退出2。App 实际上传完成后干净文件ready，标记文件failed且不能绑定资料；缺库/引擎/包装器均failed。HTTPS用例还验证了生产模式的真实上传链。

另外3个**进程故障注入**用例验证未知退出码、零扫描和25秒超时均拒绝；这些不是 ClamAV 恶意样本测试。没有获取、生成或运行真实恶意文件。正式官方病毒库新鲜度、覆盖面及目标主机资源/时限适配仍需部署验收，不能把此次自定义签名通过称为生产杀毒验收。

## 验证与可审计文件

运行环境：macOS26.6.2 arm64，Python3.9.6，SQLite3.51.0，Codex bundled Node24.22.3；Caddy2.11.9与ClamAV1.5.5。二进制、数据库、邮箱、CA、上传、浏览器状态均在忽略/临时目录，不提交。

| 检查 | 命令 / 结果 |
|---|---|
| 全仓 Python 回归 | `PYTHONDONTWRITEBYTECODE=1 YIXUE_NODE=/Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node .venv/bin/python -m pytest -q`：80 passed，116.83s，exit0，无skip |
| 当前前端构建 | frontend cwd，bundled Node分别执行 `node_modules/typescript/bin/tsc --noEmit` 与 `node_modules/vite/bin/vite.js build`：exit0；Vite7.3.8，PDF相关chunk超过500kB提示仍存在 |
| ESLint | frontend cwd，bundled Node `node_modules/eslint/bin/eslint.js .`：exit0 |
| 冻结与生成 | `.venv/bin/python scripts/freeze-openapi.py --check`：40 paths相同；frontend `node scripts/generate-api.mjs --check`：字节可重复，均exit0 |
| 客户端真实HTTP | frontend `node scripts/test-api.mjs`：3 passed，exit0。首次受沙箱回环监听限制报EPERM，获授权执行环境下重跑通过，保留两次结果 |
| Python依赖 | `.venv/bin/python -m pip check`：exit0，无依赖冲突 |

[最终全量日志](evidence/ops-boundary-followup-full-20261201.txt)、[最终专项/全量命令与退出码](evidence/ops-boundary-followup-checks-20261201.json)、[ab9dd2d的78项日志](evidence/ops-final-full-tests-20261201.txt)、[审查前77项日志](evidence/ops-full-tests-20261201.txt)、[客户端命令与退出码](evidence/ops-final-checks-20261201.json)、[静态检查](evidence/ops-static-checks-20261201.txt)、[客户端通过日志](evidence/ops-api-tests-20261201.txt)、[本轮最终旧烟测另存](evidence/ops-boundary-followup-legacy-smoke-20261201.json)。

提交的TXT证据只规范化行尾空白与多余末尾空行，保留错误、断言、结果和退出码。

新增测试先失败后实现：备份/锁 [RED](evidence/ops-red-20261201.txt) → [初始GREEN](evidence/ops-green-20261201.txt)，WAL边界 [失败](evidence/ops-boundaries-20261201.txt) → [10项GREEN](evidence/ops-boundaries-green-20261201.txt)；扫描 [RED](evidence/scanner-red-20261201.txt) → [真实引擎/App GREEN](evidence/scanner-green-20261201.txt) → [含故障注入GREEN](evidence/scanner-boundaries-20261201.txt)；HTTPS [RED](evidence/https-red-20261201.txt) → [GREEN](evidence/https-green-20261201.txt)。RED初次分别因缺少离线工具/锁、扫描包装器、HTTPS配置而失败。早期专项命令用输出文件再cat展示，外层shell状态不代表内层pytest状态；最终命令JSON明确捕获了子进程退出码。

工具下载与校验见 [来源/哈希](evidence/ops-tool-provenance-20261201.json)、[ClamAV包签名/公证](evidence/ops-clamav-package-signature-20261201.txt)。Caddy压缩包SHA-512与官方发布清单一致。ClamAV原始安装包通过Cisco Developer ID Installer及Apple公证验证；隔离运行副本修改了rpath并ad-hoc重签，原包保留且没有系统安装。

父方 Library 包 `yixue-ops-preflight.tar.gz` 未取得：当前没有二进制下载入口，本地也未发现该文件。本轮按授权独立实现同等最小功能；未核验其给定SHA-256，也未将父方“独立预检通过”当作当前App证据。

官方依据：[Caddy内部CA与skip_install_trust](https://caddyserver.com/docs/caddyfile/options)、[Caddy路由模式](https://caddyserver.com/docs/caddyfile/patterns)、[ClamAV扫描说明](https://docs.clamav.net/manual/Usage/Scanning.html)、[内容签名格式](https://docs.clamav.net/manual/Signatures/BodySignatureFormat.html)。

## 提交前审查

独立只读审查发现1个P2：进程强停后合法的 `inspect_*.tmp` 残留被文件名规则拒绝，导致无法备份。已先复现RED，再最小放行`.tmp`并验证清单哈希与恢复字节；该轮专项11项、全量78项通过。复审无其他可执行发现。详见 [审查记录](evidence/ops-code-review-20261201.md)。原77项回归和失败证据均保留。

## ab9dd2d 后的两个边界补验

仅增强既有测试与运行证据，没有修改生产后端、扫描参数接口或开始新一轮压测。最终专项 **3 passed in 7.09s**，全量 **80 passed in 116.83s**，均exit0、无skip。

恢复测试在恢复到新目录之后、App启动之前，将原源数据目录和备份目录分别移至其他临时名称，断言两个旧路径均不存在。恢复 App 仍经原会话完成资料查询、隐藏资料普通用户404/管理员hidden、审计计数与备份点相同、备份后资料404及旧标题检查；保留preview完整GET，并新增 `POST /files/:id/download` 授权与不带Range的完整GET。验证200、attachment响应、精确字节及SHA-256与备份清单一致，最后再次确认两个旧路径没有被重建。此证据排除了恢复应用继续依赖原路径读取附件的情况。

限额测试使用运行时生成的无害ZIP，外层4952字节，唯一成员 `benign.txt` 为8319字节普通UTF-8文本，远低于App文件/展开规模限制且压缩比小于100。每个场景先用相同字节和正常真实扫描器获得ready并发布201，证明格式、结构、权限及正常扫描均可通过。随后只把测试环境的engine路径指向临时launcher，由它给**同一个真实ClamAV1.5.5**加低限额，转发包装器原参数、真实stdout/stderr和退出码：

| 分支 | 仅测试限额 | 实际引擎证据 | App结果 |
|---|---|---|---|
| 外层文件大小 | max-filesize=1024字节 | ZIP本体4952>1024；`Heuristics.Limits.Exceeded.MaxFileSize FOUND`，实际exit2，扫描文件数0 | failed、file_id=null；发布409/UPLOAD_NOT_READY |
| 内层展开累计扫描 | max-filesize=1048576、max-scansize=6000字节 | ZIP本体4952<6000，成员8319>6000；`ZIP:benign.txt: Heuristics.Limits.Exceeded.MaxScanSize FOUND`，没有MaxFileSize诊断，实际exit1 | failed、file_id=null；发布409/UPLOAD_NOT_READY |

测试断言App确实调用一次真实引擎，输入字节数/SHA与上传ZIP一致，且 `--alert-exceeds-max=yes` 存在；同时检查两种诊断互不混淆。没有把其他结构校验拒绝或伪造退出码计为限额证据。这里的FOUND/感染计数来自限额启发式标记，不代表样本含恶意代码。没有提交ZIP附件或开放生产任意参数接口。

运行证据：[恢复目录隔离及下载哈希](evidence/ops-restore-isolation-final-20261201.json)、[外层限额真实输出](evidence/ops-scanner-limit-outer_file_size-final-20261201.json)、[内层限额真实输出](evidence/ops-scanner-limit-inner_expansion-final-20261201.json)、[专项日志](evidence/ops-boundary-followup-targeted-final-20261201.txt)。引擎输出仅把临时输入路径替换为`<input>`，保留诊断、退出码、字节数、哈希与扫描统计。

独立只读复审未发现可执行问题，确认目录隔离、完整下载、正常限额对照与真实引擎输出能够支撑这两项边界；完整生产病毒库覆盖、目标主机限额适配仍在原未验边界内。

## 剩余边界

本轮授权的本地非压测运维工作已完成。正式上线仍需批准的域名/主机/SMTP及校园投递、受控官方病毒库与更新监控、真实生产持久存储/灾备、复杂真实课件和真机验证；完整本人管理/后台 UI 尚未接入；100用户突发搜索性能目标继续失败。没有将这些项目重新标为通过。

## 后续 UI 增量说明

上述“本人管理/后台 UI 尚未接入”记录的是本运维轮结束时的状态。之后的独立UI集成轮已接入本人投稿与V1管理入口，详见 [我的投稿与管理UI验收](v1-management-ui-acceptance.md)。本人原因字段等当前API缺口在那里明确列出；本文的原80项运维证据、生产未验与性能失败结论保持原意。
