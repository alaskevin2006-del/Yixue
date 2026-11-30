# 有界候选查询：正确性与100突发复测

2026-11-30，从 `65d46a31c9e4d2b7ea0f79b495fed6ef770cb881` 继续。**保留一个缩短搜索持锁处理时间的局部修正；原100会话突发搜索P95≤300ms仍未通过。** 未恢复此前退化的只读事务方案，没有改变负载脚本、参数、阈值或权限规则。

后续资源列表只读实验已撤回，运行代码保持本页d82c6c1版本；最新恢复验证见 [实验结论](v1-resource-readonly-experiment.md)。

## 改动及边界

[resource_candidates](../backend/domain.py)在同一原有`BEGIN IMMEDIATE`事务内读取课程快照，让SQLite提取标题、课程ID与资料别名，再使用Python的原字段拼接、`casefold`和子串匹配，筛出需要完整JSON解码的资料。公开、本人、管理员列表随后仍经过原来的可见性、字段筛选、排序、分页与视图构造。

没有持久索引、跨请求缓存或数据库迁移；**仍扫描资源JSON**。额外候选扫描最多取101条：超过100条就返回原始全量输入，不是把结果截断到100条。空关键词、SQLite不支持JSON函数时也回退原路径。课程修改与资料写入在下一个事务中可见。运行代码仅改`app.py`的一处列表读取和`domain.py`的候选函数；事务、鉴权、文件和审计实现不变。

## 正确性证据与曾拒绝的候选

- [初始RED](evidence/search-candidates-red-20261130.log)：唯一命中仍解码1000份资料，1失败/2通过，退出1。
- [阶段性GREEN](evidence/search-candidates-green-20261130.log)：5通过。随后扩展控制字符夹具，实际发现NUL漏搜，不能把这一阶段当最终正确。
- [NUL失败](evidence/search-candidates-bounded-green-20261130.log)：原流程返回`resource-0010`，候选漏掉。当前Python3.9.6/SQLite3.51.0中，直接读取`left\u0000right`长度10，传入Python SQLite回调后长度4；见 [最小探针输出](evidence/search-candidates-nul-probe-20261130.log)。[不安全候选补丁](evidence/search-candidates-nul-rejected.patch.gz)已保留，不能单独应用。
- 修正为保守保留JSON含转义NUL的资料，再由原Python过滤；它可以多读，不能漏读。[后续日志](evidence/search-candidates-nul-green-20261130.log)显示语义已通过，但原“只能解码1份”的统计断言因多保留一份NUL记录而失败。因此统计回归明确允许“1命中+1保守NUL记录”最多2份，原100会话负载及300ms阈值未变。
- [最终专项](evidence/search-candidates-final-green-20261130.log)：6通过，退出0；[完整回归](evidence/search-candidates-full-tests-20261130.log)：**61 passed in 71.78s**，退出0。

[回归文件](../tests/v1/test_search_candidates.py)执行423组公开/本人/管理员查询，与原来的全量输入流程逐结果比较，覆盖Unicode casefold、组合字符、全角、NUL、引号/反斜线、别名、跨字段子串、多值分类、状态、三种排序、分页及转义JSON。另以字面预期验证结果，不只检查HTTP200。

冷/热及并发正确性测试在原基线和最终候选都实际通过：同一数据服务重启两次，每次首次读取与随后5次热读取完全相同；12轮真实HTTP课程别名更新及可见性写入，与36次搜索并发。写入完成后旧别名和隐藏资料不再出现，重新发布可见；重复幂等请求没有新增资源或审计，审计增量精确为25条。**这里的“冷”是进程冷启动，未清空OS页缓存，不代表冷磁盘性能。** 原有真实浏览器、权限、批处理、文件授权、下载等全套回归也通过。

## 原负载重复结果

未插桩，均为100会话、1000资料、10个约1MiB PDF、10轮/2秒、相同seed与资料轨迹、`burst`、`mixed,control`；每个阶段实际在途峰值100。单位毫秒：

| 轮次 | 混合搜索P50 / P95 / P99 | 对照搜索P50 / P95 / P99 | 目标/退出码 |
|---|---|---|---|
| 本轮基线 | 264.798 / 1462.886 / 1910.700 | 260.684 / 1463.768 / 2012.541 | FAIL / 2 |
| 最终候选 | 158.591 / 1060.132 / 1477.124 | 157.382 / 848.375 / 1270.494 | FAIL / 2 |
| 最终候选重复 | 157.746 / 1152.920 / 1579.276 | 156.393 / 1157.759 / 1493.344 | FAIL / 2 |

上述三轮共18,000次HTTP全部200且业务校验成功；每轮mixed实际授权和完整下载各1000次，下载1,049,184,000字节，100次独立SHA-256抽样全通过；100个会话均在阶段后复核有效。实际搜索/s分别为混合49.353 / 52.128 / 52.087，对照51.002 / 51.780 / 51.791。所有阶段时长、迟到、错误计数、每操作P50/P95/P99和原始记录见 [汇总](evidence/search-candidates-summary-20261130.json)与 [逐操作CSV](evidence/search-candidates-operations-20261130.csv)。

两轮搜索P50/P95/P99均低于本轮基线，但对照P95在848～1158ms间波动，不能称为稳定达标。也不是所有操作都提速：授权P95从98.026ms升到103.138/106.350ms；详情和完整下载P95两轮均下降。这些代价和波动没有删去。

NUL不安全的先行候选也完成了一轮原负载，但**因正确性失败被排除出最终比较**；其日志、原始收据与代码补丁保留。最终插桩轮同样单列为诊断，不能替代未插桩验收。

## 持锁成本与剩余瓶颈

[交替A/B处理成本探针](../scripts/probe_search_candidates_cost.py)在临时SQLite中，对同一合成数据交替执行原／新完整搜索工作（过滤、视图、分页），每种查询每版本40次，200对结果全部相同。没有HTTP或锁竞争，文件仅为元数据夹具；这是处理成本诊断，不能作100用户或下载验收。

| 查询形态 | 原持锁中位ms | 新持锁中位ms | 原/新平均ms |
|---|---:|---:|---:|
| 唯一标题命中 | 2.657 | 1.483 | 2.855 / 1.456 |
| 宽标题命中994条 | 13.320 | 13.384 | 13.869 / 14.332 |
| Unicode课程别名499条 | 8.105 | 8.370 | 8.755 / 8.470 |
| 无命中 | 2.678 | 1.501 | 2.965 / 1.464 |

宽标题回退有约3.3%的平均额外成本（P95 17.829→18.708ms）；没有宣称宽查询普遍变快。保留候选的依据是有界回退、完整语义回归和两轮原验收负载的重复改善，而非某个最优单次值。

原负载最终插桩的mixed/control持锁业务P95为6.737/6.577ms，候选处理P95为6.086/5.873ms；SQLite BEGIN等待P95仍达1096.176/1009.115ms，线程池排队P95为145.626/147.283ms。完整搜索SQL为12条（前轮10条，增加JSON能力探测及课程快照读取），收益来自减少完整JSON解码，不能说SQL条数也减少。分位数不可相加；逐请求计时已保存。**剩余长尾主要仍在写锁等待，300ms目标未解决。**

## 复跑与收据

Python3.9.6、SQLite3.51.0、Node24.22.3，同一Mac/回环，热文件、短时合成负载；没有生产容量或冷磁盘结论。请串行运行，输出使用新路径：

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/load_v1.py \
  --arrival burst --order mixed,control --output .local/candidates-next.json
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/profile_load_v1.py \
  --arrival burst --order mixed,control --output .local/candidates-profile-next.json
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/probe_search_candidates_cost.py \
  --output .local/candidates-cost-next.json
PYTHONDONTWRITEBYTECODE=1 \
YIXUE_NODE=/Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node \
.venv/bin/python -m pytest tests/v1 -q
```

- 未插桩：[基线](evidence/load100-candidates-before-20261130.json.gz)、[最终](evidence/load100-candidates-final-20261130.json.gz)、[重复](evidence/load100-candidates-repeat-20261130.json.gz)。
- [NUL不安全候选](evidence/load100-candidates-first-20261130.json.gz)仅保留为被拒绝的历史证据。
- 最终插桩：[负载收据](evidence/profile100-candidates-final-20261130.json.gz)、[逐请求计时](evidence/profile100-candidates-final-20261130.server.jsonl.gz)。
- [交替处理成本原始记录](evidence/search-candidates-cost-20261130.json.gz)。

原始JSON/JSONL无损gzip，汇总记录原始/压缩SHA-256、最终源码哈希及完整参数。旧记录未覆盖。所有服务、DB、文件和SMTP仅在新的临时隔离环境运行并清理；未push、deploy或发送真实邮件。此修正只在本地提交，之前所有线上未验边界保持不变。
