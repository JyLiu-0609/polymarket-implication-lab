# Orbit | Comparing nominations with later rule reads

**候选档案 → 来源 → 同正文核查** opens the additional cases. Select a pair, send it to **双腿研究台**, then choose **只核查规则**. **研究历史** reopens an existing review without another market read. The comparison requires a verified rule-only receipt. Each check identifies the ordered markets, nomination version, two observation times, rule digests, changed fields and source of uncertainty. A rule match alone never authorizes pricing.

### What the browser found

[Five public checks](orbit-nomination-check-2026-12-26.json) covered all remaining directions from the frozen 35 without a developer witness. The selection and limit were fixed at 12:19:47 Taipei. The existing browser control issued one normal rule-only request per pair, finishing between 12:20:33 and 12:21:12 on December 26. Five Gamma market reads and five paired clarification reads succeeded. No order books, model requests or fills were involved. A failed proof or a successful metadata read says nothing about the price.

| Ordered markets | Evidence | Remaining question |
| --- | --- | --- |
| Kimi 3091686 → 4852555 | Fields matched. The earlier December cutoff precedes March. | Check public access, successor definition and eligibility before the later market opened. |
| Gold 3222416 → 3222415 | Each contract had an official clarification dated September 11, before the December catalog read. The earlier catalog lacks an official clarification receipt. | Check both notices and first-published CME active-month settlement, roll and fallback terms. No evidence of a December rule edit. |
| PumpSwap 4338100 → 4338099 | Fields matched. The observation is finalized monthly volume, with deadlines for missing or erroneous data. | Both would need the same qualifying final values and treatment of corrections, especially after an early resolution. |
| Warsh 3081957 → 8014151 | Each version matched its nomination. Fallbacks across legs differ (`none` and `equal_split`). | Ordinary deadline nesting does not settle the exceptional payoff. |
| StripChain 3368746 → 3368745 | Fields matched. Both refer to FDV on the day after launch. | Verify the creation gap, identity of the first qualifying token, supply and most liquid source. |

All five remain blocked. No change to the collector, production scoring, independent rule registry or six preselected trial directions. This is a small, selected developer check. No estimate of market-wide rule drift or model advantage follows from it.

### Reliability

At `55b6dbe` the history reader accepted 21 altered copies of three real blocked studies, including an edited verdict, certificate ID, rule text, leg order, reason, missing rule-only flag and substituted title variable. The regression commit is `682b958`. The reader at `4bd2009` rejected all 21 and retained all 27 original records. It replays supported decisions using the saved evidence. It cannot independently re-create an unsuccessful transport attempt, authenticate upstream data or infer earlier absence of a notice from a missing historical query. Blocked summaries without inputs remain summaries.

The first comparison implementation called new clarification evidence a change. The observed gold cases exposed that ambiguity. A regression distinguishes an unchecked archive from a verified empty response and preserves an actual simultaneous rule change. Selection by direction alone is used only when unique. With multiple matches, open a specific nomination. Comparison results are derived from the two saved inputs, with no updates to either original record.

```sh
python3 -m unittest discover -s tests -p test_workbench.py -v
python3 -m unittest discover -s tests -p test_rule_comparison.py -v
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8789 \
  --workbench-saved-rule-outcome "$gold_study" 结算澄清 --check-saved-comparison clarification_gap
```

Use the original local Workbench and offline nomination catalog for browser replay. The repository contains derived receipts and synthetic regression fixtures. Full private archives are excluded.

On version `4970f00`, Chrome reopened all five stored comparisons, including a page reload and a 390-pixel viewport. The 27 earlier records are unchanged. The new five bring this local history to 32. The app is in observer mode with a separate Workbench store. This is developer verification. Formal independent review is still pending.

### Should we defer candidates with different subjects?

[Selection and outcomes](orbit-subject-priority-2026-12-26.json) use the same 11:51 local snapshot as the [queue comparison](orbit-queue-coverage-2026-12-26.md). Before scoring, we recorded the comparison at 12:24 Taipei. We had already inspected examples, totals and group sizes. This was exploratory. We excluded the 50 event IDs from the two previous allocations, required complete IDs, then excluded IDs in the snapshot's group request index. This left 2,493 and then 1,849 of 3,110 ordered directions. Both arms greedily avoided repeated IDs. One preserved order, the other moved subject flags to the back.

| Per 48 slots | Original order | Defer subject flags |
| --- | ---: | ---: |
| Distinct pairs / constituent event IDs | 48 / 48 | 48 / 48 |
| Selected flags | 8 | 0 |
| Unsupported exact template | 45 | 44 |
| Different exception policies | 2 | 3 |
| Rejected weaker predicate | 1 | 1 |
| Program proofs | 0 | 0 |

40 directions overlapped. Seven replacements lacked a supported rule template and one had different exception policies. All 279 flagged directions in this pool spanned only eight event IDs. A separate audit returned needs review on every one. Unknown outcomes are not false positives. No production reordering or expansion of review capacity is justified by these results.

### Did reversing directions uncover anything new?

In a separate **post-hoc** replay we completed both orders of 2,047 unordered pairs in the sealed source. The original 3,110 directions yielded 3,033 unresolved and 77 rejected. Of the additional 984, 907 need review, three lack evidence and 74 pass the deterministic check. The existing strict retriever on the same 843 retained markets already identifies all 74 (56 observation thresholds and 18 cross-sector template matches). This establishes retrieval capability only. It does not show what a historical run actually selected.

The 74 span 30 recorded event IDs. 29 appeared in the source collector's prior group index. The exception, Gemini Krypton event 1360353, shows why a missing local record cannot establish novelty. One ordered pair, 6948989 → 6948988, matches both rule hashes in the earlier [S1 plan](orbit-v1-shadow-S1-plan.json). [S1 results](orbit-v1-shadow-S1-result.json) record seven scheduled checks, all rejected for stale books. The other two cutoff pairs in that family are not counted as exact prior requests. A group match does not imply every pair has been attempted. Event IDs are a coverage proxy, not evidence of economic independence.

```sh
python3 scripts/check_subject_priority.py
python3 -m unittest discover -s tests -p test_subject_priority.py -v
python3 scripts/check_subject_priority.py --source "$frozen"
```

The public projection reproduces slot selection conditional on the recorded flags. The last command requires the original local snapshot and replays the cue, both arms, the separate flags, direction audit and prior S1 exposure. No new order books or model calls were used. No pricing improvement or AI contribution can be inferred. The next priority is timely paired books on genuinely different subjects under the existing gates.
