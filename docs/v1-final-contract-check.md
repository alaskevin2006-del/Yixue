# 当前前端 / 后端 B3–B11 最后核对

日期：2026-11-28（Asia/Shanghai）。核对代码为 `dd6f0ddb65df9688fed4dd48d6232d5ebbeb9697`，本轮仅补充验收文档/脱敏收据及本地改名，不改产品代码。当前分支 `fyq-后端`；没有 push、merge 或 deploy。

**结论：当前已同步前端的22个 API client 方法及2条文件传输链，在路径、HTTP方法、实际输入字段、运行时输出字段/枚举和成功/错误信封方面兼容，未发现阻断当前实际调用的差异。但不能称为所有静态契约完全等价：OpenAPI 有若干更宽的枚举/类型声明，B11 的 Orval 生成客户端未完成；原独立 `frontend-v1` 的认证响应消费方式与当前后端不兼容。**

输入：[client.ts](../frontend/src/api/client.ts)、[types.ts](../frontend/src/api/types.ts)、[upload.ts](../frontend/src/api/upload.ts)、各页面/queries 的实际调用、[后端入口](../backend/app.py)、[业务字段与筛选](../backend/domain.py)、[schema](../backend/schema.py)、[冻结 OpenAPI](../openapi.json)、[原方案 B3–B11](yixue_v1_development_plan_updated.md)、[当前交接](yixue_v1_backend_handoff.md)。

## 指定学生邮箱实测收据

[脱敏收据](evidence/student-local-acceptance.json)：默认 `mail2.sysu.edu.cn`，未设置域覆盖；全新临时SQLite/文件目录、仅回环SMTP接收器、Chromium新上下文、Vite同源代理，MSW关闭且service worker禁用。用户提供的邮箱只在临时测试状态中使用，文档不记录它。没有正式SMTP配置用于本轮，没有任何校园外发。

- 从合成开放征集 `/upload?request_id=<id>` 进入；一次随机本地收件OTP→待注册期间catalog401→注册页刷新→修改预填昵称→确认后原query URL和征集横幅均保留。
- 有效会话访问带原query的登录页，直接返回，发码次数不增加。
- 退出后会话401；实际等待30秒重发限制后重新收一次随机OTP→直接返回原query页，不再注册；ID/昵称保留、role=user、数据库只有一个该邮箱账号。
- 此用户浏览器请求成功计数：start **2**、verify **2**、register **1**。无截图、HAR、Cookie导出。临时DB、文件、SMTP原件和进程日志已删除，临时测试脚本也已删除。
- 此次真实HTTP读取的运行时OpenAPI与冻结JSON逐对象相等，**40路径**。这证明当前副本一致，不代表schema穷尽所有业务约束。

## 当前全部前端调用对照

以下省略 `/api/v1`。JSON返回统一为 `{code:"OK",message,data}`，表中为data；分页统一 `{items,total,page,page_size}`。错误为HTTP状态+`{code,message,data:null}`；前端显示message，非auth 401清会话，auth 401用于未登录/待注册错误。二进制链不按JSON解析。

| client 方法 / 文件入口 | 实际调用与字段 | 后端/契约结果 |
|---|---|---|
| session / logout | GET auth/me；POST auth/logout（无body） | User含id/display_name/email/role；退出null。匹配 |
| startEmailLogin | POST auth/start `{email,return_to}` | code/challenge_id/expires_in/resend_after=30。匹配 |
| verifyEmail | POST auth/verify `{challenge_id,code}` | status分支：authenticated+user+return_to，或registration_required+return_to。匹配 |
| registration / register | GET auth/registration；POST auth/register `{display_name}` | email/suggested_display_name/return_to/expires_in；注册返回authenticated。匹配，邮箱和role不能由客户端提交 |
| catalog | GET catalog | colleges/resource_types类别、grades=1–4、semesters=first/second、years。匹配 |
| courses / course | GET courses（keyword、重复college_ids、page/page_size）；GET courses/:id | Page<Course>/Course，id/name/active/college_ids/aliases均有。匹配 |
| resources / resource | GET resources（keyword、sort、重复college_ids/course_ids/type_ids/grades/semesters/years、page/page_size）；GET resources/:id | Page<ResourceSummary>/ResourceDetail，分类、附件、状态、计数、时间、可null描述/request_id齐全。详情额外字段在列表存在也兼容 |
| requests / requestDetails | GET requests（status及分页/筛选）；GET requests/:id | Page<RequestItem>/RequestItem，open/completed/closed、nullable课程/类型、submission_count。匹配 |
| uploadConfig / planUpload | GET uploads/config；POST uploads/presign `{filename,size_bytes,content_type}` | 大小/扩展名/数量；upload_id/method/url/headers/expires_at。后端只返回PUT，是前端PUT或POST分支的合法子集 |
| upload.ts transfer | PUT计划URL、原始文件字节、X-Upload-Token | 同源能力token接收，2xx即传输成功。匹配；未实现外部对象存储POST并不阻断当前计划 |
| finishUpload / uploadState / cancelUpload | POST uploads/:id/complete `{}`；GET uploads/:id；DELETE uploads/:id | uploading/checking/ready/failed、nullable file_id/reason；删除null。匹配 |
| createResource | POST resources + Idempotency-Key；title/college_ids/course_id/type_id/grades/semester/year/source/version/description/file_ids/request_id/share_confirmed | 全部提交字段被接收，share_confirmed=true，201 ResourceDetail；服务端再次检查权属、ready、征集开放。匹配 |
| previewFile / downloadFile | GET files/:id/preview?resource_id；POST files/:id/download `{resource_id}` | url/expires_at/filename/content_type/size_bytes。匹配 |
| PDF/image/下载URL | GET file-content/:token，同源session，可Range | 200/206二进制、416越界、原名下载。匹配 |
| dashboard | GET admin/dashboard | resource_count/pending_count/open_request_count；非管理员403。匹配 |

枚举逐项：role=user/admin；grade=1/2/3/4；semester=first/second/null；sort=latest/year_desc/popular；review=pending/approved/rejected；safety=checking/passed/failed；visibility=published/hidden/withdrawn；request=open/completed/closed；upload=uploading/checking/ready/failed。运行时生成/写入校验与当前前端取值一致。`archive_code`、`download_supported` 是前端可选字段，后端省略合法；course返回额外college_ids/aliases兼容前端Category视图；years总是返回满足前端可选声明。

## B3–B11 边界

| 项 | 当前状态及未完成项 |
|---|---|
| B3 认证 | 已实现默认学生域+OTP+首次昵称注册+会话/CSRF/安全回跳。原方案“认证协议待定/参考集市”、60秒示例由已授权的独立OTP和30秒间隔取代；没有接入UniSSO或集市共享会话 |
| B4 分类课程 | 查询、启用过滤、跨学院、别名、稳定ID已实现并被前端调用 |
| B5 检索详情 | 当前前端索引/详情/分页/筛选可用；本人资料查询API已实现，当前前端未接完整本人管理页 |
| B6 文件 | 私有本地文件、计划/传输/检查/预览/下载/Range、清理已实现。20MiB/10附件；Office/ZIP仅下载。生产扫描器、对象存储及复杂真实课件未验 |
| B7 投稿管理 | 投稿、幂等、本人编辑/撤回API已实现；前端只接投稿主链，编辑/撤回UI未完成 |
| B8 征集 | 查询、关联投稿、预填、关闭约束已实现并被调用 |
| B9 后台 | 资料/分类/征集管理、批量部分失败、审计API已实现并有HTTP回归；当前前端只接dashboard，不是完整管理后台 |
| B10 错误 | 信封/HTTP状态/可展示message与前端兼容；新增INVALID_CODE/REGISTRATION_REQUIRED等由通用错误逻辑处理。上传传输错误独立处理。非每个错误码都有专门UI |
| B11 契约/验收 | 运行时与冻结40路径一致；手写API client/types和MSW已同步注册变更。**尚无Orval生成链**；静态schema更宽问题见下节。50项合成全量、桌面/手机主链通过；不能替代生产容量或校园实投 |

## 必须保留的差异

1. **版本不兼容**：原 `frontend-v1` commit `d9282d95f17f84716b758bd73775d39da69ae018` 的 `verifyEmail` 使用 `post<User>`，旧Login直接缓存响应为User。当前后端返回status分支；只换后端会让旧前端错误消费身份且缺少注册页面。必须使用本分支同步后的client/types/Login/Register/routes/Mock，或另行同步这些变更；本轮未改远程原分支。
2. **schema不是严格等价类型**：Catalog Choice.value未限制取值类型；Resource/RequestItem.grades为integer数组、semester为string|null，列表查询sort/status等为string；实际运行时/前端使用更窄枚举。已保留[静态声明证据](evidence/frontend-contract-schema-observations.json)。另有业务条件（trim、合法站内return_to、关联权属等）只能靠业务校验，不由OpenAPI完整表达。此处没有观察到当前UI调用失败，因此未为追求静态一致擅自调整产品输入范围。后续启用Orval前应收紧schema并验证生成结果。
3. **验证层次**：原[50项全量收据](evidence/registration-full-tests.log)、[构建记录](evidence/registration-frontend.log)属于相同代码commit；本轮未改代码，追加了默认学生域指定邮箱的真实UI测试，而非宣称重新全量运行。Mock烟测不计入真实后端验收。原Library附件仍不可读，不能声称与仓库方案逐字一致。
4. **生产未验**：正式发信/校园收件、HTTPS代理、生产扫描器/备份恢复、真实主机100人混合负载、真机移动端、复杂课件兼容性。没有从其他项目寻找凭证；本轮不具备校园实投结果。

本地改名时实际命令为 `git branch -m fyq-后端`（未用-M），随后 `git branch --show-current` 输出 `fyq-后端`，`git show-ref --verify refs/heads/fyq-后端` 输出测试代码commit `dd6f0ddb65df9688fed4dd48d6232d5ebbeb9697`。本文件及收据的后续文档提交会推进该本地ref；最终SHA以交付回复为准。

## 2026-11-29 B11增量

此前“OpenAPI部分类型过宽、未接Orval”的记录已由本地B11增量推进：生成调用进入现有页面，冻结/生成检查、重复键筛选、null与文件链均有新增回归。当前实现和证据以 [B11生成契约交接](v1-b11-generated-contract.md) 为准；原独立frontend-v1版本及生产未验边界不变。
