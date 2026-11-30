# 运维增量只读审查

范围：基线 a0cef247545673fa0b778bf8a87c21b4d981ef87 至本轮工作树，含未跟踪的新源码、配置、测试和报告。独立子代理按 requesting-code-review 技能执行，只读检查，没有改文件、发外部请求或独立重跑全量。

首次结论：1个P2，`backend/backup.py` 的文件名白名单不接受 App `inspect_archive` 在崩溃后可能留下的 `inspect_<id>.tmp`，导致停止所有写入者后备份仍失败。代理用独立临时目录复现，影响为备份可用性，不是已观察的数据丢失。

执行方核实 `backend/files.py` 的真实临时文件路径，新增回归并观察到 `invalid private filename`（[RED，exit1](ops-review-red-20261201.txt)）；最小修正允许 `.tmp`，保留路径字符、普通文件与symlink检查。回归断言清单大小/SHA-256和恢复后精确字节。

复审结论：P2已由代码检查确认修复，无其他可执行发现；本地就绪以专项/全量通过及报告更新为条件。测试结果见 [专项](ops-review-green-20261201.txt)、[最终全量](ops-final-full-tests-20261201.txt)、[命令与退出码](ops-review-final-checks-20261201.json)。

审查明确保留的范围边界：不遵守锁的外部写入者；掉电耐久/跨机器恢复；正式病毒库新鲜度、覆盖和整库超时适配；正式SMTP与部署；性能目标。它们均已在操作文档与验收报告标记为未验/外部运维责任或FAIL，没有作为本地通过条件悄悄删除。
