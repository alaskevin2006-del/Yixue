# 100 会话突发：分层定位与单次搜索内的课程复用

2026-11-30，北京时间17点前完成；基线 `c479ebab3224cc9f1e7cb1ff430fb8e29f0736a1`，原独立项目、`fyq-后端`。**已定位并减少重复课程读取，保留了一个最小修正；100在途搜索P95仍未达到300ms，性能验收继续失败。** [上一轮报告](v1-load100-report.md)与此前拒绝的只读事务补丁均保留，未重新应用。

后续有界候选查询、NUL回归和61项全量结果见 [增量报告](v1-search-candidates.md)；本页保留65d46a3轮次。

## 不变的验收负载与结果

[scripts/load_v1.py](../scripts/load_v1.py)与基线逐字节一致。仍为100个独立普通用户会话、1000条资料、10个约1MiB的合成PDF、每用户10轮/2秒节奏、同一seed与资料轨迹、`burst`、`mixed,control`顺序；搜索目标仍为P95≤300ms。每轮从全新临时DB、文件与回环SMTP开始。没有重试、丢弃槽位、降低阈值或以诊断小样本替代原负载。

以下均为**未插桩**完整实跑，单位毫秒。每个阶段在途峰值100，每个阶段前后验证会话；并发指客户端实际未完成的HTTP操作，不是数据库工作线程数。

| 轮次 | 混合搜索P50 / P95 / P99 | 对照搜索P50 / P95 / P99 | 结果/退出码 |
|---|---|---|---|
| 本轮修正前 | 366.484 / 1786.481 / 3146.718 | 371.651 / 1689.611 / 2344.148 | FAIL / 2 |
| 课程复用后 | 260.509 / 1468.160 / 1915.002 | 261.217 / 1473.004 / 1920.326 | FAIL / 2 |
| 课程复用重复复测 | 260.121 / 1472.698 / 2036.123 | 261.673 / 1367.295 / 1830.753 | FAIL / 2 |

三轮未插桩共18,000次测量HTTP，全部200且语义校验成功；每轮mixed完成1000次实际授权与1000次完整下载，收到1,049,184,000字节，100次独立SHA-256抽样全部一致。两次修正后复测的搜索P50/P95/P99均低于本轮修正前值，但短时本机差异不是稳定容量保证。实际搜索率分别为混合49.363 / 51.264 / 50.979次每秒，对照49.030 / 50.392 / 50.724次每秒；不能只凭计划50次每秒宣称达到吞吐量。

并非每项尾延迟每轮都下降：首次修正后的授权P99从323.761ms升至404.570ms，重复复测为303.492ms；该波动和整轮原始数据均保留。详情与完整下载P95在两次复测中均低于本轮基线，不能把一次搜索改善表述为所有操作稳定提速。

[机器可读汇总](evidence/profile100-summary-20261130.json)保留阶段时长、计划迟到、请求/错误/状态码、下载字节、每操作P50/P95/P99及源代码哈希；[逐操作CSV](evidence/profile100-operations-20261130.csv)包含对照、混合、全部插桩与未插桩轮次。每份原始收据有逐请求数据、并发时间线和下载哈希样本；空操作不判通过。

## 分层定位

[scripts/profile_v1.py](../scripts/profile_v1.py)用全新合成夹具和同样100个已验证会话，分别测量1用户30次、100用户3轮突发。小样本搜索用固定唯一关键词隔离路径差异；它不是验收负载。独立bare ASGI分支在同一服务进程中直接响应，不经过框架、会话或DB；另外测量相同FastAPI中无DB的async/线程池分支、真实`auth/me`及完整搜索。只有诊断入口添加这些分支，正式app没有新增接口。

修正前小样本（100用户、每项300请求）：

| 路径 | 客户端P95 ms | ASGI服务端P95 ms |
|---|---:|---:|
| 独立bare ASGI，无DB | 41.051 | 0.055 |
| FastAPI async，无DB | 54.456 | 28.630 |
| FastAPI线程池，无DB | 61.817 | 30.981 |
| 真实会话检索 | 322.249 | 288.040 |
| 完整搜索 | 1604.462 | 1567.608 |

这把客户端/传输与框架开销、会话查询和完整搜索区分开来；不能把同机干扰本身当作原因。诊断记录每次提交线程池到线程开始的排队、真实SQLite `BEGIN IMMEDIATE`执行等待、持锁业务、资料读取/JSON解码、筛选以及线程CPU时间。资料读取计时包括游标迭代，并非纯JSON时间。

随后通过 [profile_load_v1.py](../scripts/profile_load_v1.py)对**原始100会话、相同轨迹的完整对照/混合负载**插桩，确认小样本发现。串行基线与修正后，各阶段均完成1000次搜索：

| 阶段/版本 | 线程池排队P95 | BEGIN等待P95 | 持锁业务P95 | 资料读取P95 | 筛选P95 | 每次搜索SQL条数 |
|---|---:|---:|---:|---:|---:|---:|
| mixed / 基线 | 425.167 | 1524.554 | 15.905 | 11.810 | 5.750 | 1009 |
| mixed / 修正 | 273.692 | 1422.169 | 13.441 | 12.508 | 0.697 | 10 |
| control / 基线 | 420.031 | 1636.432 | 15.686 | 10.106 | 5.966 | 1009 |
| control / 修正 | 271.077 | 1418.327 | 12.063 | 10.613 | 0.839 | 10 |

分位数来自各自序列，**不能相加或相减当作同一请求的耗时分解**；原始逐请求记录可按ID核验。插桩本身有成本，不能与未插桩值直接等同。首次完整插桩pilot可能与后续诊断建夹具的尾部重叠，保留但不用于归因；上表使用明确串行复跑的基线。

另在独立进程、服务端无并发请求时运行100次真实SQLite资料读取/筛选，使用cProfile区分CPU：

| 指标 | 基线 | 课程复用后 |
|---|---:|---:|
| 100次搜索墙钟 / CPU 秒 | 0.795 / 0.794 | 0.420 / 0.420 |
| 课程`get`调用次数 | 100,000 | 100 |
| 课程`get`累计秒 | 0.340 | 0.001 |
| `json.loads`调用次数 | 200,000 | 100,100 |
| 资料`rows`累计秒 | 0.335 | 0.333 |

这里没有HTTP客户端/线程池争用，CPU与墙钟接近；重复课程读取是可消除的明确成本，基线累计约占该剖析42.7%。cProfile累计时间存在嵌套，不能将JSON与课程读取累计时间相加。修正后全量资料读取成本基本未变。

## 最小修正与回归

唯一运行代码改动在 [domain.filtered](../backend/domain.py)：在一次筛选调用内按course_id复用已读取课程对象。没有跨请求缓存，没有数据库迁移、只读事务、锁策略或权限变更；仍使用原来的字段拼接、Unicode casefold、子串匹配、筛选与排序。下一次调用重新读取，因此课程名称/别名修改立即可见。

先运行[新增回归](../tests/v1/test_search_course_reads.py)，真实SQLite trace显示两门课程产生101次重复查询，得到 [RED：1 failed / 1 passed](evidence/search-course-cache-red-20261130.log)，退出1。最小修正后 [GREEN：2 passed](evidence/search-course-cache-green-20261130.log)，退出0。真实HTTP覆盖Unicode别名、跨字段子串、年份筛选、排序分页、隐藏资料及课程别名更新；SQLite回归也验证同一事务内第二次调用不会持有旧缓存。

最终完整命令：

```sh
PYTHONDONTWRITEBYTECODE=1 \
YIXUE_NODE=/Users/s18859psp/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node \
.venv/bin/python -m pytest tests/v1 -q
```

结果：[**57 passed in 66.05s**](evidence/search-course-cache-full-tests-20261130.log)，退出0；Python3.9.6、Node24.22.3。包含原有真实桌面/手机浏览器和权限、幂等、可见性、文件授权回归。旧单资料smoke记录未覆盖，最新smoke另存；它不替代上述验收负载。

## 复核入口与剩余边界

```sh
# 原始完整负载：当前仍应如实返回2；输出必须用新文件名
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/load_v1.py \
  --arrival burst --order mixed,control --output .local/load-next.json

# 小样本分层 + 独立CPU剖析，仅诊断，不作目标验收
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/profile_v1.py \
  --output .local/profile-next.json

# 原始完整负载的诊断计时，额外生成*.server.jsonl
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/profile_load_v1.py \
  --arrival burst --order mixed,control --output .local/profile-full-next.json
```

需允许回环端口。以上脚本自行创建并删除临时服务、DB、合成文件和本地SMTP，不接受远程URL。**应串行运行**，不要同时执行测试/压测以引入可避免的争用。诊断ASGI模块仅由诊断脚本启动，不用于正式服务。原始JSON/JSONL无损gzip归档，汇总列出每份原始与压缩SHA-256：

- 未插桩：[基线](evidence/load100-pre-cache-20261130.json.gz)、[修正](evidence/load100-course-cache-20261130.json.gz)、[重复复测](evidence/load100-course-cache-repeat-20261130.json.gz)。
- 分层与CPU：[基线](evidence/profile100-cpu-baseline-20261130.json.gz)、[修正](evidence/profile100-cpu-course-cache-20261130.json.gz)。
- 原始负载插桩：[串行基线](evidence/profile100-full-serial-baseline-20261130.json.gz) / [逐请求服务端计时](evidence/profile100-full-serial-baseline-20261130.server.jsonl.gz)，[修正](evidence/profile100-full-course-cache-20261130.json.gz) / [逐请求服务端计时](evidence/profile100-full-course-cache-20261130.server.jsonl.gz)。
- 探索记录保留：[首轮小样本](evidence/profile100-baseline-20261130.json.gz)、[完整pilot](evidence/profile100-full-baseline-20261130.json.gz) / [pilot计时](evidence/profile100-full-baseline-20261130.server.jsonl.gz)。

当前未解决的是**100在途情况下的SQLite写锁等待长尾，以及每次搜索全量资料JSON读取**；线程池也因此排队。下步需要针对这些剩余耗时设计有边界的查询/事务方案，并继续验证权限、幂等与写入并发，不能据此直接恢复此前退化的只读补丁。本轮不再叠加第二个猜测性修正。

这仍是同一Mac的短时、热文件、合成资料负载；系统其他活动、调度与CPU频率未被完全控制，不外推生产容量。未push、merge、deploy或发外部邮件，未接触线上数据；生产、长时间soak、冷文件和真实校园邮件等此前未验边界不变。
