# Delivery acceptance record

Delivery date: **2026-12-06, Asia/Taipei**. Real-data captures retain their UTC timestamps. Code is public-data research and paper trading only.

## Prototype audit

**Verified.** Found the Semantic v0.1 archive and Polymarket v0.2/v0.3/v0.4 archives; v0.7 was not found. Read v0.1 implementation, README, rule reviews and full source markets, and inspected the v0.4 broad/background design. The v0.1 artifacts contain 2,086 markets, 500 retrieval candidates and seven reviews. A new modular implementation retains the useful evidence/Decimal principles and selected supplied cases. Original bulk archives remain ignored; provenance hashes are public.

## Logic and research checks

**Verified within the stated templates.** Direction, interval containment, unequal starts, past no-hit evidence, history gaps, known-at time, source/metric differences, strict thresholds, instant/close/average distinction, rule-hash invalidation, explicit duplicate-rule guards and all four payment states are exercised. The original-exchange BTC interval was retrieved in 107 cached chunks, with 106,365 contiguous one-minute candles and a 97,924.49 maximum. The no-hit proof corrects the old blanket rejection. Ceasefire forward counterexamples and reverse uncertainty are documented rather than conflated. General natural-language interpretation is not certified by these tests.

## Official data and continuous worker

**Verified with a bounded sample.** Seven normal-entry real scans; 392.362 seconds of active scan time, 1,167 distinct catalog IDs across overlapping rounds, 280 pair checks and 40 valid same-condition quotes. No positive quote and no fully validated cross-market quote. Keyset paging, metadata TTL, interrupted cursor preservation, baseline/semantic rotation, retries and official REST/market WebSocket acquisition are implemented. A three-round continuous worker and two further normal rounds ran. Current schemas map both protocol versions; actual v2 trading was not attempted. Last successful capture times and blocked scope are retained.

## Prices, fees and risk

**Verified with financial regressions.** Ask-side sorting and multi-level sweeps, supported per-market fees, fee rounding, minimum cash/share checks, price/share precision, budgets, stale/future/non-finite timestamps, request latency, skew, partial fills, IOC remainders, cash reservations, peak sequential plus existing exposure, emergency stop, duplicate-plan protection and consumed-book protection. The minimum-size cash/share discrepancy remains conservatively handled and explicitly disclosed; no live order was submitted to infer undocumented behavior.

## Real-data paper loop

**Verified.** Three explicit negative-edge diagnostic plans, each replayed in two independent fill-assumption accounts. Two completed paired buys; one acquired the first leg and filled none of the second. It retains 20 shares of exposure and a zero payment floor for that unmatched position. Real-data realized P&L remains $0, with open positions pending resolution; some latest marks are unknown because their books are stale. The published example includes execution snapshots and the partial-fill trace. No actual funding, signed order, or real fill occurred.

## Fixed replay and interface functionality

**Verified functionally.** Fresh offline `demo` ran twice and retained exactly two idempotent paper scenario records. The lenient synthetic settlement produces $1.905 realized synthetic P&L; conservative execution leaves 10 unpaired shares. Three saved real-market snapshots reproduce their exact quoted costs through `replay-live`. Normal localhost server checks passed for state, complete evidence, exact 20-share calculator, execution-snapshot lookup, JSON export, static assets and cross-origin mutation rejection. Demo mode does not call a live model even if credentials are configured.

## Visual review

**Partially verified.** The first interface was opened in the in-app browser, its portfolio view was visually inspected, and the calculator interaction exposed a snapshot-ID reload bug which was fixed and retested through the normal API. The user requested a more futuristic, simple design; the final implementation uses the Sites skill's local design guidance, a restrained dark palette, mint/blue accents, clearer data hierarchy and responsive layouts. The final browser reload/visual inspection encountered two automatic origin-approval review timeouts. Those were timeouts, not an unsafe-action determination. No alternate browser-control path was used to bypass the gate. Final screenshot/desktop-and-narrow visual verification is therefore outstanding. The compact interface walkthrough is in DEMO.md; no fabricated screenshot is shipped.

## AI connection

**Implementation verified; live credential dependency remains.** Configurable OpenAI-compatible calls, structured output validation, exact rule-quote checking, provider/model/prompt/rule-version cache keys, call/output caps and explicit connection status are implemented. A fake transport exercised the real request/schema/cache flow and invalidation. Seven archived reviews replay under matching rule versions. No usable model API credential existed in the environment; live model calls were zero, and AI's incremental research value is not measured.

## Tests, installation and release checks

**Passed locally.** 42 `unittest` regressions; Python compilation; JavaScript syntax check; normal CLI demo/replay; localhost functional smoke tests; optional editable installation; system-TLS/PyPI-hash bootstrap; wheel build and isolated wheel entry-point validation. Source/JSON snapshots and all README internal links are checked before publication. The Git-index release check rejects ignored private paths, oversized artifacts and common credential formats. It is a practical check, not a claim that every possible secret format is detectable.

GitHub Actions run the offline tests and smoke flow on Python 3.11, 3.12 and 3.13, with verified official action commit pins and read-only repository permissions. Live market access and paid AI are excluded from CI. Repository upload and Actions status are verified during final publication; remote URLs and commit identifiers are available in Git history and the delivery response.

## Remaining research dependencies

A configured model endpoint; independent confirmation of prose-derived relations; bulletin-board clarification ingestion; more precisely verified minimum-order semantics; longer prospective sampling and calibrated fill assumptions; actual-market resolution ingestion for paper accounting; a genuinely historical executable L2 dataset for backtesting; and final dark-interface visual QA when browser approval is available. The project exposes no real-order adapter. A separate explicit real-funds authorization remains necessary for any future such work.

## Continuing checks

A local Codex daily heartbeat was created for 09:30 Asia/Taipei, within this chat. It reads the repository handoff, runs bounded checks and small evidence-backed improvements, and uses `codex/` branches/draft PRs for future changes. It does not auto-merge, deploy or trade. The local desktop/runtime and network must be available for it to run; this is not a remotely hosted 24/7 service.

**Maintenance policy update, December 6:** the user subsequently authorized small fixes to be reviewed, validated and merged into `main` without repeated confirmation. That permission supersedes the initial no-auto-merge rule above. Deployment, access changes, history deletion, relaxed financial controls and real-funds use remain outside this authorization.
