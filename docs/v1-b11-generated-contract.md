# B11 生成契约与真实前端接入

2026-11-29，基于 `d5ee2f657e71d11adeb7725466f23615380d9f7a`，同一 `fyq-后端` 工作区。此增量完成此前核对表中“类型过宽、未接Orval”的两项；没有增加管理页面、改变后端授权/业务写入、迁移旧数据或接触真实邮箱。

## 实际改动

- [backend/schema.py](../backend/schema.py)：Catalog拆分GradeChoice/SemesterChoice；资料、征集和分类修改的grade/semester声明收紧到现有业务枚举，保留既有null/可选字段语义；分页筛选的sort/状态/数组元素声明补全，数组保留`style=form, explode=true`。成功/错误信封改为共享schema引用，实际HTTP信封不变；新增稳定operation ID和v1标签。
- [Orval配置](../frontend/orval.config.ts)：固定Orval开发依赖 **8.50.0**，测试打包器esbuild显式锁定现有 **0.28.2**，npm lock同步；Node **>=22.18.0**。现存依赖没有升级或删除版本。`npm ci --ignore-scripts`干净重装成功；重装后的生成/传输/类型/构建/Lint见[检查日志](evidence/b11-clean-install-check.log)。安装提示既有ESLint版本弃用，未在本轮擅自升级。生成所有v1契约，不生成健康检查；生成器不联网，输入仅仓库冻结JSON。
- [生成文件](../frontend/src/api/generated/api.ts)实际被[client](../frontend/src/api/client.ts)的全部22个JSON调用使用；路径、方法、请求字段、响应类型来自生成函数。[types](../frontend/src/api/types.ts)改为生成类型的别名，仅保留演示使用的可选档案号/下载可用标记等展示扩展。不是旁路展示的生成物。
- [transport](../frontend/src/api/transport.ts)只负责same-origin Cookie、错误信封/401处理及解包，明确接受成功`data:null`；二进制使用独立Blob适配。现有XHR上传进度、取消和PDF/图片/原生下载链保留；V1生成的UploadPlan只允许PUT。创建资料仍传Idempotency-Key，信号和cache选项继续透传。
- [query](../frontend/src/api/query.ts)将页面URL状态转为生成参数类型，使用生成枚举校验，不接受错误的枚举/非整数；错误沿用422/VALIDATION_ERROR展示。Orval根据explode输出重复键。后端仍保持原有业务校验，未扩大权限；手工构造的非法筛选值现在会在客户端显示校验错误。
- Mock课程夹具补齐Course字段，Catalog补years，与生成类型对齐；仍是明确标记的演示数据，不能代替真实后端验收。

配置依据：[Orval官方Fetch指南](https://orval.dev/docs/guides/fetch/)及[配置参考](https://orval.dev/docs/reference/configuration/output/)。生成产物还经过锁定版本Prettier统一格式，不手改生成文件。

## 可重复入口

在仓库根目录：

```sh
# 只使用临时空数据库，不连接SMTP；运行时schema落到仓库冻结文件
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/freeze-openapi.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/freeze-openapi.py --check
cd frontend
npm ci --ignore-scripts
npm run api:generate
npm run api:check
npm run test:api
npm run build
npm run lint
```

`api:check`重新生成并逐字节比较所有输出；成功或失败都恢复检查前的生成文件。已故意添加漂移标记验证非零退出与恢复行为，再连续两次干净生成比较通过。依赖下载只发生在npm安装阶段。本机无全局Node时按backend README设置bundled Node到PATH，然后通过`pnpm dlx npm@11.6.2`运行npm；实际Node为24.22.3。

真实后端与浏览器：

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/v1 -q
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/check-registration-mock.py
```

两者分别使用5178和5179；HTTP/SMTP为临时目录和回环端口，需要允许绑定本机端口。后者明确是Mock对照，不计入真实业务验收。

## 验证证据

| 检查 | 实际结果/证据 |
|---|---|
| 修正前 | 新schema回归因Resource.grades缺少enum失败；[初始失败](evidence/b11-schema-red.log) |
| 首批schema/注册 | 9 passed，8.83s；[日志](evidence/b11-schema-auth.log) |
| 先期桌面/手机与schema | 3 passed，13.69s；[日志](evidence/b11-browser.log) |
| 全部后端/浏览器回归 | **52 passed in 66.47s**；见[最终日志](evidence/b11-full-tests.log)和[汇总](evidence/b11-summary.json) |
| 生成漂移与冻结一致性 | 人为漂移被拒绝且工作区内容恢复；两次干净生成无差异；运行时/冻结40路径相等；[日志](evidence/b11-generation.log) |
| 传输边界 | 3/3通过，仅回环HTTP夹具；重复键、null、auth401/普通401、坏信封、幂等头、JSON null、206原字节；[日志](evidence/b11-transport.log) |
| 类型/构建/Lint | 全部通过；仅原有PDF大包提示；[日志](evidence/b11-frontend.log) |
| Mock对照 | 新注册/旧登录、重复键与确切演示ID、响应经后端Pydantic模型校验、取消返回null；[日志](evidence/b11-mock.log) |

真实浏览器关闭Mock并阻止service worker，桌面1440×1000/手机390×844均走当前生成客户端：新用户OTP→注册页刷新→昵称确认→带request_id回跳；旧用户直接登录回跳；已有会话不发码；PDF上传检查、预览、原名下载/字节相等、后端重启保持会话。新增断言确认：

1. 六组多选参数college_ids/course_ids/type_ids/grades/semesters/years实际HTTP均是重复键，无逗号合并或括号数组；使用专属关键词隔离样本后，返回ID集合精确等于预期两条，第三条排除，页面也显示相应两条。
2. 空检索返回items=[]、total=0。相同生成创建请求及同一Idempotency-Key重试返回同一资料ID。
3. 真实征集列表返回预期征集ID；独立新管理员通过真实OTP/注册打开既有工作台，生成dashboard响应三个计数均与空库一致。生成上传状态接口返回uploading；取消上传和退出均解包为null，退出后auth/me为401。

首轮新增浏览器夹具的两个问题已修正：中文字符串不能直接作HTTP幂等头；已有浏览器投稿也符合筛选条件，须用样本专属关键词隔离。它们是测试夹具问题，不是生产筛选缺陷。修正后再跑最终全量。

## 精确剩余项

- 原独立`frontend-v1`仍不兼容新的verify分支响应；必须配套本分支的前端改动。未推送远程，也未替换其他工作区。
- OpenAPI描述和TypeScript生成不等同运行时完整JSON验证；transport检查信封，关联权限、文件安全与字段间约束仍由后端业务代码执行。演示扩展不强迫真实后端返回可选展示字段。
- 本人编辑/撤回与完整后台UI仍未接；接口已有，但本轮不扩建这些页面。
- 正式SMTP/校园实投、生产HTTPS代理/扫描器/备份恢复/容量、真机移动设备及复杂真实课件仍未验。只有隔离SMTP与合成资料，未读取生产凭据。
