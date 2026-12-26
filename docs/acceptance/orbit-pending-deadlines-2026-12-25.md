# Orbit Workbench · rule windows and holdout readiness

Four archived case families now have separate manual rule outcomes. Fresh market identities, full rules and published clarifications are checked before a Workbench result is written. These rule paths do not enable automatic proof, collection or execution. A ready-for-review result stops before order-book acquisition. Saved decisions are recalculated with their original evidence when reopened.

| Case | Evidence and conditional result | Remaining gate |
| --- | --- | --- |
| 120th U.S. Senate, Article III federal judge | The 120th Congress starts January 3, 2027 at noon Eastern, after both market starts. Both contracts accept the same qualifying confirmation vote. The March 31 deadline comes before June 30. A first qualifying vote on May 1 makes the late contract YES and the early contract NO. The reverse combination pays zero. | Independent review of the forward conditional claim. |
| Replacement of the UK House of Lords | Both rules require Royal Assent to an Act that meets the full replacement conditions. Constitutional procedure also distinguishes Royal Assent from later commencement. The contract-specific lower bound is unresolved, so the two cutoffs alone cannot authorize a forward quote. | Verify the rule interpretation and cover the earliest unmatched interval if market creation is operative. |
| Stripe qualifying IPO | The two pinned Stripe contracts link the same verified official PDF. A qualifying pricing by June 30 with documents published by July 4 fits the corresponding December 31 and January 4 conditions. Its clause pins are separate from Anduril's. | Independent review and normal live quotation gates. |
| Bloomberg IPO | These rules concern a completed first offering and include an acquisition exception, so the Stripe pricing rulebook does not apply. The contracts' lower bounds remain unresolved. | This case was checked offline with retained actual rule fixtures. Current browser validation is still pending. |

[Senate term reference](https://www.senate.gov/reference/resources/pdf/termofasenator.pdf) · [UK Parliament on Royal Assent](https://www.parliament.uk/about/how/laws/passage-bill/commons/coms-royal-assent/) · [Polymarket Stripe contracts](https://polymarket.com/event/stripe-ipo-by) · [Official IPO rulebook](https://polymarket-upload.s3.us-east-2.amazonaws.com/IPO+By+-+Rules.pdf).

## Actual verification

Chrome in the isolated 8773 observer completed these public-rule checks. It reopened each saved result after a reload. The stores retained no book records for these four observations.

| Real browser path | Saved result | Study ID |
| --- | --- | --- |
| Search and select both Senate contracts, early → late | Rule-backed pending review | `679134e20a3f409894f2fcf6c70cbdca` |
| Senate, late → early | Rejected with a zero-payout witness | `3bc91f72bf84435588ee00f053621a3d` |
| House of Lords, early → late | Start still needs evidence | `0375cb1f8ab64a94bc77c271d3ec0798` |
| Stripe, early → late | Official PDF verified and pending review | `365e025e439a42498138fd771421fbba` |

A separate Chrome control used the existing impeachment scope rule, not any newly pending candidate. The Workbench reached the public book endpoint, saved both buy books, and reopened the evidence after reload. The sample at 13:14 UTC failed the original 30-second freshness gate. Its recorded exchange ages were 38.490 and 71.667 seconds. There is no current price or return estimate for that control. Study `c91301163904441fbaf13770fb7272f9`.

Baseline `64a3403` returned a generic no-proof result for the new manual case expectations and failed eight assertions across five targeted cases. Stripe also reproduced the old generic result. Seven new tests, all 404 Python tests, ordinary and hosted HTTP, JS syntax, the offline Chrome dashboard, and clean-wheel offline entry points passed on the candidate. Two earlier genuine Anduril results still reopen from the previous database with their original labels and PDF digest.

## Second-catalog quote study gate

The [readiness result](orbit-pending-rules-holdout-2026-12-25.json) checks the second frozen real directory using previously supported complete-rule templates. Within eligible, classified, non-sports and non-crypto markets the audit recognized 32 records and found 10 groups with a proven direction in the existing engine. Seven event IDs were in the collector quote history. The three others were already in the separate S1 study: unemployment, Anthropic guidance and WTI. Their different cutoff labels do not make them new events for a holdout.

There are zero remaining eligible-to-consider groups in this audit. This is a constraint of the tracked snapshot, scope and existing proof templates. The manual Senate and Stripe cases remain separate pending reviews. A representative forward quote study requires newly admitted evidence and its own preregistration. No proof, pricing, profitability or independent review has been attributed to the new prospective sample.

```sh
python scripts/check_orbit_holdout.py \
  local/orbit-live-workbench/Deadline-frontier-followup-20261225/catalog.json \
  412d0cc37158d6a5d177975911ba10e16c719810adf8c7b29be9ccd42c294aa5 \
  --prior-plan docs/acceptance/orbit-v1-shadow-S1-plan.json
python -m unittest discover -s tests -p test_manual_deadlines.py -v
```

To repeat the browser path, open the isolated Workbench in a separate directory with the original collector path opened read-only. IDs can be entered directly. An index containing both contracts supports the optional title-search test. Use the same tracked code version for all routes.

```sh
python -m polyarb --data-dir local/orbit-live-workbench/Pending-rule-windows-20261225 serve \
  --observe-dir runtime/broad-discovery-20261211 --port 8773 --workbench
python scripts/check_dashboard.py --url http://127.0.0.1:8773 \
  --workbench-pair 7836558 7836559 --workbench-deadline shared-start
```

The next review should challenge the Senate opening bound, the exact IPO rule and PDF scope, both reverse paths, the lower-bound unknown states and the exclusion of already-observed events. Do not repeat S1 anchors to call them a holdout.
