# V1 后端验收矩阵

最新非压测运维验收：**2026-12-01 全量78项通过**；同源HTTPS、真实App数据停写备份/新目录恢复、ClamAV接线与失败关闭见 [运维报告](v1-operations-acceptance.md)。下文保留各历史轮次，不将本地结果等同正式上线；性能300ms目标仍失败。

输入冻结、差异与范围见 [进度](v1-backend-progress.md)。实现基于真实前端 `d9282d95f17f84716b758bd73775d39da69ae018`；完整接口描述见 [OpenAPI](../openapi.json)。所有数据由测试运行时生成，数据库、邮箱原件、文件与浏览器图片位于忽略目录/临时目录，不提交。

测试入口：[HTTP 集成测试](../tests/v1/test_http.py)、[真实浏览器测试](../tests/v1/test_browser.py)、[独立进程/SMTP harness](../tests/v1/conftest.py)。每个测试使用独立 SQLite/文件/邮箱目录、真实回环 HTTP 与 SMTP、随机端口；没有 TestClient、mock 业务 API、万能验证码或直接伪造登录 cookie。当前补充注册测试包含专门标记的旧库/会话迁移与Cookie属性夹具；一般业务流程仍经真实SMTP和HTTP。过期测试将测试数据库的 expires 调至过去；30 秒重发是实际等待，竞态通过并发 HTTP 发起。

最终结果：**18 passed in 53.38s**。前端 TypeScript、Vite build、ESLint 通过；兼容 PDF bundle 触发体积提示，非构建失败。冻结 OpenAPI 38 路径与运行时完全相同，`pip check` 无依赖冲突。

## 逐契约映射

以下路径省略 `/api/v1`。证据列为测试函数后缀，对应完整 `test_...`；状态以 [最终全量日志](evidence/all-tests.log) 为准。

| 契约 | 实现 | 已跑证据 |
|---|---|---|
| B3 POST auth/start；邮箱域、回跳、30 秒、SMTP | [auth.start/send_code](../backend/auth.py) / [配置](../backend/core.py) | auth_delivery_cooldown_one_time_and_restart；actual_thirty_second_resend_and_old_code_invalidation；smtp_failure_is_not_success；default_student_domain_and_production_configuration |
| B3 POST auth/verify；短期、尝试上限、单次消费、区分登录/待注册 | [auth.verify](../backend/auth.py) | auth_attempt_expiry_and_concurrent_consumption：8 并发仅 1 成功；过期拒绝；五次错误后拒绝 |
| B3 GET auth/me；POST auth/logout；会话/CSRF | [auth.principal](../backend/auth.py) / [protect](../backend/app.py) | auth_delivery_cooldown_one_time_and_restart：重启仍登录、退出失效、外站 Origin 403 |
| B4 GET catalog | [dispatch](../backend/app.py) | contract_shapes_unknown_route_and_input_errors；inactive 分类被剔除且历史资料名称仍显示 |
| B4 GET courses、courses/:id | [filtered](../backend/domain.py) / [dispatch](../backend/app.py) | real_files_idempotency_filters_moderation_and_restart；remaining_management_queries_and_validation；跨学院/别名 |
| B5 GET resources、resources/:id | [filtered/page/view](../backend/domain.py) | real_files_idempotency_filters_moderation_and_restart：多维 AND/同维 OR、空结果、分页、下架404；local_hundred_concurrent_reads |
| B5 GET users/me/resources、users/me/resources/:id | [dispatch](../backend/app.py) | remaining_management_queries_and_validation；real_files_idempotency_filters_moderation_and_restart：他人403 |
| B5 详情分享直链、刷新与登录回跳 | 原 [Login](../frontend/src/pages/Login.tsx) + 后端会话 | frontend_real_email_return_request_upload_preview_download：桌面1440×1000、手机390×844，详情刷新、服务重启 |
| B6 GET uploads/config | [files.TYPES](../backend/files.py) / [dispatch](../backend/app.py) | 真实浏览器读取；超大小413、不支持415、非法文件名422 |
| B6 POST uploads/presign；PUT uploads/:id/content | [plan](../backend/files.py) / [upload_content](../backend/app.py) | incomplete_forged_uploads_closed_requests_and_batch_partial；upload_race_cancel_and_concurrent_completion：五次并发仅一次写成功 |
| B6 POST uploads/:id/complete；GET uploads/:id | [complete/inspect_file/inspect_archive](../backend/files.py) | 不完整409、伪造PDF failed、五并发complete单一file_id；安全ZIP/现代Office；宏、外部关系、路径穿越拒绝 |
| B6 DELETE uploads/:id；过期清理 | [dispatch](../backend/app.py) / [maintenance](../backend/maintenance.py) | upload_race_cancel_and_concurrent_completion；已关联对象删除409。documented_seed_and_safe_cleanup 验证清理孤立过期文件、保留已引用文件；未在生产运行 |
| B6 GET files/:id/preview；POST files/:id/download | [authorize/access](../backend/files.py) | 归属不符404；ZIP预览415；多附件分别下载；下载计数为授权次数 |
| B6 GET file-content/:token；Range | [stream](../backend/files.py) | 206 首段与suffix字节一致、越界416、跨用户token404、下架旧grant404；原名Content-Disposition与实际下载字节一致 |
| B7 POST resources；幂等/征集约束 | [create_resource/attach_check](../backend/domain.py) | 六并发同键仅一个id，同键不同内容409、他人文件403、未ready409、关闭征集409；关闭/投稿并发结果符合提交先后；前端真实POST201 |
| B7 PATCH users/me/resources/:id | [edit_resource](../backend/domain.py) | 文件替换必须本次分享确认；资料ID稳定；本人编辑回pending、hidden保留；他人403 |
| B7 POST users/me/resources/:id/withdraw | [dispatch](../backend/app.py) / [moderate](../backend/domain.py) | 撤回后普通404，管理员上架409；拒绝不覆盖withdrawn，hide409 |
| B8 GET requests、requests/:id | [filtered/view](../backend/domain.py) / [dispatch](../backend/app.py) | 默认open、completed显式查询、响应计数；真实征集→投稿预填 |
| B9 GET admin/dashboard | [dispatch](../backend/app.py) | remaining_management_queries_and_validation：真实计数、普通用户403 |
| B9 GET admin/resources、admin/resources/:id | [dispatch](../backend/app.py) | 过滤、隐藏/撤回的管理查询、附录状态 |
| B9 POST admin/resources | [create_resource](../backend/domain.py) | admin_import_edit_categories_request_lifecycle_and_file_binding：实际多附件、approved+published |
| B9 PATCH admin/resources/:id | [edit_resource](../backend/domain.py) | 管理员修改保留审核状态 |
| B9 POST admin/resources/:id/review | [moderate](../backend/domain.py) | 拒绝必须原因、拒绝下架、批准不自动恢复hidden |
| B9 PATCH admin/resources/:id/visibility | [moderate](../backend/domain.py) | 隐藏需原因、显式上架、禁止撤回后恢复 |
| B9 POST admin/resources/batch | [dispatch SAVEPOINT](../backend/app.py) | approve/reject/hide/publish/update_categories 共用单条规则；已跑approve、reject、hide、publish、update_categories与部分失败，不把失败记success |
| B9 GET/POST/PATCH admin/colleges | [dispatch](../backend/app.py) | taxonomy创建；列表；停用；重名409；历史关联保留 |
| B9 GET/POST/PATCH admin/courses | [dispatch](../backend/app.py) | 跨学院创建；列表；别名编辑；普通用户403 |
| B9 GET/POST/PATCH admin/resource-types | [dispatch](../backend/app.py) | 创建；列表；名称编辑 |
| B9 GET/POST/PATCH admin/requests | [validate_fields](../backend/domain.py) / [dispatch](../backend/app.py) | 创建默认open；管理列表/详情；完成、关闭、重开；关闭不删除关联 |
| B9 审计（扩展 GET admin/audit） | [audit](../backend/core.py) | 业务修改与记录同事务；有actor/action/target/reason/time；真实操作后读出记录 |
| B10 错误信封；B11 OpenAPI | [异常处理](../backend/app.py) / [schema](../backend/schema.py) | contract_shapes_unknown_route_and_input_errors：真实响应通过Pydantic契约校验；404信封；请求字段和路径schema |

## 验收边界

- HTTP/SMTP、持久化和浏览器链路是本地实跑。SMTP 接收器不转发任何邮件；校园实投 **未验**。
- 现代 Office 测试使用运行时生成的最小结构包；真实复杂课件兼容性 **未验**。旧 DOC/PPT/XLS 未开放。
- 结构检查拒绝危险已知形态，不能等价于完整病毒检测。生产启动要求独立扫描器；真实扫描器/生产感染样本 **未验**。
- [100 并发结果](evidence/local-load.json) 仅为本机合成单资料元数据读取，不代表100名真实用户混合上传下载、1000份资料、生产磁盘与网络容量。
- 手机视口是 Chromium 模拟，不是真机 Android/iOS。
- 本人编辑/撤回及完整后台由 HTTP 验证；原前端尚无对应完整页面，本轮不扩建新UI。
- 原 Library 附件不可读，不能声称与仓库方案相同；见 [输入差异](v1-backend-progress.md)。

## 学生域 / SMTP 增量

上述18项为初次交付基线。后续学生域与SMTP修正的最新全量、专项TLS和真实浏览器错误展示证据见 [增量验收](v1-auth-mail-hardening.md)，保留早期日志以区分验证轮次。

## 首次注册增量

当前认证契约、最新全量结果、旧库迁移、注册安全与桌面/手机带 query 回跳证据见 [注册交接](v1-registration-handoff.md)。早期18/42项结果为历史轮次；本次新增真实注册接口，旧 `/auth/verify → User` 契约由分支响应替代。Mock烟测单独记录，不计入真实后端验收。

## 2026-11-29 B11增量

此前“OpenAPI部分类型过宽、未接Orval”的记录已由本地B11增量推进：生成调用进入现有页面，冻结/生成检查、重复键筛选、null与文件链均有新增回归。当前实现和证据以 [B11生成契约交接](v1-b11-generated-contract.md) 为准；原独立frontend-v1版本及生产未验边界不变。

## 2026-11-30 本机100用户压测

已实跑独立100会话的对照/混合搜索详情和完整下载，并追加真实100在途突发轮。错峰达到本地目标；同步突发搜索P95未达到300ms。只读事务候选因压测退化已撤回，未改变后端实现；最终功能回归55项通过。详见 [压测报告](v1-load100-report.md)，不可把旧单账号100请求记录或本机结果当线上容量验收。

## 2026-11-30 性能定位与最小搜索修正

在不改变原100会话突发负载及300ms阈值的前提下，分层HTTP、完整负载计时和独立CPU剖析确认了重复课程读取成本。现仅在单次搜索内复用课程数据，每次搜索SQL由1009降为10；两次未插桩复测均改善，但搜索P95仍为混合约1.47秒、对照1.37～1.47秒，性能验收继续失败。完整功能回归57项通过，详见 [定位与复测报告](v1-load100-profile.md)。上一轮55项及只读候选失败证据保留为历史轮次。

## 2026-11-30 有界搜索候选增量

从65d46a3追加同事务内的有界候选读取，保留原筛选、权限和分页。NUL漏搜候选已修正并保留失败证据，423组查询等价、进程冷/热、并发写入及全61项回归通过。两次原100突发复测均改善，但搜索P95仍为混合1060～1153ms、对照848～1158ms，300ms目标继续失败；授权尾延迟和宽查询有小幅代价。详见 [候选查询报告](v1-search-candidates.md)。

## 2026-11-30 17:00前只读实验结论

只资源列表走只读快照、以及进一步限额1，各完成两遍原100突发负载。限额1仅对照阶段约297～298ms过线，混合阶段仍825～843ms且中位延迟明显上升；两个产品候选均撤回，未启用WAL。运行源码恢复为d82c6c1，重新61项回归通过，恢复后混合/对照搜索P95为1149.805/862.896ms，目标仍失败。详见 [撤回实验报告](v1-resource-readonly-experiment.md)。
