# 资源列表只读实验：撤回候选，恢复d82c6c1

2026-11-30，17:00前的最后一轮。**没有保留新的产品修正。资源列表只读、以及只读并发限额1两个候选均撤回；全部后端运行源码恢复为`d82c6c12d27b010b0f7321263ad00df4076638da`，原300ms目标仍未整体通过。** 未启用WAL、未改负载、阈值、API或既有有界候选查询。

## 单因素实证

先检查三类列表`GET /resources`、`GET /users/me/resources`、`GET /admin/resources`：会话读取、权限、候选、筛选、视图及分页均无业务写入。第一个候选仅让这些列表在`query_only=ON`、`BEGIN`的同一连接/快照中执行；其余请求维持`BEGIN IMMEDIATE`。第二个候选只再增加资源列表并发限额1，在开启快照前等待，排队时不预先缓存会话或可见性。

每个候选均连续两遍原负载：100会话、1000资料、10个约1MiB PDF、10轮/2秒、相同seed和轨迹、`burst`、`mixed,control`。实际在途峰值每阶段均为100。未插桩搜索延迟，单位ms：

| 版本/轮次 | 混合P50 / P95 / P99 | 对照P50 / P95 / P99 | 整体 |
|---|---|---|---|
| 仅列表只读1 | 570.740 / 722.823 / 728.726 | 572.476 / 723.430 / 734.653 | FAIL |
| 仅列表只读2 | 575.260 / 726.793 / 733.202 | 571.128 / 721.641 / 728.146 | FAIL |
| 只读+限额1，轮1 | 443.572 / 824.806 / 888.103 | 180.571 / 296.692 / 310.621 | FAIL |
| 只读+限额1，轮2 | 455.101 / 842.878 / 897.636 | 183.818 / 298.208 / 309.565 | FAIL |
| 恢复d82c6c1再跑 | 158.610 / 1149.805 / 1585.906 | 159.063 / 862.896 / 1291.791 | FAIL |

只读候选缩短了P95，但把搜索P50显著推高；限额1的对照阶段两次分别达到296.692/298.208ms，**混合阶段仍失败，不能以对照过线替代整体通过**。限额1还让混合P95相对无限额只读回退。未获得可靠的整体改善，因此按任务边界撤回，不以某个最佳分位数保留候选。

单独插桩限额1的原负载，混合/对照入口限额等待P95为838.353/288.766ms，线程池等待为0.221/0.236ms，读取会话耗时为12.117/0.183ms，持有读快照的业务耗时为16.705/2.853ms。排队计时在实际Semaphore.acquire前后采集，未改变容量。插桩轮搜索P95为865.733/312.047ms；这是诊断开销下的结果，不覆盖未插桩结果。分位数不可相加，亦不推断所有退化只有一个原因。

六轮完整负载（上述五轮加一轮插桩）共36,000次测量请求，全部200且语义检查成功；每轮mixed授权/完整下载各1000次、1,049,184,000字节、100次独立SHA-256抽样全通过，阶段后100个会话复核有效。所有运行清理临时状态；外部时间上限未触发。实际速率、迟到、错误计数、各操作分位数与原始轨迹见 [汇总](evidence/resource-readonly-summary-20261130.json) / [CSV](evidence/resource-readonly-operations-20261130.csv)。

## 正确性与恢复

[基线探针](evidence/resource-readonly-red-20261130.log)退出2，确认原列表等待无关写锁预约；[候选快照探针](evidence/resource-readonly-green-20261130.log)退出0，未暴露未提交资料。原探针的历史说明文字指此前候选，不能当成本轮接受结论。

候选上另有[3项针对性检查通过](evidence/resource-readonly-checks-20261130.log)：已提交快照可读、只读连接拒绝DELETE、排队后的搜索在会话撤销提交后返回401。候选未作为全功能通过的新版本交付；其[检查源码](evidence/resource-readonly-checks.py.gz)随实验归档，不混入恢复基线的测试集。

恢复后重新执行完整`tests/v1`：**61 passed in 72.19s，退出0**，结果见 [恢复后的全量日志](evidence/resource-readonly-restored-tests-20261130.log)。源码逐字节验证与d82c6c1一致；原负载脚本也逐字节不变。历史smoke原件保留，新smoke另存。

## 复核入口

- 无限额只读：[轮1](evidence/load100-resource-readonly-first-20261130.json.gz)、[轮2](evidence/load100-resource-readonly-repeat-20261130.json.gz)、[候选补丁](evidence/resource-readonly-unlimited.patch.gz)。
- 只读限额1：[轮1](evidence/load100-resource-readonly-limit1-first-20261130.json.gz)、[轮2](evidence/load100-resource-readonly-limit1-repeat-20261130.json.gz)、[被拒绝补丁及诊断计时改动](evidence/resource-readonly-limit1-rejected.patch.gz)。
- 诊断：[负载](evidence/profile100-resource-readonly-limit1-20261130.json.gz)、[服务端逐请求计时](evidence/profile100-resource-readonly-limit1-20261130.server.jsonl.gz)。
- [恢复基线的最新原负载](evidence/load100-resource-readonly-restored-20261130.json.gz)。

上述补丁仅是证据，不应直接应用为已验收修正。原始JSON/JSONL无损gzip，汇总保存原始和压缩SHA-256、各轮代码哈希、完整参数、退出码和超时标记。原负载复跑命令仍为：

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/load_v1.py \
  --arrival burst --order mixed,control --output .local/load-next.json
```

恢复全量命令：`PYTHONDONTWRITEBYTECODE=1 YIXUE_NODE=/Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node .venv/bin/python -m pytest tests/v1 -q`。运行环境仍为同一Mac、Python3.9.6、SQLite3.51.0、Node24.22.3；测试和负载串行执行，均为新建合成回环环境，不构成线上容量验收。未推送、部署或真实发件。
