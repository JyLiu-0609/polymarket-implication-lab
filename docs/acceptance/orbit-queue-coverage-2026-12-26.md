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
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8789 --admission-view
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8789 --pending-cohort
```

The [receipt](orbit-queue-coverage-2026-12-26.json) contains two different read times. The [anonymous projection](../../data/orbit-queue-projection-2026-12-26.json) reproduces pair and event allocation, with ordinal IDs local to that snapshot. The full rule and category replay needs the original local input via `--source`. The browser checks use the populated local observer, including the existing 50,000-row capacity case. The underlying archive can change. Independent review is pending.

### Follow-up on the 35 additional directions

**候选档案 → 来源 → 同正文核查** opens these cases on the combined local observer. Try `3208506` for a split vote, `3081957` for divergent fallback policies or `3091686` for a deadline lead. Each can be inspected alongside the original market rules and sent to Workbench. These are frozen nominations, not approved decisions.

All 35 additional directions in the second arm shared byte-identical description text within the pair. The titles, referenced subjects, cutoffs and exceptional settlement fields still matter. The [developer notes](../../data/orbit-queue-challenges-2026-12-26.json) cite ordered market IDs and both rule hashes. The replay checks the full original source digest, selection and annotated versions. It calculates the normal binary payout under each proposed outcome. It cannot establish real-world feasibility of a hypothetical path, check later clarifications or approve any direction.

| Developer finding on A → B | Directions | Interpretation |
| --- | ---: | --- |
| Different teams, players or senators | 23 | A can meet its condition without B under a hypothetical normal resolution. |
| Weaker condition or longer deadline | 5 | A can occur below the stricter requirement or after the earlier cutoff. |
| Opposite tails | 2 | Reaching a high need not involve reaching a low. |
| Different fallback or unresolved source alignment | 2 | No common-payoff assumption. |
| Conditional lead | 3 | Kimi release deadline, CME gold settlement, PumpSwap finalized volume. Check the exact qualifying observation, publication rules, exceptions and both clarifications before considering approval. |

There are 30 directional challenges with a hypothetical $0 paired payout, three leads and two other unresolved cases. No live decisions changed. A reversed direction needs its own review. The title-only classifier called 10 directions sports. Reading the referenced outcomes identified 22, including an Oilers/Avalanche pair classified as mixed. These are developer annotations, not provider tags or a validated classifier accuracy estimate. Original labels are retained in the frozen comparison.

A simple listed-subject cue was developed on these cases. Its 23 flags match the 23 development annotations. In the remaining 2,634 directions with complete event IDs disjoint from the 35 pairs, it flagged 279 directions spanning only eight IDs. Those flags have no independent correctness labels. Keep them as review prompts. The next useful comparison is the effect on verified yield under equal review budgets across other event families, preserving misses and unknowns.

```sh
python3 scripts/review_queue_cases.py
python3 -m unittest discover -s tests -p test_queue_challenges.py -v
# Local source required. Use new destination directories.
python3 scripts/review_queue_cases.py --source "$frozen" --preview "$extra"
python3 scripts/assemble_orbit_workspace.py "$combined" --catalog unified "$prior" \
  --catalog queue-extra "$extra" --history prior "$prior" --study verified_frontier unified \
  --study clause_bridge_comparison unified --study decision_delay_replay unified
python3 -m polyarb --data-dir "$combined" serve --port 8789 --read-only --workbench --observe-dir "$collector"
# In a second shell
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8789 --queue-challenges
```

Chrome verified both pages, exact-ID search for a counterexample, fallback gap and unresolved lead, the two archived rule bodies, and transfer to the local Workbench on port 8789. The first command checks the published annotation file only. Full source replay requires the original local sample. The local build retained the prior 156 nomination bodies and 27 histories, and now has 191 nominations and 22,277 distinct archived market IDs. Old source labels are available in the previous workspace, which remains intact. No new books, independent approvals or profit measurements were generated.
