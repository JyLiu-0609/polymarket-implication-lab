# Research and engineering method

## A portfolio floor is a theorem plus execution assumptions

For quantities x of NO(A) and y of YES(B), the binary payment is `x*(1-A) + y*B`. Excluding the state A=1/B=0 gives a minimum of `min(x,y)`. Equal fills q have a floor of q. An unmatched position does not inherit the original equal-size floor. A valid theorem says nothing about whether both orders can be filled together.

The code enumerates all four binary states. It rejects unknown numerical inputs and fee schedules rather than replacing them with convenient defaults. Independent exceptional resolutions, rule divergence and oracle disputes remain outside the theorem; the engine displays a zero-payment failure stress and does not present the strategy as riskless.

## Observation intervals

For touch events, let A mean that one common source/metric reaches a higher threshold somewhere in interval I_A; B uses a lower threshold in I_B. If `I_A ⊆ I_B`, each A witness is also a B witness. Equal starts and equal ends are sufficient but unnecessary. A strictly greater threshold and an equal-or-greater threshold have different boundary behavior; the checker handles `>` versus `>=` explicitly.

If I_A has portions outside I_B, those portions must already be past at the decision time, with complete original-source evidence that A did not occur there. Evidence fetched in the future cannot support a historical decision. This is conditional reasoning with known history, not a model's belief about an unobserved price path.

The production parser deliberately recognizes one complete Binance BTC/USDT one-minute-high template and its explicit source paragraphs. It reads the low market's **createdAt** when the rules say creation; `startDate` is deployment metadata and is not silently substituted. The explicit ET dates are converted using America/New_York, including DST. The last eligible 23:59 candle becomes an exclusive endpoint one minute later. An added exception or an unrecognized template forces review. The typed checker also tests instant, close and average events, but arbitrary prose for these predicates is not automatically compiled into a proof.

BTC market 701496 uses November 24, 2025 14:00 ET as its start; 1345531 begins at its creation on February 6, 2026. Downloaded original Binance candles cover 2025-11-24 19:00 UTC through 2026-02-06 15:45 UTC exclusively. The boundary policy conservatively includes each intersecting minute. Every expected open time and close time was checked; duplicate or missing minutes fail the certificate. Raw responses are hashed, and verification recomputes coverage and the maximum rather than trusting a certificate's reported number. The observed maximum, 97,924.49, is below 100,000, so the earlier-start 100k event has no witness in its extra past interval. This corrects the old blanket rejection while preserving its counterexample as the reason history was required.

The public certificate is a compact audit trail, not a substitute for raw verification. The program will not mark it locally verified unless its raw chunks are present and match the coverage and peak. Source revisions require rechecking. A historical witness for B could support a different theorem, but that optimization is not implemented here.

## Touch, instant, close and average are different functions

A path can touch 65,000 at noon and close at 59,000. A touch contract can be Yes while a close or instant-price contract is No. An average can remain below 60,000 despite a brief high. Matching symbols, dates and numerical thresholds is insufficient when the measurement function differs. A close measured on a different exchange or at a different timezone boundary is also a different predicate.

## Ceasefire directions and counterexamples

The archived agreement market 2243897 expressly allows an agreement reached before its deadline to take effect later. The actual-ceasefire market 2264328 requires effect before 23:59 EET and ten inclusive calendar days of continued effect; it may remain open beyond the metadata deadline while those days accrue. Its treatment of isolated incidents and substantive resumption of hostilities also matters.

| Proposed direction | Concrete attempted world | A / B under the proposal | NO(A)+YES(B), 10 shares each |
|---|---|---|---:|
| Agreement ⇒ actual ceasefire | A qualifying agreement is reached Dec 31 ET, but starts Jan 2 | Yes / No | $0 |
| Agreement ⇒ actual ceasefire | A qualifying agreement starts in time, but general hostilities resume on its seventh calendar day | Yes / No | $0 |
| Agreement ⇒ actual ceasefire | Agreement at Dec 31 23:00 ET: its corresponding EET time is already Jan 1 | Yes / No | $0 |
| Actual ceasefire ⇒ agreement | A publicly announced general ceasefire starts when an agreed condition is met, without an explicit dated commitment in the agreement; it then lasts ten days | Actual Yes is plausible; agreement's dated-commitment clause needs interpretation | $0 if Actual=Yes/Agreement=No; otherwise $10 or $20 |

The last row is an **attempt**, not a claim that the oracle must accept that interpretation. If the underlying agreement supplies an explicit dated commitment and is reached before the ET deadline, the reverse direction may hold. A future-effective agreement only refutes the forward direction; it does not refute the reverse. The program therefore rejects the forward archival review and leaves the reverse unresolved. It does not invent an invalid reverse counterexample or certify it from titles alone. Full archived texts remain available for scrutiny.

## Layered discovery and the AFT study

[Unravelling the Probabilistic Forest (AFT 2025)](https://drops.dagstuhl.de/storage/00lipics/lipics-vol354-aft2025/html/LIPIcs.AFT.2025.27/LIPIcs.AFT.2025.27.html) motivates topic/time filtering, structured state-space inference and subsequent expert verification. Its many semantic false positives support retaining counterexamples and an explicit confirmation gate. Its historical onchain trade analysis and profit estimates do not establish today's resting ask depth, achievable fills, or this project's expected return. This implementation adapts the screening approach, does not replicate that study, and does not turn shared end dates into a logical requirement.

The current retrieval baseline uses event membership, exact text, recognized threshold templates and bounded word/time overlap. No embedding service is required. It reserves room for free-form prose and for same-condition controls, and persists semantic/baseline sampling rotations. Configured topic/time filters can miss relationships; coverage counts and deferred statuses expose that limitation. Embedding-based retrieval should only be added with a labeled evaluation set and a comparison against this cheap baseline.

For general prose, a configurable model returns direction, exact source evidence, assumptions, counterexample attempts and open questions. Schema and quote-substring validation catch malformed outputs, not faulty semantics. Model-only hypotheses stay out of automatic paper planning. Seven historical AI reviews are labeled as replay and bound to unchanged source-era rules. A changed title, source, creation time, clarification, token mapping or rule text changes the rule version. No live AI credential was available in delivery; an actual model's marginal discovery value remains unmeasured.

## Data, depth and fees

Gamma keyset pages preserve raw metadata, source and fetch time. Interrupted pagination persists the cursor and page data; completed bounded catalogs have a TTL. The scan filters eligibility but keeps exclusion counts. Both v1 token IDs and v2 position IDs are mapped from outcome labels; array order is never assumed. Negative-risk markets are excluded in this version rather than borrowing the ordinary binary theorem.

REST reads use public POST /books with GET /book fallback. Optional WebSocket reads acquire a full initial snapshot and use REST as the source of trading constraints when the stream omits them. A reconnect clears the local state and resubscribes for full depth. Delta sizes are absolute, decimal-equivalent price spellings are identical, and zero removes a level. Trade events and PONG messages do not advance depth timestamps. The scan currently uses bounded snapshot sessions, not a permanent latency-optimized streaming matching engine.

The quote checks token/condition identity, active state, deadline metadata, tick size, share grid, both conservative minimum interpretations, request latency, both receipt/exchange age and cross-leg skew. It sorts asks upward and sweeps each size level. Each market's explicit fee schedule must be known with supported exponent=1. Fees are `shares * rate * p * (1-p)`, conservatively rounded upward per visible level. This is not guaranteed to reproduce every counterpart-level rounding decision. Unknown schedules fail closed. Price impact comes from depth; the extra buffer is a separate configurable reserve for costs not captured by a displayed book. No rebates are assumed.

The sizing search evaluates visible-depth breakpoints, the minimum feasible cash boundary and the budget boundary, plus display sizes. It seeks the highest checked net floor; tiny fee-rounding grid effects can remain between checked sizes. It is not an exhaustive integer-program proof of a globally best size. The position calculator evaluates the requested size exactly on a saved snapshot and labels it as such. Metadata expiration is not a guaranteed time of redemption; capital opportunity cost is configurable only through the chosen buffer, not modeled as a yield curve.

## Paper execution and accounting

A plan freezes rule hashes, book IDs, equal size, per-leg price limits, assumptions and the decision. Before real-data planning, market metadata is re-read. Paper execution acquires a new first-leg book and a later second-leg book after the configured delay; both scenario accounts use the same observations. IOC fills may be incomplete. Remainders are canceled in simulation; unmatched inventory remains visible and counts against the exposure limit. An invalid second sample cannot fabricate a hedge.

SQLite transactions check cash, outstanding reserves, exposure, emergency stop and idempotency before recording a paper debit. A consumed token/book-hash state cannot be used again in the same scenario account, avoiding repeated imaginary fills on unchanged resting liquidity. A stale or unavailable bid mark becomes unknown; it is never replaced with last price or the pending payment floor. The simulator does not model queue priority, hidden liquidity, adverse selection, counterpart matching or fee rounding at each individual trade. Its 50%/100% depth assumptions are sensitivity scenarios, not calibrated fill probabilities.

Actual market resolution/redemption is not automatically ingested. Real-data paper positions remain pending and realized P&L stays zero. The synthetic demo settles one explicit synthetic world solely to demonstrate accounting. No backtest is claimed: the data bundle is a prospective delivery sample plus much older rule cases, not a historically complete executable order-book tape.

## Architecture and operational boundaries

- `markets.py`, `http.py`, `stream.py`: official public data, recovery, capture and timestamps.
- `logic.py`, `history.py`, `audit.py`: recognized rule proofs, contiguous historical verification, structured review and replay.
- `pricing.py`, `paper.py`: Decimal costs, size curves, sequential simulation and accounting.
- `store.py`, `pipeline.py`: durable evidence, transactions, stages, recovery and scan locks.
- `web.py`, `static/`: localhost API and interactive inspection.

The system does not ingest the separate onchain bulletin board of rule clarifications. Hashes protect fetched text, not unseen amendments. Model hypotheses are not independent legal/oracle opinions. Public endpoints, documented schemas, fees and terms may change; tests and a maintenance record make changes visible. No live-order adapter is exposed; adding one requires separate user authorization, credentials, jurisdiction/eligibility review and audited reconciliation before real funds can be considered.
