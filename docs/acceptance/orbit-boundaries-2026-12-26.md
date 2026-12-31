# Orbit · Search coverage and threshold witnesses

Developer checks on 2a19eddf7d29aac6a0dc664de5351b44eff37ece, based on 889d884ea738b78734dea6b542924bec4ed30c3a. Independent review pending. All times below use Asia/Taipei on Dec 26, 2026.

## What users can check

Market Explorer previously queried just the independent metadata index and its newest subset. At 14:21:32, the local index held 22,277 distinct IDs, the rolling collector retained 10,896, and the overlap was 902. Across the two choices that gives 32,271 searchable IDs, 9,994 more than the index alone. These are historical memberships in two separately read stores. They do not estimate open markets or unique events. The pool changes between requests. A different retained rule version blocks the detail request.

In the local observer search for `meteor strike`. Chrome returned zero index matches and four rolling matches. Open 5 kt and select 1 megaton. The two original descriptions, sources, timestamps and versions are available together. The witness assumes a common maximum and normal binary settlement. If it is exactly 5 kt, NO(high) plus YES(low) pays $2 and the opposite basket pays $0, before costs. Different source fallbacks could invalidate the forward comparison. Search for `7773988` in the independent index to check the Fed 2027 upper bound, including the separate early-Yes clause. Discretion over a successor rate, corrections, exceptional resolution and clarification checks remains unresolved.

The two comparisons hand off ordered IDs to the Workbench. Neither status nor price authority is transferred. This test stopped before requesting fresh rules or books.

## Frozen observations and limits

- The eight retained rounds from 14:01:19 to 14:13:41 were read at 14:16:12. The filter was `needs_review` with `model_budget_exhausted`. Of 662 occurrences, 332 directional rule-version keys were distinct. The two chosen profiles matched 20 occurrences across eight keys. Four directions admit a reverse zero-payout witness, four still need review. The other 324 are unclassified by this check. The examples informed profile choice, so this is exploratory.
- A separate same-input check used four meteor rules and five Fed rules from the two sources. Meteor rules were captured Dec 26 at 14:09, Fed rules Dec 25 between 16:32 and 18:49. Across the 120 permutations of the five members of the Fed event, `audit.retrieve(..., templates=True)` produced 28–30 directions, including 13–14 high-to-low. The detail view compares 16 high-to-low pairs and their 16 reverses. These differences occur within just **two** measurement families. This is a bounded nine-record retrieval comparison, with no live ranking, AI, queue writes or additional quote budget. It cannot measure general recall or incremental profit.
- At 14:23:54 the collector queue contained nine matching ordered version keys, all awaiting review without an available slot. The other 23 were absent. None of the 32 had a matching discovery request marker. Absence cannot establish which stage dropped a pair or whether other versions were priced. The retained per-round bodies are partial. Do not reconstruct a complete historical candidate set from them.
- The profile check binds exact nonnumeric body text, all threshold slots, expected source, date, version, outcome order and exception fields. It is a discovery aid. Prior independent trial decisions, watch lists, eligibility, price gates and budgets stay unchanged. The rolling search supports title and ID, without the independent index's category and screening filters.

## Verification

```sh
python3 scripts/replay_rule_boundaries.py
python3 -m unittest discover -s tests -v
python3 scripts/check_wheel.py
python3 scripts/check_dashboard.py --chrome-pipe --url "$ORBIT_OBSERVER" --pool-thresholds
```

The public [projection](orbit-boundaries-2026-12-26.json) permits recounting. The command with `--private <snapshot-directory>` also verifies the original rule bodies, frozen keys and input permutations locally. Raw archives and screenshots stay local. Both checks agreed. The optional browser test requires those records to still exist in a populated observer. It is separate from offline CI.

Local checks passed including 601 tests, clean wheel entry points, observer, hosted access, smoke and dashboard checks. Initial Chrome validation exposed missing currency labels. A 390-pixel capture also showed the reverse column off-screen. Both were corrected and rechecked. Final focused Chrome run observed ten GETs, no submissions and no script exceptions. Reviewers should challenge both branch versions, stale peers, omitted records, template drift and directional joins before accepting.
