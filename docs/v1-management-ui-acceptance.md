# 我的投稿与管理 UI 本地验收（2026-12-01）

基线 `9e822c64cfc5195fa5f7e3d6411f701718971e0f`，分支 `fyq-后端`。本轮把现有 V1 API 接入实际 React 前端，保留当前样式、会话保护和生成契约调用。没有更改后端状态模型、认证协议、OpenAPI、依赖或生产配置。未 push、部署或使用外部邮件服务。

最终全仓 **90 passed in 163.73s，exit0，无skip**；独立账号切换专项 **1 passed in 4.13s，exit0**（加强观察器存活断言后）；生成API传输 **3/3**，类型/lint/契约冻结/生成一致性/构建均通过。现有API范围内接线已完成，本文末尾的接口缺口保留。

## 实现与运行证据

| 入口 | 已接入行为 | 本地浏览器/HTTP 证据 |
|---|---|---|
| 个人中心 → 我的投稿 | 本人分页/检索/展示状态、详情、附件预览/下载、完整编辑、撤回确认 | 桌面1440与移动390；本人保存/刷新；他人ID拒绝；撤回取消与确认；下载字节SHA-256 |
| 本人编辑 | 保留旧附件与历史分类/征集关系；替换附件重新分享确认；编辑回待审核 | 已停用学院/课程/类型、已关闭征集不被清除；新文件未确认不保存；隐藏与撤回不恢复公开 |
| 管理台 → 资料管理 | 搜索、学院/课程/审核/展示筛选，分页，编辑，通过/拒绝，上下架 | 21条真实SQLite记录分页；拒绝隐藏、审核不自动上架；管理员编辑保留审核状态；过期页面上架收到实际409 |
| 基本批量操作 | 通过、拒绝、下架、上架、修改分类；逐条失败原因 | 成功1/失败1的部分结果；五种状态动作与分类更新；后退清空不可见选择 |
| 批量录入 | 真上传，每文件独立资料，公共分类，逐条标题/年份/类型，进度、失败与重试 | 两份成功与损坏PDF失败；分类被另一会话停用后创建失败；逐项重试复用已上传file_id，上传次数仍2、资料总数2；逐条年份/类型持久化 |
| 分类与课程 | 学院/类型/课程新增、编辑、启停；课程学院关联与别名 | 三类真实增改启停；历史停用学院关联保留，后端拒绝时显示错误 |
| 征集管理 | 新建发布、编辑、关闭/完成/重新开放，检索状态与关联投稿 | 状态切换持久化；空关联列表及有响应的真实关联资料；分类失败时禁止保存，可直接重试恢复 |
| 操作审计 | 分页查看实际操作者/动作/对象/原因/时间 | 拒绝原因存在；App重启后仍可查询 |

所有浏览器均 `VITE_ENABLE_MOCKS=false`，真实本机FastAPI/SQLite和文件存储，合成PDF及隔离账号。一般管理用例只把真实OTP接口签发的会话Cookie带入浏览器以避免同邮箱30秒发码冷却；**新增同标签页账号切换用例从浏览器发码、收信、注册到退出完整执行，不注入Cookie**。分类失败用例只中断 `/catalog` 网络请求，不伪造API返回；其余调用使用真实响应。

账号切换用例在同一标签页依次登录管理员、普通A、普通B。管理员正常退出后，A后退到管理URL显示无权限且接口403；A打开自身撤回资料后正常退出，B的投稿首屏及后退到A详情都不显示A专属标题，详情接口403。DOM观察器记录账号切换后的动态渲染，检查未短暂插入旧私有标题。该观察范围不包含退出/登录过程的每一帧；此项结果见最终执行记录。

## 检查与审查

运行时：Python3.9.6、SQLite3.51.0、Node24.22.3；真实Chromium、Caddy2.11.9及ClamAV1.5.5沿用既有本地工具。生成契约与构建检查必须在Vite浏览器测试之前完成：现有 `generate-api.mjs --check` 会临时重写生成文件，若与Vite并行会触发热重载。曾发生一次重试表单消失的中间失败，保留在 [并行检查中间日志](evidence/management-browser-generation-overlap-20261201.txt)，不将该轮算为通过。

- [静态检查命令、退出码及用时](evidence/management-static-checks-20261201.json)：冻结40条路径、TypeScript、ESLint（无告警）、生成一致性、3项真实HTTP传输测试、Vite生产构建，均exit0。
- [全仓日志](evidence/management-full-tests-20261201.txt)与[命令记录](evidence/management-full-check-20261201.json)：90 passed in 163.73s，exit0；包括本轮管理用例及既有认证、文件、持久化、HTTPS、恢复、真实扫描回归，无skip。
- [同标签页登录切换专项](evidence/management-account-switch-20261201.txt)：真实UI登录/退出和历史导航边界。
- [独立审查](evidence/management-review-20261201.md)：三项数据/选择状态P2及一项重试P2已修复并复审。
- RED证据：[缺入口](evidence/management-entry-red-20261201.txt)、[三个审查问题](evidence/management-review-red-20261201.txt)、[重试不可点](evidence/management-catalog-retry-red-20261201.txt)、[缺逐条年份](evidence/management-import-fields-red-20261201.txt)。初次发码冷却、定位器重复/标签不准确等测试编写失败未作为功能RED证据。

测试文件 `tests/v1/test_management_browser.py`；完整命令为 `PYTHONDONTWRITEBYTECODE=1 YIXUE_NODE=/Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node .venv/bin/python -m pytest -q`。已有全仓测试中的低规模负载冒烟仍会运行；其新输出单独归档为 `management-legacy-smoke-20261201.json`，历史 `local-load.json` 原字节保留。没有重启100用户性能实验。

已归档[移动编辑](evidence/management-mobile-edit-20261201.png)、[桌面编辑](evidence/management-desktop-edit-20261201.png)、[逐项导入结果](evidence/management-import-retry-20261201.png)；其余本机截图在 `.local/browser-evidence/management/`，编辑页检查文档无水平溢出；截图用于合成数据布局检查，不是生产或真机验收。

## 明确保留的接口和验收边界

1. 当前冻结API的本人/管理资料类型没有 V1文档中的 `review_reason`、`visibility_reason`、`safety_reason`、`can_edit`、`can_withdraw` 和 uploader显示名。UI按现有状态和实际403/409控制动作；拒绝/下架原因可在管理员审计查看，**本人页展示原因仍缺后端字段，未宣称完成该项**。没有编造原因或放宽权限。
2. 当前后端在任何课程PATCH时会重新验证所有所属学院必须启用。课程含已停用学院时，前端保留关联并显示实际验证错误；须先明确重新启用学院或调整关联，才能保存课程。这是既有API限制，未静默删关系。
3. 导入队列、逐项幂等键在当前页面存活期间保留，成功项不重放；刷新/离开页面后的队列恢复不属于当前实现。尚未做真实网络丢失响应/浏览器崩溃恢复验收。
4. 生产SMTP、域名/服务器、真实病毒库更新、真实课件和真机仍沿用运维报告未验边界；100用户突发搜索性能目标仍未通过。此轮的本地UI通过不改变这些状态。

## 后续私有契约收尾

上述第1项原因/许可/投稿人字段缺口在后续本地增量中已补齐，见[私有资料契约验收](v1-private-resource-contract.md)。历史原因无法确定时仍返回null，资源级安全重检机制未新增；原90项证据保持其原验收范围。
