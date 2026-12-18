# 直接使用本机 Codex 审核规则

项目支持两种独立接入：普通兼容 HTTP API，以及本机官方 Codex CLI。后者通过 `codex exec` 复用你自己的 ChatGPT 登录，不要求提供 API Key 或 Base URL。官方说明见 [非交互调用及认证](https://learn.chatgpt.com/docs/non-interactive-mode#authenticate-in-automation)。它消耗 Codex 计划额度，不是无限免费 API。

## 本机配置

确认 `codex --version` 可用。在自己的终端运行 `codex login` 完成登录；已登录的电脑无需重复登录。然后在项目根目录的本地 `.env` 写入：

```dotenv
LLM_PROVIDER=codex_cli
LLM_MODEL=gpt-6.2-sol
```

这两项不是秘密。Codex 管理自己的认证和刷新；项目不会读取或导出登录令牌。`.env` 及本地日志已被 Git 忽略。不要将任何登录缓存、API Key 或本机账户资料放进公开仓库。

```bash
python3 -m polyarb model status
python3 -m polyarb discovery queue --status needs_review --limit 20
python3 -m polyarb discovery review --key QUEUE_KEY
```

`configured: true` 表示客户端可用并检测到 ChatGPT 登录；`mode: configured_review_succeeded` 和最近成功时间表示当前模型/审核版本已实际完成过审核。仅登录不代表已经测试过模型。重启网页服务器后，市场发现页会显示当前连接及最近成功审核，原扫描记录中的模型调用数保持其历史值。

12 月 11 日广域实验在独立目录。核查该批候选时把 `--data-dir runtime/broad-discovery-20261211` 放在子命令前。使用 `CODEX_BIN` 可以指定不在 PATH 中的官方客户端路径。

如果你希望使用普通 API，则保留 `LLM_PROVIDER=openai_compatible`，按 [OpenAI quickstart](https://developers.openai.com/api/docs/quickstart)创建项目 API Key，再填写 `.env.example` 中的端点、兼容模型和密钥。这是另一种认证方式，当前本机 Codex 模式不需要它。

## 可选的每日自动筛选

本机登录可用后，按需在同一份 `.env` 增加 `POLYARB_CODEX_DAILY=24` 并重启 `serve --watch`。默认 0，可设置 1 到 24。24 是本项目的防误用上限，实际可用量以个人账户为准。只有本机 Codex 模式允许该后台任务。按台北自然日和数据库计数，预先原子占用名额，缓存命中、中断和失败也占名额。错误会停止当天后续调用。关闭扫描或紧急停止后不再安排新请求。CLI 手动调用使用另一个预算，避免重复启动。

开启后台模型配额后默认使用[无共同关键词对照实验](DISJOINT_zh.md)。每组目标为 1,200 个未见事件，按输入长度分批，每批提名 0 到 10 对，额外线索优先复核。全组每个台北日最多启动六次，组间至少两小时，每轮只安排一个任务。名额由初筛和复核共用。运行 `python -m polyarb discovery compare` 查看最近一组。`comparison_events` 设为 0 启用[旧版跨领域搜索](BRIDGES_zh.md)，`cross_discovery` 设为 false 回到相似标题配对。

12 月 18 日先后完成了旧版 93 个事件和新版 1,200 个事件的真实实验。新版用 4 次初筛和 6 次完整复核找到 6 对额外线索，没有通过独立证明的组合。仍缺完整自然日观测。

## 调用边界

- 每次请求在独立临时目录运行，使用只读沙箱、临时会话和 JSON Schema；禁用 shell、插件、Apps、记忆、搜索和子代理，忽略用户自定义客户端配置。发现意外工具事件就拒绝该结果。
- 原始规则通过标准输入传入，避免命令插值；不会提供钱包或 API Key。超长完整规则直接阻塞，不截断后冒充完整审核。
- 手动扫描调用次数沿用 `model_call_limit`，默认每轮最多四次。默认规则输入限 30,000 字符、单次最长 120 秒、结构化结果限 32 KiB；Codex 客户端自身的上下文开销也会计入额度。**CLI 未提供本适配器可强制设置的推理 token 上限**，因此 HTTP 路径的 `model_max_output_tokens` 不在 CLI 模式中伪装成硬上限。状态与实际 usage 如实展示。
- 缓存绑定方向、规则版本、模型、提供方和提示版本。重复审核命中缓存时模型调用数为零；规则或审核合同改变则重新审核。旧审核记录保留，不被当成新调用。
- 输出必须引用原规则中的真实文本，并区分 `implies`、`not_implied`、`unknown`。“不蕴含”不能叫作统计独立。支持、拒绝与未知必须与上述字段一致。
- 即使模型支持，也只进入 `needs_human_review`，不能生成交易计划。历史区间、交易时段、来源优先级和结算例外仍需要独立核实。

这是一种本机接入，不会使电脑关机后仍继续工作，也没有部署到云端。云端长期运行的认证、配额和费用仍需独立配置；不复制本机登录资料到公开 CI 或云服务。

## 已实际验证的结果

2026-12-11 已用本机官方 CLI 的 ChatGPT 登录完成真实审核。最终 `semantic-audit-v3` 对保存的 SPX 9,300→8,600 给出有前提的支持，对反方向给出“最高只到 8,600”的反例；该反例中 NO(A)＋YES(B) 支付为 0。支持方向仍是 `needs_human_review`，交易时段、额外观察区间和来源回退等假设尚须独立核实，没有执行授权或新报价。

最初两次调用暴露了旧 schema 用 `independent` 表示“不蕴含”的含混，已将字段改为 `not_implied` 并复核两个方向。诊断共四次实际 Codex 调用；最终版本重复审核缓存命中，额外调用为零。实际 usage 和两个最终审核结果见 [最小公开记录](../data/codex_review_examples.json)。五轮广域扫描此前的零模型调用计数保持原样；没有真实资金或云端部署。
