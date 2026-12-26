# Orbit independent-event shortlist replay

Local candidate, pending independent review. This compares admission to a review backlog. It does not measure pricing, verified relations, or market-wide coverage.

## Input and control

A bounded read-only Gamma sample used two 100-row newest-ID pages for each of six confirmed official tags: politics, tech, economy, geopolitics, science, and business. Six tag lookups and 12 market page requests succeeded. All 1,200 response rows confirmed the requested tag. Overlap across tags left 1,144 market IDs, of which 609 were absent from the 21,601-ID local catalog comparison. There were no conflicting rule versions among duplicate IDs. Frozen input excluded 340 previously quoted or studied event IDs from the supplied local history. The exact sample time, input digest, request outcomes, and result rows are in the [aggregate receipt](orbit-domain-frontier-2026-12-26.json). The raw public source snapshots, local plan and index were retained under the isolated local run directory.

Sources: [official market listing and cursors](https://docs.polymarket.com/api-reference/markets/list-markets-keyset-pagination), [official tag lookup](https://docs.polymarket.com/api-reference/tags/get-tag-by-slug).

Both arms used the same sealed rule snapshot, event exclusions, three passes, and four placement slots per pass. The old order is the control. The opt-in arm spreads successful placements among confirmed topic buckets, preserving each bucket's retrieval order. It skips an exact, known U.S. Treasury daily par-yield curve when the title, stated tenor, rule wording, official source and year match. A retained rule for the previously studied 2-year event establishes the 2027 curve. Other source or year variants stay distinct. This is a limit on review effort. It does not establish an implication between tenors.

## Findings

| Observation | Control | Opt-in |
| --- | ---: | ---: |
| Candidates archived | 12 | 12 |
| Already studied 2027 Treasury curve variants selected | 4 | 0 |
| Known topic buckets in first four placements under the same labeling rule | 2 | 4 |
| Known topic buckets across 12 placements under the same labeling rule | 5 | 5 |
| Unclassified across 12 placements under the same labeling rule | 1 | 0 |
| Pending logic review | 12 | 12 |
| Book or model requests during replay | 0 | 0 |

Six placements were shared. Under a common labeling rule the control covered business (3), economy (4), geopolitics (2), politics (1), and science (1), with one ambiguity. The opt-in arm covered business (2), geopolitics (3), politics (2), science (3), and technology (2). The old application's title-based labels had shown all 12 control placements as unknown. Official tags are evidence of Polymarket's classification of both legs. They do not independently validate what a market measures. The new allocation surfaced the FY2027 NDAA, the next eligible Gemini release, and a Russia–Ukraine–EU diplomatic meeting among the six replacements. Several placements still compare cutoff variants of one event.

## Browser and rule checks

- Isolated Chrome opened the actual 12-record archive through *目录与覆盖*, located the FY2027 NDAA candidate by its saved record key, verified shared politics-tag provenance and two frozen rules, and brought market IDs `8013996 / 8013995` into Workbench.
- Live rule-only attempt `6cea6a7b4e9944eaa43e6ac304652d01` fetched the NDAA market rules but the clarification requests closed, and the limited retry timed out. A new rule-only request, `1b7eaa6b356b4169a5d48e0deb7a2eb8`, obtained both clarifications. The engine returned `no_current_independent_proof` with review status `needs_review`. The study stayed blocked from pricing.
- Live rule-only attempt `761ef41a64e94968b5156247cf9b9329` compared market `7703284` (Russia–Ukraine senior meeting by Jan 15) with `7709576` (Russia–Ukraine–EU meeting by Jan 31). The market-rule fetch closed and its limited retry timed out. In the frozen catalog, a qualifying bilateral-only meeting by Jan 15 would satisfy the first leg without the EU leg. An otherwise qualifying trilateral meeting on Jan 20, with none before Jan 15, would satisfy the EU leg without the earlier leg. These are hypothetical counterexamples. For each attempted implication the witness would pay $0 per NO(antecedent) + YES(consequent) under normal settlement. The live fetch failure leaves the frozen comparison unconfirmed against current clarifications.
- A browser regression reproduced that rule-only failure history did not say whether any book request had been made. The product now displays the rule-only request boundary independently of the result. Both failed variants can be reopened after a reload. All three live research receipts have empty book evidence.

## Reproduce

With the retained local files, rerun the control and opt-in arm. The replay rejects a changed catalog fingerprint.

```sh
python3 scripts/replay_deadline_frontier.py "$sample" "$plan" --expand-retrieval --tagged-sample
python3 scripts/replay_deadline_frontier.py "$sample" "$plan" --expand-retrieval --tagged-sample --balance-portfolio --out "$preview"
python3 -m polyarb --data-dir "$preview" serve --port 8784 --read-only --workbench --observe-dir "$collector"
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8784 --frontier-archive --deadline-frontier --portfolio-frontier b6f04d685b4669b21c2644cb05030ca21588e197486321a173d2b767b691fe75
python3 -m unittest discover -s tests -p test_deadline_frontier.py -q
node --check polyarb/static/app.js
```

The source ZIP or Draft PR carries the compact public receipt. It does not carry the raw catalog index or runtime research data. Deterministic fixtures cover the exact Treasury source and year, ambiguous topic handling, ordering, and the replacement of a previously studied curve variant by a new unreviewed topic. The browser checks for failure history use the actual local Workbench receipts.

## Next gate

The tested improvement is broader first-pass candidate allocation at the same budget. The sample cannot measure eventual verified proof rate or executable opportunities. The current cross-market pricing gate remains the independent rule-review registry, currently with no approved candidate. The latest live Workbench attempts also show that a rule/clarification request can still fail temporarily. Perform independent review on an exact current proposal, then carry out the already specified matched prospective pricing trial with unchanged depth, timing and cost criteria. Check portfolio yield again on a separately frozen acquisition before adopting it for scheduled research.
