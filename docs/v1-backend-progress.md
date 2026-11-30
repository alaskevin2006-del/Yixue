# V1 后端进度与证据边界

日期：2026-11-28（Asia/Shanghai）。工作目录为本独立克隆，分支 `codex/v1-backend`；不改旧外壳、`Yixue-s1-work` 或远程分支。无推送、合并、部署、真实邮件、真实课件、生产凭证读取。

## 已冻结的输入

- `origin/frontend-v1`: `d9282d95f17f84716b758bd73775d39da69ae018`。
- `origin/docs-v1-development`: `d7426db671c509f8296ab843d4261e3f9eb4a77c`。
- 实际契约：[client.ts](../frontend/src/api/client.ts)、[types.ts](../frontend/src/api/types.ts)、[upload.ts](../frontend/src/api/upload.ts)。
- 同名方案及原交接初次由上述 docs commit 原样取入本分支；当前交接已按后续注册契约授权更新，方案原文未改。
- 交付前再次执行远程 `ls-remote`，上述 SHA 未变化。
- 原 Library 附件 `libfile_be7e3588697c8191bf7265d03f463e99` 未由当前连接暴露可读取内容；按文件名搜索 Pages 无结果。因此尚不能声明原附件与仓库方案逐字一致。仓库方案与实际前端的差异已核对，见下文。

## 契约差异及处理

1. 方案 B3 尚提议 code/redirect，示例重发 60 秒；实际前端和交接已冻结 code + 30 秒。本轮按用户确认实现中大学生邮箱收验证码。
2. 旧 `资料库 Model` 分离投稿与公共资料，V1 方案明确安全检查后公开、审核不阻塞。本次 V1 使用后者；旧 Model 原文未改。
3. 当前前端只实现用户主链和管理员汇总，未调用 B7 本人管理、B9 完整管理接口；后端补齐并以真实 HTTP 验证，不声称已有完整管理 UI。
4. 前端 PDF.js 常规构建依赖 `Map.getOrInsertComputed`，Chromium 141 的真实渲染失败；本分支仅把 PDF 阅读器改为同版本官方 legacy 主线程与 worker 构建，以完成真实预览。
5. 当前实现允许 PDF/PNG/JPEG/DOCX/PPTX/XLSX/ZIP；Office/ZIP 仅下载。旧二进制 DOC/PPT/XLS 未开放；非支持类型显式 415。无 Office 在线预览。

## 进度

- 已实现 B3–B9 服务端路径、SQLite 事务持久化和私有本地文件。
- 最终全量：18 个场景组通过（含桌面/手机两个真实浏览器参数场景），53.38 秒；前端 TypeScript/build/ESLint 通过。冻结 OpenAPI 与运行时一致，38 个路径。证据见 [验收矩阵](v1-backend-acceptance.md) 与 [all-tests.log](evidence/all-tests.log)。
- 真实校园邮箱实投、正式反向代理/HTTPS、生产扫描器、云对象存储、真机 Android/iOS、目标主机 100 人容量均未验。
- UniSSO/共享集市登录态不在本轮范围；不收集邮箱密码，不建立账号绑定。

## 实现中的修正

- 隔离 HTTP 测试关闭系统代理，避免复用连接被写成 absolute-form 路径。
- 附件替换必须本次显式分享确认，不能继承旧字段。
- 用户撤回为不可被管理员隐藏/拒绝动作覆盖的状态；撤回后不可上架。
- 普通用户旧文件授权在下架或附件移除后重新检查并拒绝；安全附件本人/管理员查看仍按权限允许。

- Office 根 `.rels` 文件没有普通 suffix，首轮回归发现漏检外部关系；已改为按文件名后缀识别并经专项回归验证。

## 同日增量：学生域与SMTP

统一邮箱规则覆盖start、verify与每次session读取；遗留校外身份拒绝。隐式TLS与STARTTLS均验证证书和主机名；生产校验SMTP配置，支持显式批准的无认证relay；提供不联网不发信的脱敏配置诊断。具体回归和剩余项见 [增量验收](v1-auth-mail-hardening.md)，最新结果以该文档的增量全量日志为准。

## 同日增量：首次注册与原页回跳

新邮箱 OTP 成功后只颁发10分钟待注册 Cookie，刷新注册页可继续；确认预填昵称后原子建号、消费凭据、建立会话。旧用户验证后直接登录，旧数据库与会话增量迁移。前端、Mock、seed、测试 helper 和40路径 OpenAPI 已同步。最新完整结果和带 query 回跳证据见 [注册交接](v1-registration-handoff.md)。

## 2026-11-29 B11增量

此前“OpenAPI部分类型过宽、未接Orval”的记录已由本地B11增量推进：生成调用进入现有页面，冻结/生成检查、重复键筛选、null与文件链均有新增回归。当前实现和证据以 [B11生成契约交接](v1-b11-generated-contract.md) 为准；原独立frontend-v1版本及生产未验边界不变。

## 2026-11-30 本机100用户压测

已实跑独立100会话的对照/混合搜索详情和完整下载，并追加真实100在途突发轮。错峰达到本地目标；同步突发搜索P95未达到300ms。只读事务候选因压测退化已撤回，未改变后端实现；最终功能回归55项通过。详见 [压测报告](v1-load100-report.md)，不可把旧单账号100请求记录或本机结果当线上容量验收。
