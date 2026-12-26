# Orbit | What the unquoted queue can still supply

### Retained proof versions

At 11:47:11 Taipei on Dec 26, a single reader snapshot showed 50,000 queue rows. **1,519** had a stored conditional proof and no matching directional request entry for that rule version. Of these, **1,047** were same-condition controls. The other **472** were sports directions on 472 distinct pairs in 46 known group keys. All 472 had passed the earlier of their two recorded end dates, by Dec 23 at 09:30 Taipei at the latest. All 46 groups already appeared in group request history, although none of these exact unordered pairs appeared in pair history. There were **zero** remaining directions for a current metadata recheck under this filter.

This describes the retained collector queue only. Fresh discoveries, transient checks, the separate nomination archive and markets outside the local rolling catalog are outside this denominator. A directory end date is a screen, not evidence of actual resolution. A missing request receipt does not establish that a market has never been observed elsewhere.

**Orbit → 目录与覆盖** shows stored rows, the configured queue limit, admission losses and temporary reviews for the latest saved run. Follow the link to **候选档案** or choose **已证明 · 无取价记录**. The breakdown separates controls, changed rules, passed deadlines, uncertain evidence and remaining rechecks. Search, category and market filters apply before the breakdown. Selecting a reason filters before pagination. A known group is a recorded event-ID grouping, not an independent economic outcome.

### Frozen allocation experiment

At capacity, the background selector can still review new strict templates transiently. Ordinary new directions cannot acquire persistent slots. To assess the latter population, the method was frozen at 11:51:28 Taipei. A new, read-only rolling-pool snapshot at 11:51:54 Taipei had 2,805 rows in the 300-second horizon. Existing eligibility left 934 markets. The primary exclusion counts were 1,305 negative-risk or unknown structures, 476 non-binary structures, 65 below liquidity, 18 expired or missing deadlines and 7 closed to orders.

The running retrieval logic returned 3,399 directions. The experiment selected from the 3,110 non-strict directions with no matching versioned queue key. It compares two hypothetical allocations within that pool. Neither arm was deployed. The first takes the first 48 retrievals. The other greedily skips incomplete event IDs and event IDs already seen in quoted group keys or selected in the same pass. Any remaining places use original order. Outcomes are computed only after selection. The arms shared 13 directions.

| Same 48-direction budget | Retrieval order | Unseen IDs first |
| --- | ---: | ---: |
| Distinct unordered pairs | 30 | 48 |
| Distinct constituent event IDs | 13 | 50 |
| Greedily disjoint directions | 13 | 48 |
| Digital-asset title labels | 30 | 9 |
| Technology title labels | 0 | 5 |
| Needs review | 48 | 48 |
| Additional deterministic proofs | 0 | 0 |

One alternative direction had different exception policies. The other 47 and all 48 controls were outside supported exact templates. Classification uses existing title heuristics and can be wrong. Two events can share an underlying economic cause. No current clarification check, book request, model call or trading action ran. Pricing and profitability of this sample remain unknown.

**Decision.** Keep the live selector unchanged. A larger queue alone has no demonstrated proof gain. Next, inspect settlement clauses and exception policies on the additional disjoint directions. Count verifiable directions and counterexamples before proposing a new template. Independent review and the prospectively approved cohort remain separate.

### Reproduction

```sh
python3 scripts/check_queue_capacity.py
python3 -m unittest discover -s tests -p test_pending_cohort.py -v
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8788 --admission-view
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8788 --pending-cohort
```

The [receipt](orbit-queue-coverage-2026-12-26.json) contains two different read times. The [anonymous projection](../../data/orbit-queue-projection-2026-12-26.json) reproduces pair and event allocation, with ordinal IDs local to that snapshot. The full rule and category replay needs the original local input via `--source`. The browser checks use the populated local observer, including the existing 50,000-row capacity case. The underlying archive can change. Independent review is pending.
