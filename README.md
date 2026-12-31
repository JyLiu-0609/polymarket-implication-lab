# Orbit · Implication Lab

Open **事件首次有价** on a populated observer and select four days ending on a retained Taipei date. The day panel traces each new group’s first price back to its ordered contracts. A handoff only fills in the Workbench. Three historical selectors keep all first requests and up to six revisits per round. In the [later sample](docs/acceptance/orbit-leg-repeat-2026-12-31.json), prioritizing recent successes produced 55 more priced revisits but lost nine day-distinct priced pairs. Live scheduling is unchanged. [Evidence boundaries and reproduction](STATUS.md).

[Replay four historical rounds offline](#private-replay) to check time alignment, fees and available sizes after rolling data expires. In the [four-round check](docs/acceptance/orbit-follow-archive-2026-12-27.md), all ten recovered prices came from six sports events.

Orbit looks for Polymarket contracts where one outcome implies another. It checks the rules, prices both legs against public asks and simulates sequential fills.

Under **补价回放 → 复算这轮过旧与不同步的原因**, expand **已同步仍未定价** to inspect both legs at the first synchronized rejection. The [five archived results](docs/acceptance/orbit-size-barriers-2026-12-26.json) separate empty asks, insufficient cash at shared depth and capital above the research cap. These figures describe the strict local order policy only.

In **补价回放**, replay the original feed clocks to compare two checks on the same saved intervals. Click a difference to inspect the original endpoint. This tests timing only. Recount the [anonymous records](docs/acceptance/orbit-between-ticks-2026-12-26.json) with `python3 scripts/replay_between_ticks.py --verify docs/acceptance/orbit-between-ticks-2026-12-26.json`. Each character represents one interval. A dash means excluded, a dot means neither passed, `=` means both, `+` means earlier only and `x` means periodic only.

On an observer with a local audit archive, choose **候选档案 → 来源 → 满队回放** to search even the directions left outside a saturated queue. Compare original settlement rules, open four counterexamples and transfer the ordered IDs to the Workbench. The [aggregate replay](docs/acceptance/orbit-admission-audit-2026-12-26.json) separates prior collector requests from earlier study membership. Rebuild locally with `python3 scripts/replay_admission.py --help`. Raw inputs stay private.

In **审核去重**, expand the market-pair breakdown. Filter to directions with no earlier request in the retained lookback and open the matching review. A first pair can belong to an existing event. [Four recorded rounds](docs/acceptance/orbit-prior-supply-2026-12-26.json) illustrate the difference between missing review capacity and missing price evidence.

In **补价回放**, open either group of unpriced pairs and select an individual check. Use **复算这轮过旧与不同步的原因** on a local observer to audit the original exchange and arrival clocks while the tapes are retained. Missing evidence stays unknown. `python3 scripts/replay_follow_diagnosis.py` reproduces the [assignment comparison](docs/acceptance/orbit-follow-diagnosis-2026-12-26.json) from anonymous historical data. Repeated checks can reuse the same depth.

In **候选档案 → 截止日核查**, search for one event or a market ID. Compare both rules, filter out directions with retained nominations and toggle distinct events first. The [equal-slot replay](docs/acceptance/orbit-deadline-windows-2026-12-26.json) measures review coverage only. A shorter historical gap still needs evidence. Open a pair in Workbench and use the rules-only action to keep the selected versions with the result. In [three public readings](docs/acceptance/orbit-deadline-handoff-2026-12-26.json), the compared fields matched but all three implications still required review.

In **双腿研究台 → 比较历次盘口**, compare consecutive saved REST visits to the same ordered pair. Inspect each leg, the requested size and the original decision. The observer reads up to 128 recent entries with a 24 MiB limit. [W1 and W2](docs/acceptance/orbit-repeat-books-2026-12-26.json) are separate historical samples. Matching asks at two instants cannot establish continuous liquidity.

Open **六领域选样对照** on the local observer to see where a [fixed six-tag sample](polyarb/resources/domain_outcomes.json) lost coverage. Filter by the directions each method gained or missed. Both source rules must match the original versions and read times to open a pair in Workbench.

In **市场目录 → 组合条件 · 跨事件核查**, search for an underlying market or clause. Inspect the two settlement rules and the zero-payout case. [Exploratory results](docs/acceptance/orbit-components-2026-12-26.json) distinguish different deadlines from new facts. Version comparison needs an earlier catalog and a saved rules-only study. It cannot certify the implication.

In **事件首次有价**, expand **新组里有哪些重复标的？** to inspect how many archived first requests concern the same assets or matchups. Click an asset to see the actual dates and ordered pairs. `python3 scripts/replay_price_paths.py` recounts the frozen, anonymous memberships. The original titles stay local. **审核去重 → 有取价记录** shows whether the original REST depth could satisfy both minimum cash requirements, even when a timing gate rejected the quote.

In **候选档案**, select **跨事件前置条件** to inspect [cross-event leads](docs/acceptance/orbit-prerequisites-2026-12-26.md), read the settlement caveats and open the ordered pair in the workbench. Preview a rolling collector with `python3 scripts/discover_prerequisites.py --collector "$COLLECTOR"`. This step never requests a quote.

Open **补价回放** on a local observer to [compare two four-check schedules](docs/acceptance/orbit-follow-windows-2026-12-26.md), inspect each recorded tick and check saved cost evidence. Run `python3 scripts/replay_follow_windows.py` for the anonymous comparison. A cost match alone cannot establish a valid implication.

In **补价回放**, open a matched cost and click **复算成本** to inspect both size limits. **保存单笔证据** saves the original decision locally. Run `python3 scripts/replay_saved_quote.py FILE.json --shares 12` from this checkout with the downloaded file. It checks the original cost before repricing the same historical asks. Keep these private files out of Git. Old snapshots can lack rule evidence even when costs match.

Use **目录与覆盖** to [check queue capacity and expired candidates](docs/acceptance/orbit-queue-coverage-2026-12-26.md). Run `python3 scripts/check_queue_capacity.py` for the anonymous coverage comparison.

Open **双腿研究台 → 研究历史 → 只看有报价的记录** to [replay a saved quote](docs/acceptance/orbit-archived-sizing-2026-12-26.md) at another quantity. Orbit recomputes the stored decision before showing the archived price. This action leaves the original history intact and requires no external requests.

Use **每日记录** on the local dashboard to inspect a day by sector, compare initial and recovered quotes, and review the six-slot historical revisit comparison. Open a blocked pair to check its original receipt and exchange clocks. Run `python3 scripts/replay_revisits.py` from this checkout to reproduce the [anonymous historical comparison](docs/acceptance/orbit-request-quality-2026-12-26.md).

**[Latest activity and gaps](docs/ACTIVITY.md)** · The local scanner records new event groups, priceable pairs and simulated fills. Public updates are frozen pending release review. The scheduled check is read-only. GitHub checks test the software. They do not collect live quotes.

[中文快速启动](docs/QUICKSTART_zh.md) · [Measured results](docs/RESULTS_zh.md) · [Acceptance record](docs/ACCEPTANCE.md) · [Five-minute demo](docs/DEMO.md) · [Research method](docs/METHOD.md) · [Forward study](docs/FORWARD_STUDY.md) · [Cloud deployment](docs/CLOUD_DEPLOYMENT.md) · [看板阅读指南](docs/DASHBOARD_zh.md)

This is research software, with real public market data and **paper trading only**. It contains no wallet integration, signing keys, or live-order endpoint. No executable positive-profit portfolio has been verified in the recorded samples. Unavailable or stale data is reported as a coverage limitation, never as proof that no opportunities exist.

![Orbit discovery with a real December 18 snapshot](docs/screenshots/orbit.png)

## Local engineering review

The current development branch contains [reliability and sampling experiments](docs/acceptance/ABC-checks.md). The first full-day measurement failed its acceptance criteria. A short successful connectivity test does not establish continuous availability. Run the offline checks below from the repository root with Python 3.11 or newer.

~~~sh
python -m unittest discover -s tests -q
python scripts/review_ir.py
python scripts/check_studies.py
~~~

The bundled anonymous development sample reproduces summary statistics and sampling assignments. Full market replay requires the retained private inputs. Neither experimental selection nor event-triggered repricing has been enabled in the production scanner.

## Start the local scanner

On macOS or Linux with Python 3.11 or newer, run these commands from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[stream]'
python -m polyarb serve --watch
```

Open [localhost:8765](http://127.0.0.1:8765). **发现** shows the latest snapshot. Select any pair for costs and rules, **持仓** for paper fills, or **研究** for the audit queue. Use **演示** for synthetic data. The server continues after the tab closes. Sleep, shutdown or quitting the server interrupts collection. Pause from the page to persist that choice across restarts.

## What has the scanner found?

### Four films missed by a version check

On December 22, an offline replay of 14 archived markets recovered **four previously unquoted film events**. The old score checker recognized only v2. The v1 rules describe the same fixed-time observation and missing-score policy within each film. Twenty threshold pairs reached the request planner across those four events. No books were requested. Profit and executable size remain unknown.

[Film audit and replay instructions in Chinese](docs/ROUTES_zh.md#电影评分合约漏检复查) · [Frozen v1 cases](data/movie_v1_cases.json)

### What did a second reading of the rules add?

On December 19, an offline review of the December 18 cohort found two specific-to-general implications under consistent binary settlement. Both share title terms. The original filter missed one, involving an Nvidia-specific impeachment article. Both reached the request planner in offline replay. Neither has a price or an estimated profit from this review.

A separate rule-text search found four leads with no common title keywords, three spanning input batches. None established an implication. These retrospective checks leave the original model results unchanged.

[Rule evidence and counterexamples in Chinese](docs/EVENT_SCOPES_zh.md) · [11 frozen markets](data/event_scopes.json) · [Rule comparison](docs/screenshots/rule-links.png)

### Did Codex find anything the existing filter missed?

On December 18, 2026, Codex read **1,200 distinct events** in four batches. It proposed six pairs with no shared title keywords that the existing retriever missed in both directions on the same catalog. Five failed a counterexample test. One needs more evidence. **None qualified for pricing.** The model saw unpaired titles with occasional rule fragments, then read each nominated pair's full rules in a separate session. The baseline retrieved eight other disjoint-title pairs. Neither arm exhaustively audited the 683,114 possible disjoint pairs.

[Experiment and limitations in Chinese](docs/DISJOINT_zh.md) · [Control and six reviews](data/disjoint_trial.json) · [Desktop](docs/screenshots/comparison.png) · [Mobile](docs/screenshots/comparison-mobile.png)

A separate [eight-round pricing replay](data/timing_trial.json) covered 436 pairs across 52 groups, including 412 sports totals. Allowing 2, 5 or 10 seconds between exchange timestamps yielded 32, 38 or 42 priceable pairs. Zero cleared the profit threshold. Only the two-second policy is used for paper decisions. The required margin is $0.01 per trade after fees and a research reserve of $0.02 per trade plus $0.005 per pair. The reserve has yet to be calibrated against fills.

### Earlier cross-domain search

The first live Codex search read **93 distinct events across 16 outcome categories** on December 18. It proposed three links. Two failed a counterexample test and one remained unresolved. None reached pricing. Two were absent from the existing pair queue at inspection. All three still shared title keywords. The next version lets Codex request missing prerequisites across domains and search local rules even when titles share no keywords. This follow-up step has offline tests only so far.

[Review the evidence](data/bridge_cases.json) · [Method and limits in Chinese](docs/BRIDGES_zh.md) · [Dashboard](docs/screenshots/bridge-report.png)

### Market coverage and quote recovery

After 13 rounds without a new event group, the scanner reached **24 new groups** in [six live rounds](data/route_trial.json) on December 18, 2026. Fourteen had a priceable pair, mostly stocks. **None cleared the profit threshold.** A shared driver can affect multiple groups. The 805-second sample includes 315 seconds of verified stream coverage.

In the five rounds with follow-up pricing, 32 of 295 requests initially had usable depth. Rechecking synchronized updates brought this to 63, with the same age and skew limits. Another 220 requests remained stale or asynchronous. [Results and limitations in Chinese](docs/ROUTES_zh.md) · [Daily dashboard](docs/screenshots/event-day.png) · [Recovery replay](data/stream_recovery.json)

### Earlier evidence

In [12 live rounds on December 18](data/sector_trial.json) the worker saw **9,663 new market IDs**, reached 52 new event groups and requested **1,344 previously unquoted pairs**. Of those, 110 were priceable, **zero** cleared the net profit threshold and no paper orders were sent. Elapsed time was 2,029.908 seconds including a long gap. The separate follow-up stream verified 566.777 seconds of coverage. No daily rate can be inferred.

The [earlier worker](data/orbit_ten_rounds.json) reached zero new pairs by round 10. The new worker requested 124, 119 and 109 first-time pairs in rounds 10–12. **None of these three rounds added an event group**. Sports totals account for 1,271 of the 1,344 new combinations. Different lines on one game share risk. Of 1,476 requests including revisits, 1,130 failed freshness and 180 failed synchronization.

[Daily view](docs/screenshots/daily-report.png) · [Mobile view](docs/screenshots/orbit-mobile.png) · [中文实测报告](docs/SECTORS_zh.md) · [Method and limits](docs/DISCOVERY_zh.md)

The default worker reads up to 1,000 rows along a saved liquidity cursor, samples 100 latest listings and refreshes selected contracts across pages. It checks up to 300 directions and requests up to 150 pairs. A pair counts once across directions and rule versions. Each version needs a new proof. Revisits get at most 12 unused slots after a 10-minute cooldown. The background worker also rotates two event categories per round. Its 60-second subscription can recover missing quotes from two books in the same session. An eligible positive signal must pass fresh rule, cost and risk checks before sequential paper execution. Standalone CLI follow-ups remain observational.

The worker uses no model by default. [Opt in to local Codex](docs/CODEX_SETUP_zh.md) for up to 24 slots per Taipei day. Opted-in discovery targets 1,200 new events per cohort and allows up to ten hypotheses per input batch, subject to the shared quota. The worker waits for new events and templates when the pool runs low. The [earlier paired-title search](data/event_rules.json) produced two supported hypotheses and one unresolved timing question. Advice cannot authorize pricing or execution. The [four saved model opinions](data/sector_cases.json) received three independent confirmations. One agreement still requires historical evidence.

```bash
# Read today's local background ledger and prospective review candidates.
python -m polyarb discovery daily
python -m polyarb discovery compare
python -m polyarb discovery links
python -m unittest discover -s tests -p test_scopes.py
python -m unittest discover -s tests -p test_film_scores.py
python -m polyarb discovery timing --rounds 8
# Legacy preview
python -m polyarb discovery bridges --preview
python -m polyarb discovery bridges
python -m unittest discover -s tests -p test_bridges.py
# Replay a recovered quote, a sports example and recount both studies.
python -m polyarb discovery replay --capture data/stream_recovery.json
python -m unittest discover -s tests -p test_event_search.py
python -m polyarb discovery replay --capture data/totals_capture.json
python -m unittest discover -s tests -p test_sectors.py
```

## Offline demo and CLI


Python 3.11+ on macOS or Linux. The basic application uses the standard library and the system TLS-verified `curl` as an optional certificate-store fallback. No account or API key is required.

```bash
python3 -m polyarb demo
python3 -m polyarb serve
```

With a fresh data directory, plain `serve` waits for the first scan. Use just one scanner per directory. Pause the web worker before running a standalone scan.

```bash
# One bounded real-data scan. Only positive quotes may enter paper execution.
python3 -m polyarb scan --paper

# Continuous, restartable research worker; Ctrl-C preserves SQLite state.
python3 -m polyarb run --paper

# Explicitly permit a NEGATIVE-edge diagnostic paper cycle if no positive quote exists.
python3 -m polyarb scan --paper --diagnostic

# Regression tests, status, emergency stop, and evidence export.
python3 -m unittest discover -s tests -v
python3 -m polyarb status
python3 -m polyarb stop
python3 -m polyarb stop --resume
python3 -m polyarb export --out runtime/export.json
python3 -m polyarb replay-live
python3 -m polyarb discovery status
python3 -m polyarb discovery queue --status unreviewed --limit 20
python3 -m polyarb discovery inspect --key QUEUE_KEY

# Verify the historical BTC 100k -> 90k extra observation interval.
python3 -m polyarb history
```

For official WebSocket snapshots, install the optional dependencies in a virtual environment and run the same commands there:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[stream]'
python -m polyarb scan --paper
```

`auto` transport uses full WebSocket snapshots when the optional library is available, otherwise REST. Both paths retain original exchange timestamps and enforce the same freshness limits. Reconnects start from full depth, and heartbeats never make an old book look fresh. `book_transport: "rest"` forces REST. HTTP retries, keyset pagination checkpoints, metadata caching and durable baseline/semantic rotations support recovery.

## Fixed 15-pair forward study

**Discovery is now the primary workflow.** Ordinary `scan` / `run` persist the public keyset cursor across rounds instead of repeatedly fetching the same top 1,000 markets. A bounded rolling pool, cumulative ID ledger and family-balanced, rule-versioned review queue expose novel coverage and unreviewed hypotheses; same-condition controls stay separate. Older pooled metadata is revalidated before pricing. General prose still needs independent review. With the stream dependencies installed, set `discovery_stream_seconds` to 1–180 in a CLI scan override to observe revalidated cross-market pairs after each scan. Default 0 disables this step. It has a separate clock and cannot generate orders. Subscriptions are rebuilt per scan. [Configuration, queue inspection and limits](docs/DISCOVERY_zh.md).

After installing `.[stream]`, run `python -m polyarb forward prepare`, then `python -m polyarb forward run --hours 72`. Inspect `python -m polyarb forward status` or the dashboard's real-data view. This uses one persistent reconciled stream, a frozen BTC relationship cohort, clarification checks, raw event tapes, separate primary/shares-only sensitivity results, and separate paper accounts. It requires an awake local machine. See [setup, assumptions and evidence inspection](docs/FORWARD_STUDY.md). No multi-day performance is claimed before that time has actually elapsed.

## Running without your laptop

A paid always-on cloud instance can run the collector and read-only dashboard independently of the laptop. The existing cloud package targets the separate fixed-cohort study. The repository includes a single-service Render blueprint, generated dashboard login, persistent storage and process supervision. **Cloud provisioning still requires a connected account and an approved budget; no hosted deployment is claimed yet.** See [deployment, cost estimate, restart verification and storage limits](docs/CLOUD_DEPLOYMENT.md).

The dashboard leads with the evidence-supported conclusion, explains blockers in Chinese and keeps raw rules/depth one level deeper. [How to read it](docs/DASHBOARD_zh.md).

## Earlier measurements

<details>
<summary>Earlier December studies and proof corrections</summary>

**December 18 update.** One cross-market pair passed depth, timing and pricing checks in a 40.405-second scan of 1,000 catalog rows. The December ETH 3,000 → 1,900 pair would cost $99.01386 including fees for 94.34 pairs, against a conditional $94.34 floor. It also exceeds the 20-share sequential exposure limit. No order was placed. The separate 90-second stream trial credited **zero** continuous seconds due to a sequence handling defect. The Orbit trial above verified the fix on a new sample. [Evidence](docs/DISCOVERY_zh.md) · [Scan and coverage](data/discovery_checkin_20261218.json).

Reproduce the frozen cross-market cost calculation locally with `python3 -m polyarb discovery replay --capture data/eth_cross_capture_20261218.json`. Only the best asks were needed within the $100 budget.

**December 16 discovery update.** A 48.951-second scan added 856 market IDs (8,968 seen cumulatively). A separate audit of 41 contracts found 159 valid implication directions across five related threshold ladders. Only 30 cross-market pairs reached pricing in this scan. **Zero passed** — 25 failed freshness, three failed synchronization and two lacked a feasible order size. Four valid same-condition controls had no positive size. No paper orders. [Evidence and limitations](docs/DISCOVERY_zh.md) · [Frozen scan summary](data/discovery_checkin_20261216.json).

**Completed first forward study:** the December 6–9, 2026 fixed 72-hour calendar window recorded 13,005 ticks / 195,075 checks for 15 implications in one dependent BTC family. Heartbeat-audited connection sampling was **31.2455 hours (43.40%)**, not uninterrupted 72-hour coverage. There were **zero primary-valid quotes, zero qualifying positive quotes and zero paper fills**; paired-fill rate is not estimable with zero attempts. Among 11,297 calculable shares-only sensitivity observations, one had a +$0.0047 fee-adjusted cash edge before reserve; the best remained **−$0.0403 per 5 pairs after reserve**, failed primary cash minimums and could not generate a plan. Reserve is retained capital, not a realized expense. [Final report and next experiments](docs/FORWARD_FINAL_zh.md) · [Frozen final statistics](data/forward_final_summary.json). The original horizon is closed and will not be extended; no cloud resources were provisioned.

**Broader discovery, December 11:** five bounded public-data scans ran for **241.788 active seconds**, continuing through the catalog to **4,878 distinct market IDs**. The rule-versioned directed cross-market queue contains **12,042 hypotheses** across 849 retrieval groups; 1,403 received deterministic prechecks, 36 were proven, 1,366 await general-rule/model review, one needs historical evidence and 10,639 remain unselected. Groups are scheduling buckets, not independent alpha samples. Of 300 depth checks, 59 valid quotes were all same-condition controls; **zero qualifying positive quotes** were found. Live model calls and paper attempts were zero. General semantic review and dynamic stream admission remain incomplete. [Discovery workflow and measured limits](docs/DISCOVERY_zh.md) · [Frozen statistics](data/broad_discovery_summary.json). Run `python3 -m polyarb discovery replay` to reproduce a saved real control quote offline.

**Proof correction, December 13:** a generic sports-rule template incorrectly certified different teams as duplicate events. The apparent positive quote from December 12 is withdrawn, not profit. Duplicate checks now require matching nonempty questions and full resolution parameters. `python3 -m polyarb discovery recheck` archives and withdraws outdated duplicate certificates; historical run/quote displays independently recheck these certificates without rewriting source records. BTC/ETH threshold templates remain separate. [Incident and current evidence](docs/PROOF_CORRECTION_zh.md).

</details>


Seven bounded real-data rounds ran for **392.362 seconds** of active scanning: **1,167 distinct catalog IDs**, **280 pair checks**, and **40 valid control-strategy observations**, with **zero positive quotes**. No cross-market pair passed the complete depth/size checks. Three explicitly negative-edge diagnostic paper plans exercised execution; one failed to fill its second leg. Real-data realized P&L is **$0**. See the [measured results](docs/RESULTS_zh.md) for coverage and failed checks.

If this host's Python cannot validate PyPI with its CA bundle, repair the trusted CA configuration or run `python3 scripts/bootstrap_stream.py`. That optional helper uses the system's TLS-verified `curl`, pinned official PyPI wheels, SHA-256 verification, and a project-local environment; it never disables TLS verification.

## What is being tested?

If **A implies B**, buy equal quantities of **NO(A) + YES(B)**. For normal binary settlement, the admissible states pay:

| A | B | Payment per pair |
|---|---|---:|
| No | No | $1 |
| No | Yes | $2 |
| Yes | Yes | $1 |
| Yes | No | $0 — must be ruled out |

The $1 floor requires a correct relationship and fully paired positions. It does not guarantee atomic fills or consistent exceptional/oracle resolution. Statistical correlation and information lag do not receive this floor. Same-condition YES+NO is the control strategy. Automatic checks cover grounded duplicates, selected annual BTC/ETH thresholds, December 2026 Binance one-minute High templates for BTC, ETH, SOL and XRP, and the 2026 BLS CPI ladder. Other prose needs independent review.

Observation windows need **containment**, not equality. A high threshold observed inside the low threshold's window implies the low threshold. Extra past intervals require complete, original-exchange history. Extra future intervals cannot be certified with historical data.

The delivery verification retrieved **106,365 contiguous Binance BTC/USDT one-minute candles** for the extra interval in the historical 100k/90k case. Maximum high: **97,924.49**, below 100,000. The old start-date-only rejection is therefore corrected to a conditional proof under the frozen rules and known history. See the [certificate](data/btc_history_certificate.json); the command re-downloads and rehashes raw chunks before they can authorize a local proof. The published certificate alone is not treated as locally verified raw data.

## Costs and execution

All money calculations use `Decimal`. A quote sweeps **asks**, charges each leg's own explicit market fee schedule, checks identity/tick/share precision, market state, minimum size, request latency, book age and cross-leg skew, then applies a configurable buffer. Unknown fee schedules are blocked. Category labels and metadata probability prices never supply executable costs.

Standalone scan defaults include up to 1,000 catalog rows per round plus explicit seeds, continuing from the last cursor; 10,000 retained markets; 300 cross-market review slots and 100 control reviews with up to two spare book slots for controls, 60 total book-pair checks, 30-second book age; 2-second skew; 5-second request latency; $100 per trade; 20-share sequential exposure cap. Filters, retention, protocol versions, liquidity, size, scan frequency and model-call limits are configurable in `config.json`; use `--config overrides.json` **before** the subcommand. Negative-risk and non-YES/NO markets are counted but excluded from the current strategy.

Current official order documentation defines the CLOB minimum in shares, while Gamma documentation describes its minimum in cash. The engine conservatively checks **both**. This can exclude otherwise valid small trades; it is an explicit research limitation. Fees are rounded upward per displayed price level; counterpart-level rounding is not reproduced. Buffers are reserved separately from spent cash. Deadlines are metadata, not guaranteed redemption dates; no annualized-return claim is made.

Conservative and lenient paper accounts consume 50% and 100% of newly sampled visible depth respectively, at the original plan's limits. They observe separate first- and second-leg samples, cancel IOC remainders, retain unhedged exposure, prevent duplicate plans and reuse of the same consumed book state, and revalue open positions using bid depth. Missing fresh marks become unknown. Pending payout, bid valuation and realized P&L are separate fields. Only the synthetic demo uses a synthetic settlement; real-market paper holdings remain pending.

## AI review

**Use your existing local Codex sign-in:** set `LLM_PROVIDER=codex_cli` and `LLM_MODEL=gpt-6.2-sol` in the ignored `.env`, then run `python3 -m polyarb model status`. The official CLI must be installed and signed in with your own ChatGPT account. No API key or Base URL is used in this mode; it consumes Codex plan usage. Use `python3 -m polyarb discovery review --key QUEUE_KEY` to review a saved hypothesis. Calls are isolated with tools disabled; schema/evidence checks, provider/rule-versioned cache and human-confirmation requirements still apply. CLI mode has call/time/byte bounds, **not a hard inference-token cap**. [Local setup and limitations](docs/CODEX_SETUP_zh.md).

The local integration has completed real saved-rule reviews of both SPX 9,300/8,600 directions and a zero-additional-call cache replay. Four diagnostic calls include two rechecks after correcting the old “independent” taxonomy to “not implied.” A supported model verdict still requires independent confirmation and has not produced an executable trade. [Dated model evidence](data/codex_review_examples.json).

Copy `.env.example` to `.env` and configure an OpenAI-compatible Chat Completions endpoint. Existing `OPENAI_API_KEY`, `OPENAI_BASE_URL`, and `OPENAI_MODEL` variables are also supported. For an unauthenticated local server, explicitly set `LLM_ALLOW_NO_KEY=true`.

```dotenv
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=your-model-id
LLM_API_KEY=your-key
```

Structured results include direction, exact rule evidence, assumptions, a counterexample attempt and open questions. Cache keys include both rule hashes, provider, model and prompt version; changed rules invalidate reuse. The per-scan call/output caps are in configuration. Model-only support **does not** become a deterministic execution certificate. Without credentials the interface clearly reports replay-only status and retains the seven historical reviews. The delivery run had no live AI credential; transport/schema/cache behavior was tested with a fake transport, not a paid model invocation.

## Evidence and maintenance

`runtime/` contains private SQLite/WAL state, immutable book snapshots, rule versions, events, plans, paper accounts and raw historical chunks; it is ignored by Git. Keep it across worker restarts. `data/` contains a small, labeled public reproduction bundle; original archives and bulk data remain local. [Architecture and research boundaries](docs/METHOD.md) explain the trust model, counterexamples, source/version changes and what the AFT paper does and does not establish for this project.

The dashboard has candidate filters, full-rule disclosures, size/depth curves, rejected cases, scenario accounts, a traceable timeline, and JSON export. The ordinary server binds to localhost and checks action headers/origin. The optional hosted supervisor requires a password, serves a read-only dashboard behind the provider HTTPS proxy and keeps cloud activation separate from code upload.

MIT applies to original project code. Third-party rules, prices, documentation and research retain their owners' rights; see [sources and data conditions](docs/SOURCES.md). This repository is not affiliated with Polymarket or Binance.

### Orbit manual research

Choose **美股 · 指定日与周线** in the candidate source menu. Compare the two original rules, the start-time difference, and the payout if the two closing prices diverge. The retained sample added three leads and zero new ticker/date groups. Calendar, corporate actions and clarifications remain open. Transferring the IDs to the workbench makes no automatic quote request.

In **双腿研究台 → 比较历次盘口**, inspect timing refusals by wait evidence and open a specific record. The frame comparison is opt-in. For timeouts, Orbit can replay locally received updates and separate heartbeats from changes in depth. Older records can have leg summaries or no leg details. Missing messages cannot establish exchange inactivity. Timing failures remain unpriced.

Use the [unified local workspace](docs/acceptance/orbit-unified-workspace-2026-12-26.md) to open existing catalog and Workbench history alongside fresh public rule and quote checks.


To replay the original W1 and W2 public-market samples, use a **local** archive containing both pinned cohorts. The samples are excluded from Git. Choose a private preview directory without a Workbench database. Preparation is optional and refuses an existing history. It imports the two verified cohorts only, including rejected attempts.

```sh
python scripts/replay_repeat_books.py "$ARCHIVE" --clock-audit
python scripts/replay_repeat_books.py "$ARCHIVE" --prepare-history "$PREVIEW"
python -m polyarb --data-dir "$PREVIEW" serve --observe-dir "$COLLECTOR" --read-only --workbench --port 8793
```

Open **双腿研究台 → 比较历次盘口** and choose **后来有价**. For the NVIDIA pair, open the later record and try 15.62 and 15.63 shares in **用当时的卖盘试算**. This reuses the historical asks without requesting fresh prices. To verify a preview containing just these cohorts, run `python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8793 --heldout-history` in another terminal. [Results and limitations](STATUS.md).

Use an existing public-market collector data directory and a distinct local dashboard directory.

```sh
python -m polyarb --data-dir local/orbit-workbench serve \
  --observe-dir runtime/broad-discovery-20261211 --port 8768 --workbench
```

Open [Orbit](http://127.0.0.1:8768/?mode=live), choose **双腿研究台**, and enter market IDs A and B and paired shares. The test refreshes the rules, clarifications and both public buy-side books. Enter the same market ID twice for the complementary-outcome control. The market and candidate explorers can populate the workbench when their local catalog index is present. Recent tests and their raw evidence are stored in the dashboard directory and are accessible after a page reload. The dashboard directory must be separate from the collector's data. The observer has no live or paper order submission.

In the workbench, choose each market from the local catalog by title or ID. The first leg and share quantity are preserved when you search for the second. The catalog displays archived rules. The workbench refreshes the rules and quotes before a live study.

Run one incremental verification pass over a separate catalog with no new book requests:

```sh
python scripts/refresh_market_catalog.py --source runtime/broad-discovery-20261211 \
  --out local/orbit-workbench --sync --verified-frontier
```

The frontier uses current catalog entries, a bounded rule-check budget and prior quoted event records. It retains one rule-proved representative per newly archived event family and lists it under the offline nominations. The workbench can then attempt current pricing. The command does not guarantee fresh coverage of the full Polymarket universe.

Add `--include-retained` to search the existing catalog retention window. Previously verified patterns from an old observation need a metadata refresh. Other identical-rule threshold matches are saved as unreviewed nominations. Neither state authorizes a quote until the live workbench checks current rules.

The Workbench's optional synchronized retake waits up to eight seconds for a public depth signal when the first fresh-buy-book check fails on age or skew. On a signal it asks for one new REST batch, validates it using the same criteria and saves both attempts. Enable it only for a deliberate research check. Install `.[stream]` for this optional action.

## Private replay

Use the source checkout. Set `COLLECTOR` to an existing local discovery directory and `BOUNDARY` to the preceding publication time in ISO UTC. Save the first four completed rounds after it **before** their frames expire. Use a private directory outside the collector. No scan is started.

```sh
mkdir -p local
python3 scripts/archive_follow.py freeze --collector "$COLLECTOR" --after "$BOUNDARY" local/orbit-follow-study.json.gz
# Store the returned sha256 separately as PIN. Replay needs no database.
python3 scripts/archive_follow.py replay local/orbit-follow-study.json.gz --sha256 "$PIN" --html local/orbit-follow-study.html
python3 scripts/check_follow_reader.py local/orbit-follow-study.json.gz --sha256 "$PIN"
```

Open the HTML locally. Search by market or event, filter by topic and follow outcome, then expand a pair. Green ticks show the recomputed cost and five alternative quantities. The last command needs Chrome. Files are private and never overwritten. The capture requires a retained boundary and four distinct slots. Exit 2 preserves missing slots, 1 means the operation failed. A complete replay only covers the tracked age and skew cohort. Initial prices and eligibility for real trading remain unverified.
