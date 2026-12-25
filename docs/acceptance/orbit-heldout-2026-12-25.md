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

## H3 and Orbit V1 checkpoint

The H3 cohort was frozen at 10:50:30.400696 UTC before the acquisition began at 10:50:30.503602 UTC. It selected one new event representative each in U.S. unemployment, NVIDIA revenue guidance and WTI crude oil. All were absent from the quoted-family history in the bound development snapshot. The planned sample was 15 decisions per pair over 300 s at 20 s cadence. Actual elapsed was 300.856 s including closeout. All 45 decisions were within both window clocks. There were 39 logged public HTTP attempts. No model calls were used. The rule templates were explicitly developed using these families, so the H3 study is a transport and timing comparison on previously unquoted families rather than a blind test of semantic generalization.

All three directions initially returned needs_review in both directions. On the complete frozen rules for all 11 related markets, the candidate established 15 stricter-to-weaker directions and rejected 15 reverses. The three templates are bound to full rule text and source, the exact event ID, the listed numeric cutoff metadata, compatible exception policies and binary token identity. The fixed clock, declared data source, strict-versus-inclusive thresholds, reporting selection, and common fallback were verified for each rule. The archive keeps one representative per event family and does not count a family twice on rerun.

| H3 event | Within-window REST and WS priceable, each / 15 | Paired periodic → event, out of 13 | Timing and economic outcome |
| --- | ---: | ---: | --- |
| U.S. unemployment | 0 each | 0 → 0 | Two observed synchronized intervals led to a pricing check. The minimum cash requirement and budget were incompatible. |
| NVIDIA Q1 FY2028 guidance | 4 each | 4 → 11 | Seven gains, no losses. The 11 strictly priceable event checks shared the same 15.63-unit size, −$2.8134 gross floor and −$2.91155 net floor. |
| WTI December 28 close | 0 each | 0 → 0 | No synchronized frame observed. A was stale at some point in all 13 observed intervals despite 28 observed ask-ladder changes. |

H3 processed 441 depth frames and attempted 13 event-triggered strict quote checks within 39 predeclared, matched intervals. The earlier independent arithmetic reader recomputed the 11 qualifying-for-pricing records from their original depth references. No results satisfied the return threshold. There is no evidence for a market-wide lift or realized return. The measured improvement is within the matched archive, and timing blockers can overlap. The diagnostics count observed synchronized states, never infer uninterrupted availability between frames, and distinguish a changed ask ladder from changed feasible economics.

H1 had 0/13 observed synchronized intervals for inflation and 0/13 for the Israeli government role. H2 AMD had zero synchronized intervals and both legs stale at observed frames in all 13 intervals. H2 SpaceX had 10/13 synchronized intervals, with 73 ask-ladder changes in 266 relevant updates. H3 NVIDIA had 184 changed ask ladders in 362 relevant updates, but only one observed economic state among its selected quotes.

The incremental frontier ran twice against a separate metadata index and the existing collector's read-only quoted-family history. The first pass used six genuinely refreshed Gamma records and archived three unquoted proved event families: one each in rates, business and energy. The same-input pass archived zero additional records. The finalized reader exposed all three as retained. A fresh run consumes no model or book requests. Continued breadth depends on fresh input coverage and review of further rule families.

Chrome reproduced the old preview's missing search-from-workbench action. The committed preview supports searching A and B by title, preserving the first selection and share quantity, opening the index's frozen rules, sending a real public book request, showing its actual status, reopening its saved result and reading the frontier archive end to end. The real WTI check returned a stale book. A second real workbench run on the previous version of the candidate offered a reproducible asynchronous result on the Anthropic pair. Neither outcome was hidden and neither started a collector or placed an order.

The candidate ran 369 Python tests and the frontend refresh checks successfully. The follow-on browser checks used fresh local sessions. The H3 rule and UI candidate was frozen at `5f3598aaf37cea6829629111d756e77764bb80e7` for independent review. Run the normal browser path with:

```sh
python scripts/check_dashboard.py --url http://127.0.0.1:8769 \
  --workbench-pair 8023027 8023028 --workbench-catalog \
  --market-search 'WTI) closes above' 'WTI) closes above' --frontier-archive
python scripts/summarize_quote_transports.py local/heldout/H3 \
  --heldout --timing-replay --depth-diagnostics
```

The first command requires an observer enabled for the workbench and an index retaining the demonstrated markets and frontier. The second requires the closed local H3 archive. Only the three minimum examples needed by the offline rule test are checked into the repository. Raw experiment data, browser history and private run databases stay local.

### Resume

The autonomous review route still requires the existing budget and acceptance gates. The next business question is whether a trigger policy based on an observable synchronized relevant-leg update can reproduce gains on unseen, separately frozen event families without dropping periodic endpoint quotes. Predeclare family split and equal price-check budget, include weak-liquidity families and compare distinct feasible price/size changes. Only consider a deployment change after independent review, representative forward evidence, and separate authorization.


### Current catalog replay after H3

A read-only sync imported 10,594 rolling catalog rows from the active collector. After the usual non-sports/non-crypto and catalog filters, the live five-minute frontier searched 17 markets and staged zero. At the existing retention horizon, the same index supplied 406 markets; the rule-proved-only frontier still staged zero, with 372 records lacking an applicable reviewed predicate. Widening scope alone did not produce a rule proof.

An opt-in exact-rule threshold nomination pass over the same retained input staged eight unreviewed event IDs, six technology and two business. Several IDs share Anthropic's underlying reporting or ecosystem. Treat the ID count as a catalog proxy and keep economic-event independence open. No additional proof, pricing decision, book request or model call was credited. Running the same pass again staged zero. Older recognized proof patterns, if encountered, enter as refresh-required. Current rule validation, freshness, fees, liquidity, minimum order and payoff gates continue to apply in the workbench.

The follow-on candidate `7dbf734f5e4a577d031f4493771a388f78808ee4` passed all 370 local Python tests. In an isolated Chrome session, the archive opened a retained threshold nomination as pending, then a separate NVIDIA search returned a real asynchronous quote attempt and reopened that result from history. The current candidate and review requirements are pinned in the task queue.

### Economic families and the quote-retake continuation

The eight archived event IDs resolve against six candidate economic anchors. This grouping limits sample leakage. It does not certify statistical independence.

| Candidate anchor | Archived event IDs | Current disposition |
| --- | --- | --- |
| Anthropic FY2026 Q4 earnings materials | 1537486, 1525553, 1525554 | One report for guidance and two customer metrics. The frozen guidance cutoffs are monotone. The distinct customer-count definitions remain pending. |
| Anthropic public frontier API prices | 1073269 | Keep pending. The higher line begins earlier than the lower line. A qualifying price only in the extra interval could violate the proposed implication. |
| Google Krypton Arena appearance | 1360353 | Monotone score cutoffs for the same qualifying model, leaderboard, measurement time and missing-data fallback. A score between the cutoffs disproves the reverse. |
| NVIDIA FY2027 Q4 results | 1461006 | Same earnings release used by H3 NVIDIA guidance. Do not count this as a new held-out family. |
| SpaceX December equity close | 1470407 | Distinct settlement observable from H2 installed compute, with issuer overlap. Keep pending. |
| Consensys IPO first trading day's market cap | 74055 | Keep pending without a common binding fallback. If the exchange omits the figure, different reliable sources could report estimates on opposite sides of the cutoffs. |

The development checker recognized the Gemini and Anthropic guidance directions on archived full rules and rejected both reverses. Rules bind to exact event membership and listed threshold fields. Current public metadata is still necessary to price. These updates append a revalidation route and leave the eight original nominations in their as-of state. The minimal checked-in rule examples do not include the source database.

The Workbench has an opt-in eight-second synchronization watch. After the first REST attempt fails on age or skew, the public market depth stream supplies a timing signal. A signal consumes at most one additional batched REST request, with individual-token fallback disabled. Both order books used for the final estimator must come from this REST confirmation and pass the original guards. A timeout keeps the original result. Opaque stream failures, a changed tick size or resolution, and an emergency stop do not authorize a retake. The stream needs the optional package and does not supply prices to this feature. See [Polymarket's public market stream](https://docs.polymarket.com/market-data/realtime-data).

W1 froze NVIDIA guidance, WTI closing price and SpaceX installed compute before starting. It made three user-equivalent studies per pair, with the last study complete after 141.72 s. Three of nine were priceable initially, two NVIDIA and one SpaceX. Six attempts entered the watch with a stale or asynchronous pair. All six expired without a qualifying signal. Final coverage stayed 3/9, zero extra batch requests and zero positive results. The real Chrome WTI study showed the stale condition and the timed wait, and reopened the saved history. A synthetic control exercises a successful signal and a valid second REST confirmation. The development pilot does not establish actual gains from an eight-second, newly opened subscription.

A separate replay keeps one price check per eligible interval. It uses the first observed synchronized update of a relevant leg, or the scheduled endpoint when no trigger spent the slot. A rejected triggered price consumes the slot and cannot be retried at the endpoint. H1–H3 preserved their recorded gains without counting the same-condition control. In the earlier mixed-domain archive, the event-only policy gained one quote and lost one. With the scheduled fallback, the same 42 intervals went from four to five priceable outcomes, one gain and zero losses. This replay evaluates the retained evidence. It does not prove that live scheduling with those inputs and latencies would recover every price.

H4 froze the two newly reviewed directions before any H4 data request. The window began at 11:13:13.911 UTC and ran for 300.889 seconds including closeout. It kept all 30 scheduled observations per transport within both clocks, 15 per pair, with 31 public HTTP attempts. Gemini Krypton is new by issuer and settlement observable in this study. Anthropic guidance uses different reporting evidence than H1's revenue measurement while sharing the issuer. This is a prospective transport sample on development-reviewed rules.

| H4 pair | Fixed REST and WebSocket, each / 15 | One-check policy versus periodic on matched intervals | Cause and economics |
| --- | ---: | ---: | --- |
| Gemini Krypton Arena score | 2 each | 1 → 2 out of 13 | Three intervals contained an observed synchronized state. B was stale in some frames in six of the ten intervals without an observed qualifying state. The added price at 8.63 shares had a −$1.9849 gross floor. |
| Anthropic 2027 guidance | 0 each | 0 → 8 out of 13 | All 15 scheduled REST pairs were asynchronous. The eight triggered quotes shared a 22.73-share size and −$1.5911 gross floor. |

Across the 26 matched intervals, periodic got one strictly priceable outcome. The one-check policy got 10, with 9 gains and no losses. It used 9 trigger checks and 17 scheduled endpoint checks. Two outcomes have distinct selected quantities and gross floors among the nine gains; repeated receipts do not create additional opportunities. The second arithmetic reader rebuilt all nine triggered receipts. None were positive. Timing diagnostics use only recorded states, with no assumption of availability between pushes. This research replay supports a prospective online shadow policy using an already-open stream. It does not imply the short, on-demand W1 watch reproduced the gain.

Reproduce the bounded local study and matched replay after starting a Workbench observer:

```sh
python scripts/measure_workbench_retakes.py local/retake-reproduction --port 8770 \
  --pair 7590471 7590470 --pair 8023027 8023028 --pair 7401646 7401645
python scripts/summarize_quote_transports.py local/heldout/H4 \
  --heldout --timing-replay --depth-diagnostics
```

The current committed observer also passed the actual browser search and proof of the Gemini case. Its fresh live sample was stale at the time of the UI test and reopened from saved history.

The commands require the optional stream dependency for public live collection and the local H4 evidence for replay. Public raw books remain in the local study folders. The market state and the resulting prices can differ on any rerun. The independent review gate and experiment isolation remain in force.
