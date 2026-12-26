# Orbit | Time to a usable quote

Open **补价回放** on the local observer. Choose a stored round and a pair, then select an observation to see its elapsed time and status. **带入双腿研究台** transfers the two IDs without requesting a book. The replay is read-only. A single request can have multiple green observations, but contributes at most one hit per schedule.

## What the terminal previously got wrong

The original collector exposes an initial scan before a separate follow-up completes. Its `finished_at` identifies that snapshot. A later write can change eligible price counts under the same run ID. The observer now labels the initial state and checks the corresponding round summary before indicating completion. A missing summary, interrupted follow-up and a confirmed end have different states. This does not establish uninterrupted coverage between samples. The time of the last REST receipt and the time of a later stream observation can differ.

At `4a2c493` the historical calculator could use the latest receipt as its decision time. The regression also reproduced a response for 20 shares labelled as 37 after an input edit in isolated Chrome. The version at `b8ab969d6170ff3ae1d6d1c80cd05e476c5902df` binds the selected record, both markets, configuration and submitted quantity. A superseded response cannot supply another result. For a record without an explicit decision timestamp the calculator requires both exchange timestamps plus their recorded ages to agree within one microsecond. A stream record must also match its saved tick time. Clocks that cannot be reconciled fail closed.

A separate local check at 12:48:15 Taipei used all 18 recorded price curves in the eight latest archived summaries then available. The old calculator would have sampled 3.86–26.15 ms early for five REST records and 164–1,814 ms early for 13 stream records. All 18 costs and both ages reproduce under the recovered clock. This did not demonstrate a change in profitability. The 13 stream cases also matched the retained two-leg costs at the original chosen size, including fills and fees. All 13 lacked a valid current-schema rule certificate and clearance of the clarification check. They have no new execution approval. The timing diagnostic and this cross-check overlap and must not be added.

## Paired historical comparison

The [plan, anonymous slot inputs and outcomes](orbit-follow-windows-2026-12-26.json) use only stored public-market observations. At 12:39:25 Taipei on December 26 we froze two schedules, the first eight archived summaries and the selection rule for the next eight. Some earlier outcomes had already been seen. The second group is later in time, without a disjoint-family guarantee. Both use the existing collector. No new subscriptions, pricing requests, model calls or paper orders were submitted for the comparison.

For every request initially rejected on age or synchrony we checked recorded WebSocket statuses in slots 2/3/4/5 or 2/10/20/30 of a 60-second window. The collector samples roughly every two seconds. Both arms have four slots. Spread checks require a longer connection and a later decision. This is a comparison at equal check count, with unequal wait time and unmeasured live costs. Neither arm models a fill. Missing ticks, inconsistent memberships, unavailable rounds and unobserved requests remain explicit. Counts use only observations available to each selection. Recorded prices are historical decisions, without a new full-depth or rule proof at every tick.

| Taipei, Dec 26 | Early | Spread | Any of 30 ticks | Gained / lost | Family labels early → spread | Observed / requested seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 12:25:55–12:39:21 | 2/86 | 8/86 | 11/86 | 6 / 0 | 2 → 5 | 446.518 / 480 |
| 12:39:26–12:53:46 | 4/79 | 9/79 | 12/79 | 5 / 0 | 3 → 7 | 452.452 / 480 |

Each batch contained 96 revisit requests and no first requests. Initial age and synchrony failures were 64 and 22 in the first batch, then 67 and 12. Of the other 27 requests, 13 priced immediately, 13 failed size or cash constraints and one had an empty ask. Every timing failure had an observable trace. Each arm used 344 planned checks in the first batch and 316 in the second. The latest first hit under spread was 58.610 and 58.498 seconds respectively, versus 2.015 and 4.038 seconds under early. Both four-check schedules missed three recoverable requests per batch. Coverage credits only adjacent live observations on a matching connection. It excludes time outside each follow-up.

The 86 and 79 timing requests each involved distinct unordered pairs within their batch. Local ID comparison found three pairs and 17 family labels in common across batches. The public projection uses separate identifiers per batch, so this overlap requires the retained source. Labels are proxies for economic events. Neither batch tests new discovery. The full collector ultimately reported 17 and 20 priced requests respectively, with zero positive results. A live read of the last round changed from one priced request on its initial snapshot to two on publication of follow-up.

The later sample supports waiting for new depth when a first reading fails. It does not establish savings, independence across markets, better live execution, or an improvement over the existing full 30-check observer. Keep current policy. Check how much of the apparent gain covers a pair with no prior price before spending additional monitoring time.

The observer API was exercised against real retained rounds in an isolated local Chrome profile, with a second check at a 390-pixel viewport. The first amount check exposed missing currency symbols. After the fix the browser compared both leg amounts, spend, reserve and fee fields to the response, opened the cost breakdown, and transferred the ordered pair without submitting a request. Live observer checks covered both initial and completed states. No collector, ledger or approval settings were modified.

## Did the later checks cover new events?

This was a separate exploratory analysis after seeing both batches. Through the last follow-up on December 26, the retained December 23–26 Taipei survey had 1,432 summaries and 32,414 requests. For each of the 16 rounds, use only the earlier summaries written **before its scan began**. Count prior prices by unordered pair and separately by the collector's exact family label. Preserve actual history in both arms. No assumption is made about counterfactual scheduling feedback. The history starts with the earliest retained initial snapshot on December 23 at 00:01:43. It excludes earlier history and cannot rule out missing intervals.

| Previously blocked requests that later priced | Previously priced pair | Prior attempts without a price | Group with prior price |
| --- | ---: | ---: | ---: |
| Both schedules (6) | 2 | 4 | 6 |
| Spread only (11) | 4 | 7 | 11 |
| Early only (0) | 0 | 0 | 0 |
| Neither schedule, found in all ticks (6) | 4 | 2 | 6 |

All 11 spread-only pairs had no earlier price that day. Over the longer prefix, six sports pairs and one stocks pair had attempts with no prior recorded price. The other four had already priced. **None extended coverage to a group without a prior price.** Group labels cannot establish economic independence, and earlier matches do not establish identical directions or rule versions. The original blocked observations remain in the data. This is why discovery should be measured separately from quote recovery.

The API uses one ascending pass over prior summaries per local date. It exposes the retained range, the number of attempts, earlier recorded prices, same-day prices, the last priced round and group history. A separate exhaustive lookup agreed on all 23 cases. [Anonymous earlier counts](orbit-prior-prices-2026-12-26.json) cover all timing requests that priced on any of the 30 ticks. The public check validates membership and re-aggregates these inputs. Reconstructing the raw join also requires the private summary extract and both original samples. Open a pair in **补价回放** and expand its history to check the same distinction on current data.

## Reproduction

```sh
python3 scripts/replay_follow_windows.py
python3 scripts/replay_prior_prices.py
python3 -m unittest discover -s tests -v
python3 scripts/check_orbit_observer.py
python3 scripts/smoke_web.py
python3 scripts/check_dashboard.py --chrome-pipe
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8789 --follow-replay
```

The first command reproduces the slot counts from the anonymous projection. Add `--source-dir "$saved"` only where both frozen local summaries and all tick rows are available. The final check requires a local observer with a Workbench and retained rounds. It uses the current rolling window, so the exact IDs and counts change. Raw snapshots, machine logs, account data and local screenshots stay outside Git. Dashboard browser checks use an isolated Chrome profile and require websocket-client.

HTTP regression `310c3be` failed on the absent quote stage. The first calculator test fixture lacked market rows and returned 422. After supplying these demo rows, regression `0eb9c4f` reproduced incorrect timestamps, accepted a mismatched version, ignored conflicting ages and failed the delayed-edit browser case. Both suites pass on the repaired branch. Independent review of the code and the existing six forward proposals remains pending.
