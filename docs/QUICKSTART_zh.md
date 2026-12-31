# 中文快速启动

本项目用真实公开行情研究严格包含关系套利，默认只模拟交易。没有钱包、签名或真实下单接口。请先读实际结果，再决定是否扩大研究。

## 离线复核一笔历史补价

本机只读观察端启用研究台时，打开「补价回放」，选择一笔显示「历史成本复算相符」的记录。输入组数并选择「复算成本」，再试算上下限。区间外一档的原因来自当时双腿的最低金额、份额、深度和资金限制。此操作只读原记录。

选择「保存单笔证据」后，在对应版本的源码目录执行以下命令，将文件名换成本机实际路径。

```sh
python3 scripts/replay_saved_quote.py "/path/to/orbit-cost-example.json" --shares 12
```

文件只保留原始份额对应的一个决策时点，另选的份额保存在本次输出的 `alternative` 中。若只核对原始成本，可省略 `--shares 12`。文件有效时，试算失败原因与原始结果分列。若原始成本无法复现则命令以非零状态退出。文件仅用于内部一致性核查，无法证明文件来源。即使有价，仍需另行核对完整规则和澄清。原始记录轮换后，已保存的文件仍可复算。未提前保存且已经淘汰的原始证据无法由汇总重建。文件含原盘口和规则，请只保存在本机。

## 启动本地持续扫描

在 macOS 或 Linux 上安装 Python 3.11 或更高版本，在项目根目录运行以下命令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[stream]'
python -m polyarb serve --watch
```

打开 [本机网页](http://127.0.0.1:8765)。发现页先看「首次取价」和「可计算成本」。点击组合了解为什么有价差却无法成交。运行详情里能看实际连接时长。「持仓」只显示模拟记录，「研究」可以核查规则和原始证据。「演示」使用明确标注的合成数据。

关掉网页仍会继续，关闭服务、电脑睡眠或关机会中断。再次运行相同命令会沿用原来的游标和去重记录。点击「暂停扫描」后暂停选择会保留，重启也需要在页面点「开始持续扫描」。默认关闭后台模型，可按[本机 Codex 配置](CODEX_SETUP_zh.md)启用。每轮采集和跟踪交替进行，不能保证每个组合每秒都有报价。

点击「今日发现」可以切换日期。先看新增事件组，再看首次取价中多少能计算成本、多少超过收益要求。每个日期只统计当日完成的后台轮次。点击「新事件」只显示本轮第一次覆盖事件组的代表组合。参见[新增事件与同步报价回放](ROUTES_zh.md)。

## 离线演示和单次检查

首次打开空目录时，可用以下命令查看教学示例。

```bash
python3 -m polyarb demo
python3 -m polyarb serve
```

同一目录只运行一个采集服务。先在网页暂停后台，再在项目目录使用命令行单次扫描或查看最近十轮统计。

```bash
python3 -m polyarb scan --paper
python3 -m polyarb discovery status
```

若希望检查无正收益时的真实行情模拟链路，显式运行：

```bash
python3 -m polyarb scan --paper --diagnostic
```

这会允许一次负收益诊断模拟，订单记录明确标识 diagnostic；不能把这笔成交解释为套利机会。保守和宽松假设分别记账，不共享资金或收益。

建议安装可选 WebSocket 支持。它可以缩短采样间隔，但不会覆盖原始时间戳或放松校验：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[stream]'
python -m polyarb scan --paper
python -m polyarb serve
```

没有第三方依赖时会使用官方 REST。环境存在 Python TLS 信任问题时，可使用已正常验证证书的系统 `curl`：

```bash
POLYARB_HTTP_TRANSPORT=curl python3 -m polyarb scan --paper
```

不要关闭证书验证。若 `curl` 也无法验证，应正确配置可信 CA 或系统信任链。

如果可选依赖的 PyPI 安装因本机 Python CA 配置失败，而系统 `curl` 已正常验证 TLS，可运行 `python3 scripts/bootstrap_stream.py`。它通过官方 PyPI 下载已验证版本，检查 SHA-256，并只安装到项目 `.venv`，不会关闭证书校验。

`config.json` 控制抓取规模、流动性、候选数、盘口预算、资金、敞口和调用上限。默认每轮 1,000 份目录合约加研究种子，200 条语义候选和 40 组盘口。它不是全市场扫描。可以创建小型覆盖配置，例如：

```json
{"max_markets": 3000, "topics": ["Bitcoin", "ceasefire"], "min_liquidity": "25", "max_book_pairs": 80}
```

```bash
python3 -m polyarb --config my-config.json scan --paper
```

扩大范围会增加时间和网络请求；不能通过放宽逻辑证明或时间校验制造收益。

模型接入使用项目 `.env`，先复制 `.env.example` 并填写 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`。凭证只放本机，不上传 GitHub。没有凭证仍可运行整个项目，但 AI 栏会显示“未接入 / 历史审核回放”。实时模型接口已实现；本次没有进行真实付费调用。模型支持只是待复核假设，不会自动解除交易规则门槛。

验证与证据：

```bash
python3 -m unittest discover -s tests -v
python3 -m polyarb replay-live
python3 -m polyarb history
python3 -m polyarb status
python3 -m polyarb export --out runtime/export.json
python3 -m polyarb stop
python3 -m polyarb stop --resume
```

`replay-live` 只重算已保存的真实快照，`demo` 使用合成盘口，两者均不是历史回测。`history` 会下载约 10 万根 Binance 原始一分钟 K 线并验证完整性；网络中断后可重用已缓存段落。公开证书不会被直接视为已验证的本地原始数据。

所有运行状态保存在 `runtime/`，原始压缩包保存在忽略的 `local/`。删除这些目录会丢失本地记录；不必为了升级代码删除它们。交付后的持续自检安排由 Codex 本机执行，不依赖别人的 GitHub 定时任务。

## 固定关系组的跨天研究

安装 streaming 依赖后，依次运行 `python -m polyarb forward prepare` 和 `python -m polyarb forward run --hours 72`；另开终端运行 `python -m polyarb forward status` 查看进度。网页“真实数据”模式也展示持续研究。电脑需要保持开机、联网，休眠和重启空档不会算作有效观测。规则、配置、截止时间固定；重新运行恢复原来的研究，不会悄悄延长截止时间。

当前选择 15 对 BTC 触价包含关系，属于同一个事件家族；审核基于完整规则和数值证明，不需要实时模型 Key。主口径同时检查最小份额与金额，仅份额口径只作敏感性分析，禁止进入模拟交易。详见 [持续研究说明](FORWARD_STUDY.md)。

## 页面与云端

页面默认显示真实研究总览：先看结论、主要受阻原因与累计观测时间。“监测中的关系”展示固定关系组，“扫描与审核档案”保留单次扫描，两者分别记账。界面中的“演示数据”需要主动切换。详见 [看板阅读指南](DASHBOARD_zh.md)。

本机休眠或关机会暂停采集。已提供带登录保护、持久磁盘和进程恢复的 [Render 云端部署方案](CLOUD_DEPLOYMENT.md)，但实际开通仍需要账号连接和费用预算；GitHub 上传完成不等于云端已运行。

新版的[跨事件实验与时间差回放](DISJOINT_zh.md)提供 1,200 个真实事件的对照结果、六次完整复核和两对可离线重算的卖盘。
