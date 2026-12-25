# Orbit held-out pricing evidence · 2026-12-25

Local research only. No production change. Review pending. The starting draft was #29 at 6450e630b44086fd8ed6e5dea902d4ed9cbe32f2. The two source cohorts used separate stores. Monetary amounts are conditional floors given displayed depth, the existing fee and reserve scenario and normal resolution. No fills were attempted.

## Freeze and scope

- Original 30-minute arm denominator independently recounted from the retained decision times, 14/356 per transport. Late decisions remain in the original 360-row data. Do not estimate a before/after effect across different event mixes.
- The as-of extract holds 18,411 retained public market records, in varying states of freshness. Pool records take precedence over linked historical rules. Its canonical digest is 2f105c0a8ed726124ae0a203642404b4619630a026675e50037bdd08aed89b16. The development cohort and all prior quoted event IDs are excluded from the strict discovery subset. Public event IDs are proxies only. A never-quoted proxy may already have been present in the catalog.
- After metadata eligibility checks and exclusion of identified sports, crypto and previously quoted or development event IDs, 1,680 single-ID families remained. 1,090 had multiple contracts. Title classifications include unknowns. An exploratory 120-direction replay of 60 hash-selected families returned 118 needing review and 2 needing evidence. This diagnostic was specified after inspecting the catalog. The two targeted H2 families came from manual rule analysis and are not successes of that randomization.
- Both pilot plans were saved locally before their respective first request. Each uses a 300-second plan with 15 scheduled checks per pair per arm, the prior default 30 s age and 2 s skew gates, unchanged economic requirements and public Gamma clarification checks. Reject late decisions on either clock. Keep both failure types and missing checks. REST and WS share the same markets and are not independent trials.
- For adjacent WS intervals retain both policies only with prior metadata and no intervening refresh or long gap. Compare periodic endpoint with at most one check at the first synchronized update of either relevant leg. A missing trigger cannot count as a quote. Require a single connection and already received REST constraints. Scan costs are additional, even under identical maximum pricing budgets. This compares archived event timing, not deployed performance. Do not select the best event retrospectively.

## H1 · Different from #29, previously seen by broad discovery

The three distinct comparisons cover annual inflation (680952 → 680951), Anthropic revenue (7867363 → 7492521), and an Israeli government role (7467889 → 7134350). Their frozen polling results were 1/45 on each transport. REST rejected 28 stale and 16 asynchronous books. For the 39 eligible WS comparisons the periodic result was 1 and the event result 4, with three gains and no losses. All four came from the same revenue pair, at the same economics. For 12.50 units the NO and YES notionals were 9.875 and 5.000. Gross floor −2.375, conditional floor −2.45750. Zero qualified. 432 depth frames were checked across the experiment, including controls.

The previously unquoted IPO market 7360381 served only as a same-condition control. It priced on 15/15 REST and 14/15 periodic WS attempts, and on 13/13 eligible intervals under both timing policies. Mixing it into the cross-contract calculation would inflate coverage. H1 used 43 logged HTTP attempts and elapsed 300.991 s including closeout. No decision crossed 300 s.

## H2 · Two previously unquoted families

The filing checker is pinned to eight individual rule digests, exact public event membership, binary oracle rules and strict greater-than comparisons. AMD's FY2026 Q4 Data Center segment revenue is in USD billions. SpaceX's year-end installed nameplate compute is in GW. These metrics must not be mixed. Use the common most precise figure, a range midpoint if applicable, no later revisions and the shared missing-result rule. Filing cutoffs are March 31 and April 30, 2027 respectively at 23:59 ET. Divergent interpretations, separate voids or settlement overrides are outside the conditional model. Any changed terms, context, event or source requires renewed review.

The old code did not classify the 24 directed within-family comparisons as expected. The candidate recognized 12 stricter-to-weaker directions and rejected the 12 reverses. Removing event membership or changing text blocked the proposed proof. Freeze only the lowest adjacent comparison per family for public observation. No post-selection based on book freshness. This is development of two new templates. An additional unseen cohort is required for any generalization.

### H2 results

Both fresh metadata waves matched the pinned rules. The experiment started at 10:38:45 UTC, completed 15 checks per pair per arm and logged 31 HTTP attempts. Total elapsed time including closeout was 300.522 s. No out-of-window checks entered the sample. The periodic observations returned 5/30 per transport. The first poll and metadata handoff are excluded from the adjacent comparison. Processing 266 depth frames led to 10 event checks in 26 eligible intervals, with 5 extra priceable intervals and none lost relative to the five periodic successes.

| Comparison | Scheduled REST | Scheduled WS | Matched periodic | Matched event | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| AMD 7360425 → 7360424 | 0/15 | 0/15 | 0/13 | 0/13 | All REST checks had two stale legs. Median exchange gap 9,443.612 s. No usable cost estimate. |
| SpaceX 7401646 → 7401645 | 5/15 | 5/15 | 5/13 | 10/13 | Nine asynchronous REST rejections, one stale. Median gap 3.601 s. All ten triggered checks negative before fees. |

For SpaceX the ten recorded event checks had five distinct quantity and gross-floor combinations. Gross floors ranged from −4.5876 to −2.9680 at the selected sizes. The least negative conditional result was −3.03040 for 8.48 units. This does not count as ten independent dislocations. In both experiments the event gains came from one family per pilot. Missing synchronized inputs are a separate failure from insufficient economic edge.

## Replay and controls

H1 used unchanged acquisition from #29. H2 used the frozen filing extension at 3e269c1809252c189120b75b5b650117976ed07a. Recompute the archived results with 7249c59d35cb18ad2ffabce2e2bee90be04f40f1. The extended receipt output matched all H1 summary counts from the earlier version. Raw responses, failures, public depths and local manifests stay outside Git. The catalog includes stale records and is not a current listing certification.

Run from the isolated research tree with the original local evidence available.

```sh
python scripts/heldout_families.py local/heldout/catalog.json 2f105c0a8ed726124ae0a203642404b4619630a026675e50037bdd08aed89b16
for name in H1 H2; do
    python scripts/summarize_quote_transports.py "local/heldout/$name" --heldout --timing-replay > "local/heldout/$name-replay.json"
    python scripts/check_heldout_depth.py "local/heldout/$name" "local/heldout/$name-replay.json"
done
python -B -m unittest discover -s tests -q
```

The arithmetic check uses a separate depth reader with the same account permissions. It verifies selected quantities against observed asks and original receipt pointers. It reuses recorded fees and does not independently certify fee schedules, sequence recovery, selection correctness or feasible execution. The first implementation assumed timestamps were uniformly strings and encountered changes for unsubscribed companion tokens. Both failed attempts are retained. The corrected reader accepts native timestamps, filters to subscribed tokens and rejects missing base snapshots. These additional checks are not a Reviewer decision.

The source suite ran 365 tests without failures or skips. The previous review of the Harness remains blocking. No user-authorized release or independent business signoff is implied. The next question is which legs genuinely had no simultaneous fresh state and which event signals represented a new price or meaningful size change. Report the retrospective upper bound separately from any feasible policy.
