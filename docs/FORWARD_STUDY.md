# Fixed-cohort forward study

This study measures public-data availability and paper execution **from now onward**. It is not a historical backtest, a hosted service, or evidence of stable profit. No signing credentials or real orders are used.

The first fixed study ended on December 9, 2026 at its original horizon. Its 195,075 pair checks include 31.2455 heartbeat-audited connected sampling hours within the 72-hour calendar window; no primary-valid quote or paper fill occurred. See the [final report, cost example and research priorities](FORWARD_FINAL_zh.md) and [frozen statistics](../data/forward_final_summary.json). The commands below describe starting a study; they do not resume or extend an expired horizon. Preserve the original directory and use a separate name for a justified follow-up.

## Start and inspect

Install the optional streaming dependencies first (`python -m pip install -e '.[stream]'`). Run commands from the repository root, using the same virtual environment throughout:

```bash
python -m polyarb forward prepare --pairs 15
python -m polyarb forward run --hours 72 --interval 10
# In another terminal:
python -m polyarb forward status
python -m polyarb serve
python -m polyarb forward stop
```

The dashboard's **真实数据** mode shows the forward-study heartbeat, counts, time coverage, per-pair results and paper accounts. The ordinary scan remains a separate experiment. The forward directory defaults to `runtime/forward/`, with fresh, separate scenario accounts. Use `--data-dir runtime/another-study` **before** `forward` for an independent study; its files go under that directory's `forward/` subdirectory.

For an individual pair ID from `status` or `cohort.json`:

```bash
python -m polyarb forward inspect --pair PAIR_ID --tick TICK_NUMBER
```

Omit `--tick` for the latest observation. Inspection reconstructs full order depth from the original gzip event tape and its REST constraint snapshot. The frozen rule review, decision-time fee metadata, tape references, exchange timestamps and local receipts remain inspectable. Raw events, SQLite and runtime logs are local and ignored by Git.

Keep the terminal/process and machine running, with network access. `nohup .venv/bin/python -m polyarb forward run --hours 72 --interval 10 > runtime/forward-worker.log 2>&1 &` is an optional local background launch. Laptop sleep, shutdown, lost network and process exit interrupt observation. This does not install a system service or prevent sleep. Run the same command to resume; the original end time, cohort, interval, configuration and paper setting stay frozen. A completed horizon needs a new study directory. `forward stop` requests collector shutdown; `polyarb stop` controls the separate ordinary scanner. To disable paper execution from the outset, use `forward run --observe-only`.

## Published short validation

`python -m polyarb forward replay` recalculates the frozen public capture offline. Public `data/forward_cohort.json`, `forward_validation_summary.json` and `forward_validation_capture.json` contain rule reviews, all 38 tick counts and a reconstructed two-leg book example. The validation sampled December 6, 2026, 12:09:35–12:12:49 Asia/Taipei: 194.147 seconds between first/last tick, 175.455 connected sampled seconds, 38 ticks × 15 pairs = 570 checks, 242 WebSocket frames, no reconnects, no primary-valid quotes, no positive sensitivity observations and no paper fills. Blockers: 345 stale, 83 asynchronous, 127 cash-minimum/size/budget infeasible, and 15 initial-full-book waits. The local process was later resumed from an approximately 15-minute interruption and stopped after its original horizon; that gap is not counted as coverage. This validation is not several days of performance.

## Cohort and reviews

The initial cohort contains 15 directed cross-market implications across 11 BTC touch contracts, thresholds $100k–$200k by December 31, 2026. These are **one event family**, with overlapping legs and highly dependent observations. Fifteen implications are not fifteen independent alpha samples.

Selection is fixed before inspecting prices: recognized complete Binance BTC/USDT one-minute final-high rules, interval containment, normal binary resolution, currently tradable, then smallest threshold distance and increasing lower threshold. Ten adjacent implications and five next-nearest implications result. Every supported and rejected direction is saved in `cohort.json` with full rules, rule hashes, counterexample attempt and assumptions. This is a deterministic/template review, **not a new live LLM review**. Live AI is not required for these numerical proofs. Other event families remain future research.

Gamma's official clarification endpoint is paginated for each market. Nonempty clarifications require separate review before cohort admission. Each refresh rechecks rules and clarifications; changed hashes block affected relations. A changed token mapping blocks refresh. Metadata/constraints are refreshed every 300 seconds and expire after 600 seconds. Endpoint failure is shown with its actual time. On this host, repeated TLS/HTTP transport interruptions were diagnosed with a successful verified HTTP/1.1 request; the native curl fallback now explicitly uses HTTP/1.1, preserving TLS verification. `POLYARB_HTTP_TRANSPORT=curl` selects that existing fallback directly. The API may lag external changes; this is still a conditional rule proof.

## Streaming, evidence and timing

A persistent official public WebSocket receives full books and absolute-size deltas. Text PING every ten seconds checks connection health. Reconnect, out-of-order depth, missing initial depth, tick change and resolution events invalidate the cache and require fresh full snapshots. Each raw frame is flushed and fsynced to hourly gzip JSONL before it can support an observation. Zero-size deltas remove levels; heartbeat/trade events do not refresh depth timestamps.

A push has no measurable request/response RTT. Records explicitly mark `request_latency_measured=false`; exchange and local receipt times are retained. The ordinary 30-second depth-age, 2-second cross-leg skew and price/minimum checks still apply. A quiet but unchanged book can fail these conservative freshness rules; a live connection does not certify a current executable quote. No timestamps are advanced to manufacture coverage.

Sampling defaults to ten seconds. Coverage requires adjacent ticks in the same process and connection, within twice the configured interval, with a stream message/PONG no older than 35 wall-clock seconds at both endpoints. The main process being alive or the last transport state saying connected is insufficient. Restart/sleep gaps and between-sample reconnects are excluded. This is conservatively credited connection sampling, **not continuous executable coverage**; valid observations are counted separately. Positive episodes mean consecutive positive samples, not independent opportunities. A sub-interval opportunity may be missed. Raw tape defaults to approximately 512 MiB and the entire study to approximately 1 GiB; reaching a cap stops the worker with a recorded reason. Bounds are checked per frame/tick and can overshoot by that unit. The report retains the last error and latest successful sample.

## Minimum size: evidence and unresolved acceptance

As checked December 6, 2026:

- Official [Place Orders](https://docs.polymarket.com/trading/place-orders.md) defines CLOB `min_order_size` as a **share** quantity and specifies share precision of two decimals. Order-price grids and rounded order amounts are separate constraints.
- Official [Market Details](https://docs.polymarket.com/market-data/market-details.md) describes Gamma `orderMinSize` as **USDC notional**. The same numeric value in the two APIs is not proof that their units or enforcement are identical.
- The official Python SDK [limit-order builder at commit 8b4d012](https://github.com/Polymarket/py-sdk/blob/8b4d0129ef7edaa466f29eb1ce6d1dcabd50d73b/src/polymarket/_internal/actions/orders/limit.py) rounds share/amount units but does not demonstrate server acceptance of a cash-below-minimum order. We did not send funded orders to test acceptance.

The primary calculation and paper accounts continue enforcing **both share and cash constraints**. A separately labeled shares-only sensitivity uses identical timing, depth, budget, fees and buffers, relaxing only the cash minimum. Its positives are counted separately and cannot generate a paper plan. This quantifies potential over-filtering without treating unresolved venue acceptance as executable profit. Minimum-order acceptance is only partly resolved; current server rejection behavior remains unverified.

## Paper outcomes

Only positive **primary** quotes may generate plans. Rules/clarifications are independently re-read before planning. After the configured delay, each leg uses a separate newly captured stream state; it may be unchanged, partial, empty or stale. Original limits remain fixed. Two scenarios use 50% and 100% of visible depth in independent hypothetical accounts. Idempotency, consumed-depth protection, $100 budget, 20-share sequential/portfolio exposure caps and reserved buffers remain enforced. Repeated quotes are not repeated fills against the same depth.

Funds spent, paired shares, single-leg exposure, pending conditional payout, bid-depth marks and realized profit are separate. Marks retain their actual timestamp if refresh fails. There is currently no real-resolution ingestion or automated hedge/recovery; unhedged exposure blocks subsequent plans at the cap. No positive quote means no fabricated paper fills. Several days of elapsed data are required before reporting several-day results.

## December 8 heartbeat/coverage correction

After laptop suspension, the sampler could briefly resume before the stream reader received another heartbeat; the old `connected` string could then survive with an expired wall-clock timestamp. Pricing's 30-second age checks already blocked those books. A second wall-clock watchdog now aborts a stale reader socket and forces a full resnapshot; snapshots and paper plans cannot consume a connection with expired liveness. Neither PONG nor reconnect advances a book's original exchange/receipt timestamps.

The report replays immutable tick records with the same stricter heartbeat/connection rule. `observed_sampling_seconds` uses that audit; `legacy_connected_sampling_seconds` and `coverage_audit` preserve the former credit and the exclusion breakdown. Original SQLite ticks and older dated public snapshots are not rewritten. A credited interval is capped at its original value, so the audit can only reduce historical coverage. Current UI labels expose expired heartbeats and the deducted time. See `data/forward_checkin_20261208.json` for a real excluded-interval example.
