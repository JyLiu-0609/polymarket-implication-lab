# Polymarket Implication Lab 工程审查

**结论　保留现有实现作为研究基础，先修正可能改变研究结论的缺陷。暂缓增加策略、模型调用和部署规模。**

审查日期为台北时间 2026-12-22 晚至 12-23 凌晨。基线为公开仓库 [a27514962bea77eae68d36552a5171ebea35fcb4](https://github.com/JyLiu-0609/polymarket-implication-lab/tree/a27514962bea77eae68d36552a5171ebea35fcb4)。开始时本地与远端主分支提交相同，工作区干净，未见打开的 PR。本文的代码行号均针对该提交。只读观测和本地反例不能等同于真实订单或收益证明。

[状态](../STATUS.md) · [目标规格](../SPEC.md) · [分阶段验收](../PLAN.md) · [维护边界](../AGENTS.md)

## 1. 给项目负责人的判断

当前工具已经能在本地采样、做一部分严格逻辑证明、计算双边成本和演示顺序成交。它能帮助研究者否定具体候选，也能复算某些固定样本。**还不能可靠回答一段历史内共有多少真实可执行套利，或 AI 使收益提高了多少。** 判断完成度应分别考查证明、数据、执行和可复现性，单个百分比会掩盖决定性缺口。

最重要的三个事实如下。

1. 合成反例表明，现有通用重复合约检查能把相对开盘日期不同的合约判成双向等价，错误的方向可以支付 0。模拟执行也可能在市场截止后按新盘口记成交。两项问题都能让正例失真，见 R1–R3。
2. 12 月 22 日的 305 次请求有 97 次可计算成本。拥有完整分阶段计数的 74 次可定价请求中，扣费前正差价为 0。当前收益瓶颈包含原始价差不足、两腿行情缺失和事件集中，不能仅靠降低预留解决。无法报价的部分仍未知。
3. 当前留存设计能重放已挑选样本，无法还原大部分普通负例。中断还能让首次请求标记和日报分离。缺少可靠的分母时，扩充自动审核容易把采集偏差误当成模型效果。

**决策建议**　先让错误方向进入模拟的概率在已知回归集上降到零，再让研究过程可重放。现阶段只适合有边界、有记录的研究，不建议投入真实资金或付费扩容。

## 2. 审查范围与历史

审查覆盖 23 个 Git 提交的演进、README、历史报告与样本来源、配置、打包和流水线、38 个包内 Python 源码文件、前端静态文件、测试和脚本。按数据流重点追踪入口、规则、价格、模拟、存储和发布路径。抽查真实运行库时使用只读 SQLite 连接和本机 GET。未做形式化证明、全量安全审计、未授权接口探测或带资金验证。

| 演进 | 原有依据与今天的边界 |
|---|---|
| 初始实验与固定 BTC 研究 | [早期验收](ACCEPTANCE.md) 的 42 项测试属于 12 月 6 日。此后 [固定研究终报](FORWARD_FINAL_zh.md) 记录 11 个合约、15 对、13,005 次采样及 195,075 次重复关系检查，复核覆盖约 31.25 小时，0 主口径正例。旧研究已封存。 |
| 广域发现与证明修正 | [PR #7](https://github.com/JyLiu-0609/polymarket-implication-lab/pull/7) 改为滚动目录。[更正记录](PROOF_CORRECTION_zh.md) 撤回不同球队共用模板导致的错误正例。历史条件差额 +50.68674 美元不能计入绩效。R1 是另一类相对时间问题。 |
| 多主题、模型对照与跟踪 | [1,200 事件研究](DISJOINT_zh.md) 有 6 个原检索未命中的提名，5 个被否决、1 个待查。后续 [两个有共同词的方向](EVENT_SCOPES_zh.md) 和 [电影模板复核](ROUTES_zh.md) 单列，不能归给原盲测。 |
| 当前基线 | [PR #19](https://github.com/JyLiu-0609/polymarket-implication-lab/pull/19) 新增聚合成本分解、回访优先级和运行记录。[已发布日报](ACTIVITY.md) 是生成时的快照。历史报告和更正均予保留。 |

### 现有数据流

| 阶段 | 现状 | 工程判断 |
|---|---|---|
| 入口 | [CLI](../polyarb/__main__.py) 的 `scan`、`run` 与 [网页](../polyarb/web.py) 的 `serve --watch` 共用扫描管线。固定研究另用 [forward](../polyarb/forward.py)。 | 各入口行为不同。普通 CLI 的推送跟踪只观察，后台 [Scout](../polyarb/scout.py) 可以重新估价并模拟，后台普通扫描的模型调用上限为 0，另有顾问线程。 |
| 接入 | [HTTP](../polyarb/http.py) 有超时、有限重试、TLS 校验和可选 curl。[目录](../polyarb/discovery.py) 持久化 keyset 游标、目录 ID 和滚动池。[盘口](../polyarb/markets.py) 批量取价，缺失时单取。 | 已能读取真实数据。部分页面失败后可保留已有结果，需区分不完整批次。超时、限流和上游字段变化尚未进行长时间故障验证。 |
| 推送 | [持续深度](../polyarb/continuous.py) 重连后重建，编号可用时检查跳号，未编号流存在不可观测缺口。[跟踪](../polyarb/follow.py) 要求同次采集和连接，校验两腿约束。[健康检查](../polyarb/health.py) 单独累计有效时长。 | 局部验证通过。后台在扫描与跟踪间交替，常规每轮重订阅。整个服务运行时间不能用作每对市场持续监控时间。 |
| 检索与审核 | [检索](../polyarb/audit.py) 按规则、事件、主题和时间缩小范围。[模板](../polyarb/thresholds.py)、[已核谓词](../polyarb/expanded.py) 和 [专门案例](../polyarb/scopes.py) 负责有限证明。 | 支持触及、具体收盘、CPI、电影、体育等部分规则。一般条款和平均价等没有通用自动语义证明。模型支持需要独立复核。 |
| 计算与账本 | [定价](../polyarb/pricing.py) 使用 Decimal、逐档卖盘、费用与预留。[模拟](../polyarb/paper.py) 使用独立情景账户、限价、部分成交、可用现金与顺序敞口限制。 | 合成场景已复现。正常历史正例到真实市场公开终局的完整模拟链条尚未验证。 |
| 存储与交付 | [Store](../polyarb/store.py) 使用 SQLite WAL，混合 JSON、压缩缓存、事件表和磁盘文件。[日报](../polyarb/survey.py) 与 [公开摘要](../polyarb/journal.py) 读取后台记录。 | 单机结构合理。规则、请求、账户与发布视图之间没有一个覆盖所有对象的统一提交边界。GitHub 检查只验证提交的软件。 |

## 3. 实际验证

### 隔离的源码和安装包

本机 Python 3.12.5、Node 24.24.0、websocket-client 1.9.2、truststore 0.10.5。用 `git archive` 导出确切提交到忽略目录，在没有项目本地 .env 和真实运行库的副本里测试。安装包另用空虚拟环境和离线 wheel 安装。未启动竞争采集器。

| 动作 | 实际结果 | 只能说明 |
|---|---|---|
| Python 编译、JS 语法、`unittest` | 175 项通过，首次 1.366 秒 | 既有测试集在上述环境通过。远端 [4 个检查](https://github.com/JyLiu-0609/polymarket-implication-lab/actions/runs/51095792587) 成功，3.11、3.13 依远端记录。 |
| 两次 `demo`，同目录同配置 | 13 份元数据、21 次报价尝试、1 个合成条件正例。数据库合计 2 笔。保守情景配平 10 份、裸露 10 份，支付成本 12.5703 美元。宽松配平 20 份、成本 18.0950、合成已实现 +1.9050 美元。 | 特定输入与同计划重放幂等。该收益不得计入真实样本。 |
| `replay-live` | 3 条历史快照成本全部复现 | 按冻结时间重算，未验证今天仍可交易。 |
| `forward replay` | 返回 `stale_book` 并匹配保存状态 | 拒绝是本例期望结果，没有启动固定实验。 |
| `discovery replay` 默认、stream_recovery、totals 三个样本 | 均匹配，最优条件净下界分别为 −1.6790、−5.43094、−2.34365 美元。 | 验证保存样本计算。冻结输入仅含复算所需子集。 |
| 空目录 daily、compare、links、timing、journal、status | 正常退出，实验与比较结果为空 | 只能说明空状态可处理。 |
| Web 三个脚本 | 本机演示、证据、数量重算、导出、只读登录保护、桌面与手机导航通过 | 使用临时端口和浏览器配置，未测试公网部署或所有历史页面。 |
| 本地历史证书 | 核验 107 个已缓存分片、106,365 根连续分钟线，最高 97,924.49。A、B 规则哈希匹配。已知时间前一秒待证，后一秒证明成立。 | 复核现有 Binance BTC/USDT 文件，覆盖 UTC 2025-11-24 19:00 至 2026-02-06 15:45，右端不含。没有重新下载或证明外部来源永远不变。 |
| 干净安装 | wheel 构建和安装成功。demo、replay-live 可用。默认 forward replay 与 discovery replay 均退出 1，缺样本。 | 源码树通过不代表发行物自足，见 R8。 |

### 真实数据与归日

审查期间原有后台在运行。00:00:29 与 00:03:33 两次只读检查之间，进程已完成轮数从 10 到 12。最后一轮初始快照与结束跟踪可能跨日。下列数字来自本地服务的日报和只读数据库复核，公开仓库不包含该私有数据库。

| 台北时间 | 新 ID | 新事件组 | 首次组合 | 回访 | 可定价请求 | 达标 | 保守配平 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 12 月 22 日，18 轮 | 14,603 | 37 | 95 | 210 | 97 | 0 | 0 |
| 12 月 23 日，截至 00:03:33 的首轮 | 477 | 20 | 62 | 12 | 20 | 0 | 0 |

- 22 日首轮始于 23:08:46，最后初始快照为 23:59:59，末轮跟踪结束于次日 00:01:00。跨越约 52 分 14 秒，按轮归属的可核实推送共 942.387 秒。1 轮没有连续有效区间，1 轮发生观测断档，不能从现有日志断言原因。23 日首轮另有 54.795 秒。
- 22 日的 305 次请求涉及 299 对当日去重组合。首次组合中 52 对可定价。最终 97 次可定价，另有 149 次过旧、37 次不同步、12 次金额或预算不足、9 次空盘，合计 305。同步跟踪救回 65 次，已算在 97 次内。首次与回访按历史档案区分。
- 成本分解只覆盖后 11 轮的 212 次请求。首次 80 次中 45 次可定价，常规回访 88 次中 29 次可定价，按价格优先回访 44 次中 0 次可定价。合计 74 次可定价，扣费前正差价、扣费后正差价、预留后达标均为 0。各组选择条件不同，不能据此判定策略因果优劣。
- 新组按程序分类为体育 19、加密 12、电影 4、政府与立法各 1。第 2–15 轮没有新增组，第 16–18 轮分别新增 1、11、19 组。23 日首轮的新增组中 18 个体育、2 个加密。事件轮换仍集中，不能将组数解释成独立收益机会。
- 00:02:08 时数据库记录 89,093 个历史去重 ID、滚动池 10,000 条、队列 34,109 条。跨市场待初审 18,446 条，标为 proven 的历史方向版本 4,941 条。后者包含不同时间、可能到期或失效的关系。广域库中交易记录为 0。该时点目录计量约 559 MiB，默认阈值 1 GiB，增长率未测。
- 在一个只读事务内抽查当时仍保留的 8 轮、175 次请求，350 个初始约束引用和 132 个最终报价引用均可取回且摘要一致。引用次数包含重复。另有 1 轮最新上架渠道读取报错。摘要一致不能验证上游内容的真伪或历史完整性。
- 22 日存有一次 Codex 初筛及用量记录，已展示 50 个此前未见实验事件，0 提名。审查没有新发出模型请求。没有证据表明外部兼容 API 可用、模型能显著增加配平收益，或未见机会的市场一定不存在套利。

## 4. 风险登记与建议

P0 会让方向或模拟结果错误，相关正例不得作为可靠收益依据。P1 影响覆盖、复核或持续运行。P2 影响分发和运维便利性。下文标出复现、代码推断和未验证的边界。

### R1 · P0　通用重复规则存在错误证明〔已复现〕

[logic.py 第 182–196 行](../polyarb/logic.py#L182) 通过相同问题、正文、来源、截止时间、部分结算字段和占位词检查后，可直接给出 `proven`。这条路径没有将所有相对时间规范化到实际区间。规则哈希不同仍可进入这条路径。

构造两个可交易的合成合约，正文都是从本市场开盘起至年底，只要 X 站下雨就 YES。A 在 11 月 1 日开盘，B 在 12 月 1 日开盘。程序双向皆判 `proven`。若只有 11 月 15 日下雨，A=1、B=0，买 NO(A) 与 YES(B) 每对支付 0。此处证明的是程序边界，未发现某个真实订单因此亏损。

**建议**　不确定的重复文本退回待核。先把事件主体、指代、时间、来源、例外及缺失数据处理落到可比较字段，两个方向各自给出证据。保留撤回记录。当前 [latest](../polyarb/pipeline.py#L210) 和 [recheck](../polyarb/discovery.py#L281) 针对特定旧理由，不能代替全版本证书迁移。

### R2 · P0　不同研究入口对澄清和历史证明的要求不同〔代码核查〕

[固定组 refresh](../polyarb/forward.py#L23) 会分页检查澄清。广域 [MarketClient.refresh](../polyarb/markets.py#L136) 仅请求市场目录，[逻辑检查](../polyarb/logic.py#L149) 会拦截已出现的上下文，缺少完整性证明。未返回相关字段和成功查得零条有不同含义。[官方结算说明](https://docs.polymarket.com/concepts/resolution) 明确结算期间可能需要考虑补充说明。这里没有断言哪一份在交易的合约确实漏掉澄清。

另有反向问题。[扫描](../polyarb/pipeline.py#L48) 可使用本地合格历史证据，而 [跟踪准入](../polyarb/follow.py#L14) 重新调用证明器时未传同一份历史。依赖该证据的方向可能失去跟踪资格。默认 BTC 历史命令对应固定案例，不能自动覆盖任意资产和额外区间。

**建议**　基于可版本化的证据包统一证明、刷新及执行准入。澄清无数据、查询失败、不完整、已核实为空和存在修订分别编码。输入变化后冻结新版本，按当时可知信息独立重审。

### R3 · P0　模拟成交时点可能已经过期〔已复现〕

[quote](../polyarb/pricing.py#L124) 检查交易状态。[paper_choices](../polyarb/pipeline.py#L255) 刷新元数据后才生成计划，随后分时读取两腿。[execute](../polyarb/paper.py#L32) 检查哈希和盘口时间，未分别对成交时刻执行同样的 `tradable` 检查。

合成案例令两个市场在计划后 0.25 秒到期。第一腿在 0.5 秒、第二腿在 1 秒观察。独立调用 `tradable` 拒绝第一腿，模拟器仍记录 20 份配平并标为待结算。该测试是执行层注入的边界条件，没有发单。

**建议**　逐腿使用实际观察时间复核失效、暂停与版本。第二腿不能成交时必须保存第一腿的现金和裸露风险。增加第一腿前、两腿之间、第二腿后三个时点的到期和暂停测试。

### R4 · P1　坏数据可中止整轮，深度边界可丢失合格仓位〔已复现〕

- [BTC 解析](../polyarb/logic.py#L43) 对匹配文字结构但日期不可解析的输入抛出 ValueError。在临时目录替换合成目录的一条日期，`scan` 整轮退出并留失败状态。[普通循环](../polyarb/__main__.py#L210) 只在内层捕获 Blocked，[后台循环](../polyarb/scout.py#L170) 会退避重试。持续出现的坏记录可能反复阻断其他市场。
- [深度计算](../polyarb/pricing.py#L95) 在逐档成交时向下取数量步长，`size_curve` 使用原始总深度推导上界。合成卖盘出现 20.006 和 0.006 份两档时，0.01 步长下只有 20.00 份可取。直接报 20 份的条件净下界为 +1.7850 美元，整条曲线却抛出 `insufficient_ask_depth`。未验证现场是否出现这类精度，不能据此宣称漏掉真实盈利。
- [模拟扫单](../polyarb/pricing.py#L117) 将低于最低份额或金额的部分成交按零处理。合成请求 20 份、仅 3 份可得、最低 5 份时返回 0。该行为是当前模型假设。若实际撮合允许较小的残余成交，会低估风险。

**建议**　隔离单条格式错误并记录样本。按逐档可用精度计算共同上界，在可行网格内验证各项约束。对最小提交量与最小实际成交量分别建模，后者未核实前提供情景范围。

### R5 · P1　崩溃后首次请求与完成轮次可能不一致〔边界复现〕

[rotation.mark_requested](../polyarb/rotation.py#L39) 在收到订单簿批次后单独提交首次标记。[pipeline](../polyarb/pipeline.py#L198) 落扫描结果和最新指针后，后台才 [跟踪并归档](../polyarb/scout.py#L142)。在临时库记录首次请求，模拟中断并省略完成写入，重开库后同一对与同组均记回访，此时归档仍为 0。请求发生过的语义成立，但基于完整轮次的日报无法解释该首次记录去了哪里。

已存在的 CLI 扫描、运行中轮次也可能只有标记，不能把数据库里所有未匹配的引用视作崩溃。另有 [队列更新](../polyarb/discovery.py#L274) 覆写同键的最近审核，难以只靠队列表恢复全部历史。

**建议**　保留请求事实，明确进行中、完成、中断与补偿状态。分阶段事务、唯一标识、追加式审核和可重建汇总优先于大规模改库。轮次开始时记录不可变配置和代码版本。

### R6 · P1　证据保留策略限制历史研究〔代码与实库核查〕

[RollingStore.finish](../polyarb/scout.py#L31) 固定正报价、含计划及交易的轮次。普通可清理轮次默认只保留最近 8 个，随后删除缓存、推送带及事件。00:02:08 观察到 8 条待轮转记录。日计数保存更久，不能重新跑任意旧负例。[目录入口](../polyarb/discovery.py#L54) 达到容量阈值会阻断，轮内增长、长期写入和恢复时间未通过压力测试。

**建议**　先固定一批完整研究材料作为可重放集合。常规运行保留全部正例、计划、模拟结果和分层抽样负例，另存删除清单和摘要。根据每小时实际占用设保留期。若研究要求全量重算，须先确认磁盘预算。不要事后用新盘口恢复已删除的输入。

### R7 · P1　日报截点、读取快照与证据出口不统一〔实测与代码核查〕

00:00:29 的 22 日日报只有 17 轮，00:03:33 有 18 轮。依据 [survey.record](../polyarb/survey.py#L71)，轮次按初始扫描结束归日，在后续跟踪结束时才可见。这符合当前归日代码，仍需要明确何时可封账。第 13 轮推送发生 `observation_gap`，约 989 秒的跟踪墙钟跨度只计 54.428 秒有效区间。不能确定断档是网络、睡眠还是其他原因。

[日报](../polyarb/survey.py#L100) 对主要查询使用同一读事务，但 [Web 状态](../polyarb/web.py#L86) 和 [导出](../polyarb/pipeline.py#L238) 多次独立读取账户、交易、轮次及盘口。导出选最新轮次的决策盘口，再拼全部交易的执行证据，未显式覆盖每个历史计划的全部决策与约束引用。存在并发混读或证据不全的可能，未观测到真实资金对账错误。

**建议**　区分快照时间、提交时间和汇总版本。采用同一事务或固定轮次清单读取。每次导出运行引用完整性检查。新鲜度、缺口、可定价与已实现收益在首页分别显示。

### R8 · P2　发行包缺少默认回放数据〔已复现〕

[pyproject.toml](../pyproject.toml) 指定包内 `static/*` 和 `resources/*`。默认 [forward](../polyarb/__main__.py#L66) 和 [discovery](../polyarb/__main__.py#L105) 回放访问包外 `data/`。干净安装后分别缺 `forward_validation_capture.json` 和 `broad_discovery_capture.json`。同一环境的 `replay-live` 有资源回退。根配置与包内默认配置本次逐字节一致，但两份仍可能漂移。

**建议**　为小样本建立单一包资源入口，保留显式外部路径。在 [Checks](../.github/workflows/checks.yml) 增加从仓库外运行 wheel 的作业，逐条检查回放结果。保留 Python 3.11+ 支持，对可选流依赖建立可复现的已测版本清单。

### R9 · P1　费用和结算仍属研究模型〔官方说明、代码核查与算例〕

- [官方费用页](https://docs.polymarket.com/trading/fees) 说明费额舍入到五位小数。[Fee.amount](../polyarb/pricing.py#L13) 对每一档向上取到四位。按费率 0.01、数量 5、价格 0.35 举例，公式原值 0.011375，当前程序输出 0.0114。差异会累积在薄利、多档场景。未验证交易所逐笔聚合和同档拆分细节，不能把程序结果视为实际账单。
- [下单文档](https://docs.polymarket.com/trading/place-orders) 用份额解释 CLOB 的 `min_order_size`，[市场详情](https://docs.polymarket.com/market-data/market-details) 用 USDC 解释 Gamma 的 `orderMinSize`。当前双重约束是有依据的保守政策。实际订单类型和部分成交的接受条件没有通过真实委托验证。保留两项检查，单门槛只作敏感性分析。
- [执行与估值](../polyarb/paper.py#L32) 有独立情景、同计划去重、已消费深度保护、买盘估值、余额与敞口检查。只有 [settle_demo](../polyarb/paper.py#L119) 能按合成结果记已实现损益。未找到真实市场公开终局到账本的通用入账、争议挂起和纠正路径。未结算持仓可能长期占用模拟预算。
- 仓位搜索使用断点、固定点和预算边界。[计划阶段](../polyarb/pipeline.py#L255) 再把最佳量截到顺序敞口上限并重新报价。报价最优、计划可用、真正配平需要分别报告。端到端全局最优性未验证。

**建议**　先保存当前口径作对照，再新增可追踪版本的费用、余额与最终结算计算。只从公开终局证据更新模拟账本。对任一未完成环节显示未知。不能以模拟盈利为验收必要条件。

### R10 · P1　持续服务与 AI 增量缺少可比较的运行基线〔实测与代码核查〕

- 本次观察时后台开关开启，`live_orders_enabled=false`。[/healthz](../polyarb/web.py#L81) 表示网页进程可响应。[Scout](../polyarb/scout.py#L142) 的扫描、跟踪、完成及重试分阶段发生。当前 [云入口](../polyarb/cloud.py#L84) 启动只读网页和固定组 forward，并不托管广域 Scout。Render 文件存在不等于部署完成。未验证主机休眠后可用率，未创建云资源。
- [审核器](../polyarb/audit.py#L60) 优先确定性检查，缓存键含规则、提示、模型和服务信息。模型答案验证结构和原文，无权直接生成计划。[Codex 适配](../polyarb/codex_review.py#L55) 采用临时上下文与结构化输出。CLI 和外部兼容服务有不同配置。后台[名额预占](../polyarb/intake.py#L143) 按本地库计，不能把这个上限解释成所有命令和所有数据库共享的账户硬限额。
- [自动比较](../polyarb/breadth.py#L510) 目标上限为 1,200 个事件，实际受新颖性、模板去重、在线刷新、剩余名额、搜索间隔与库存约束。观察到的 50 个新事件不等于 1,225 对都被独立审核。主线依靠若干特定日期、文本、事件和哈希模板。没有证据支持通用自然语言推理或跨题材稳定增量。
- [轮换](../polyarb/rotation.py#L66) 保留首次组合，最多以约三分之一剩余回访名额优先看近期指示价。22 日 44 次价格优先请求无可定价样本。本次证据不支持扩大其配额。需检查这些低指示价是否集中在长期不更新或金额不足的盘口。

**建议**　把运行质量与研究发现分开验收。保留单进程采集和独立只读查询边界，先做可恢复的单机研究窗口。AI 采用同批冻结目录、非模型基线、盲审和反例复核。按新增独立证明、可定价率、配平率和调用成本逐层比较。未授权前不增加模型消耗。

## 5. 建议的技术结构

保留单仓库和 Python 模块，不急于拆服务。用有版本的类型和稳定数据边界替换跨层反复修改的候选字典。先在已有入口旁边加兼容读取和影子核算，确认一致再切换。优先排除误证，其次补可复算性和真实约束，最后衡量扩大搜索的收益。

| 模块边界 | 只负责 | 交付给下游 |
|---|---|---|
| 市场与规则接入 | 获取、校验、时间戳、澄清、来源和错误分类 | 版本化合约、报价、证据缺口 |
| 规则与研究 | 提名、反例、证据充分性、模型对照 | 有向证明、拒绝或待证，不改账户 |
| 定价与模拟执行 | 逐档计算、限额复核、逐腿成交与撤余 | 计划、两腿结果、敞口和现金变化 |
| 证据与模拟账本 | 唯一 ID、追加式事件、余额、估值、终局、修订 | 可固定截点的读模型与重放清单 |
| 工作进程和界面 | 调度、休眠与恢复、统计、界面、经审查的公开摘要 | 掌握状态、解释原因、定位证据 |

运行、查询、冻结重放采用同一组领域计算。SQLite 事务内写入状态和引用，大对象按摘要持久化，读者只消费已提交的版本。将云部署、多节点和额外数据源推迟到实测吞吐或容量证据要求改变架构时。验收顺序及停止条件见 [PLAN](../PLAN.md)。

## 6. 复验指南

以下示例在仓库根目录、已准备好的开发环境中执行。临时路径与本地采集库隔离。不要在既有研究目录内跑测试。网页脚本需要可用的本地端口，浏览器测试需要独立 Chrome 或 Chromium 及 websocket-client。

```sh
PY="$(command -v python3)"
A="$(mktemp -d)"
mkdir "$A/src"
git archive a27514962bea77eae68d36552a5171ebea35fcb4 | tar -xf - -C "$A/src"
cd "$A/src"
"$PY" -m compileall -q polyarb
node --check polyarb/static/app.js
"$PY" -m unittest discover -s tests -v
"$PY" -m polyarb --data-dir "$A/offline" demo
"$PY" -m polyarb --data-dir "$A/offline" demo
"$PY" -m polyarb --data-dir "$A/offline" replay-live
"$PY" -m polyarb --data-dir "$A/offline" forward replay
"$PY" -m polyarb --data-dir "$A/offline" discovery replay
"$PY" -m polyarb --data-dir "$A/offline" discovery replay --capture data/stream_recovery.json
"$PY" -m polyarb --data-dir "$A/offline" discovery replay --capture data/totals_capture.json
"$PY" scripts/smoke_web.py
"$PY" scripts/check_hosted_web.py
"$PY" scripts/check_dashboard.py
```

在同一个 shell 继续验证发行包。构建环境需预装 setuptools 和 wheel。本次最后两条命令稳定报缺文件，修复后应能在源码树外成功执行。

```sh
"$PY" -m pip wheel --no-build-isolation --no-deps . -w "$A/wheel"
"$PY" -m venv "$A/clean"
"$A/clean/bin/python" -m pip install --no-index --no-deps "$A"/wheel/*.whl
cd "$A"
"$A/clean/bin/polyarb" --data-dir "$A/installed" demo
"$A/clean/bin/polyarb" --data-dir "$A/installed" replay-live
"$A/clean/bin/polyarb" --data-dir "$A/installed" forward replay
"$A/clean/bin/polyarb" --data-dir "$A/installed" discovery replay
```

### 合成反例复验

回到导出的 `src` 目录，在 Python 中运行下段。调用项目已有函数，所有写入仅发生在临时目录。用于重现当前行为，不能当作预期正确结果。

```python
from dataclasses import replace
from tempfile import TemporaryDirectory
from polyarb.demo import fixtures, DemoClient, DEMO_NOW
from polyarb.logic import deterministic_review
from polyarb.markets import tradable
from polyarb.paper import make_plan, execute
from polyarb.pricing import Book, quote, size_curve
from polyarb.rotation import history, mark_requested
from polyarb.store import Store
from polyarb.util import Blocked, dec, load_config, utc

a, b = fixtures()[-2:]
cfg = load_config()
shared = dict(question="Will station X record rain by December 31?",
              description="Yes if station X records any rain after this market opens "
                          "and by December 31, 2026. Otherwise No.",
              resolutionSource="Station X", endDate="2027-01-01T00:00:00Z", version="v1")
def opened(m, month):
    when = f"2026-{month}-01T00:00:00Z"
    return dict(m, **shared, startDate=when, createdAt=when)

x, y = opened(a, 11), opened(b, 12)
for left, right in ((x, y), (y, x)):
    tradable(left, DEMO_NOW)
    print("R1", deterministic_review(left, right, DEMO_NOW)["status"])

with TemporaryDirectory() as tmp:
    s = Store(tmp)
    client = DemoClient(s)
    ta, tb = "demo-150-no", "demo-100-yes"
    books, _ = client.books([ta, tb])
    t = client.clock
    A = Book.parse(books[ta], a, "no")
    B = Book.parse(books[tb], b, "yes")
    X = replace(A, asks=((dec(".35"), dec("20.006")), (dec(".36"), dec(".006"))))
    print("R4", quote(a, b, X, B, 20, t, cfg)["net_floor"])
    try:
        print(size_curve(a, b, X, B, t, cfg)["decision"])
    except Blocked as exc:
        print("R4", exc)

    a, b = [dict(m, endDate=utc(t + .25)) for m in (a, b)]
    proof = deterministic_review(a, b, t)
    q = quote(a, b, A, B, 20, t, cfg)
    plan = make_plan("audit", {"id":"case"}, proof, 20, a, b, A, B, q, cfg)
    first, _ = client.books([ta])
    t1 = client.clock
    second, _ = client.books([tb])
    try:
        tradable(a, t1)
    except Blocked as exc:
        print("R3", exc)
    trade = execute(s, plan, "lenient", a, b, first[ta], second[tb], t1, client.clock, cfg)
    print("R3", trade["status"], trade["paired_shares"])

    history(s)
    for key in ("before", "restart"):
        c = dict(a="a", b="b", family="group")
        mark_requested(Store(tmp), [c], key)
        print("R5", key, c["first_quote"], c["first_group"], len(s.all("scout_round")))
```

基线输出要点为 R1 两次 proven，R4 先给出 +1.7850 再报深度不足，R3 已过期仍记录待结算 20 份，R5 首次标记由真变假但已完成轮次为零。

补充复验坏日期时，在上述合成市场原始副本的 BTC 描述中将第一个 `between` 和 `and` 之间改为 `not-a-date`。保持其他句子不变，在临时数据目录以该市场和另一份原始合成市场替换 DemoClient.catalog 的返回列表。基线扫描会抛出日期格式异常，失败记录仍写入状态。

### 复核历史与持续观测的限制

- 可公开的 [前 8 轮派生行](../data/activity_sample_20261222.json) 可用 `python -m unittest discover -s tests -p test_journal.py` 复算计数。它们不含完整盘口。私有历史证书的原始分片只在本机核验，公开 [证书摘要](../data/btc_history_certificate.json) 不足以替代原始文件。
- 已有服务可用只读 `GET /api/state?mode=live` 和 `GET /api/discovery/daily?mode=live&date=2026-12-22` 核对。离线重算时在数据库副本上读取 `scout_round`，按 `survey.day` 筛选，分别求和首次、回访、有效报价及 `stream.covered_seconds`。对 `survey.rows` 中的无向市场对分组，计算首次集合与可定价集合交集。只对包含 `price_stages` 的轮次比较扣费前后。不得将正例计数缺失的旧轮次直接补成零。
- 本次没有重新调用外部模型、重跑固定研究、执行新并行行情扫描、创建云资源、下真实订单或修改定时任务。现有采集器按原设置独立运行。缺少完整盘中历史、独立成交回执和足量终局数据，无法给出真实成交率、年化收益或稳定赚钱的结论。

**交付停点**　请确认 [路线末节的三个选择](../PLAN.md)。本次不进行代码修复、数据迁移、GitHub 发布或下一阶段开发。
