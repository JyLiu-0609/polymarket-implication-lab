# Orbit discovery coverage · 2026-12-25

The opt-in discovery pass now searches suffix thresholds such as “or lower,” top-rank thresholds, and matching deadline rules issued under different public event IDs. All three paths produce candidates for rule review. A cross-event nomination binds both event IDs and the exact normalized rule pattern. It does not count the two IDs as independent economics. The pricing gate remains closed until the rule evidence passes existing checks.

## Same-input comparison

The [registered comparison](orbit-expanded-frontier-plan-2026-12-25.json) used one catalog with 21,335 stored records, of which 21,333 supplied a timestamp within retention. The common exclusion set contained 331 event IDs across prior collector quote groups, fixed studies and earlier archived nominations. Both arms had four passes of up to 12 placements, checked 406 eligible retained non-sports/non-crypto classified markets per pass, and made zero book and model requests. The baseline was also executed from the unchanged commit `844e0a6` and matched the baseline output byte for byte.

| Arm | Placements by pass | Topics | Disposition |
| --- | --- | --- | --- |
| Existing retrieval | 12, 9, 0, 0 | Technology 8, business 7, politics 5, geopolitics 1 | 20 pending and 1 needing a current rule read |
| Expanded retrieval | 12, 12, 2, 0 | Technology 12, business 7, politics 5, geopolitics 1, rates 1 | 25 pending and 1 needing a current rule read |

All 21 existing placements remained. The five added placements were two Humanity’s Last Exam cases for different publishers, the Claude Sonnet debut rank, Anthropic’s March-to-December Arena cutoff, and the Fed’s upper bound in 2027. These are candidate groups. Evidence is still needed for independent economics, live rule proof, and priceability. Technology supplied four of the five additions. The fourth pass found no more placements in the frozen sample. [Aggregate results](orbit-expanded-frontier-result-2026-12-25.json).

A separate normal CLI check imported 10,000 rows from the rolling collector into an isolated index and filled all 12 slots. One existing business template gave a conditional proof, three candidates needed fresh metadata and eight were unreviewed. The business event had appeared in earlier pilot evidence. This connectivity check used the live collector’s quote exclusions and does not establish 12 new event families.

## Actual rule checks in Chrome

- **Fed 2027 upper bound.** The current rule text maps both contracts to the effective upper bound of the same FOMC target range and the same fixed Eastern-time window. An observation at or below 3.25% also meets 3.5%. A lowest value of exactly 3.5% makes the 3.5% contract YES and the 3.25% contract NO, so the reversed basket pays $0 in normal binary settlement. The forward assessment stays pending independent review. Both rules match successor-rate and correction clauses, and both showed empty current clarifications. [Federal Reserve policy-rate source](https://www.federalreserve.gov/monetarypolicy/openmarket.htm), [Polymarket clarification procedure](https://docs.polymarket.com/market-data/market-details).
- **Anthropic Arena 1530.** The current rules use the same measurement and source under two event IDs. The March contract begins 6.151929 seconds before the December contract’s creation. A qualifying score displayed only in that interval could defeat the early-to-late direction. No history covering that interval was verified. A first qualifying display in June is a concrete counterexample to the reverse direction. The Workbench retained both results and the exact interval. [Rule-named Arena leaderboard](https://arena.ai/leaderboard/chat/text?scoring=raw).

Chrome opened the actual archived cross-event candidate, read both rules, and brought its IDs into the Workbench. It then ran the two directions for each live rule case and reopened all four saved decisions after reload. The studies made 12 successful Gamma reads, zero book requests and zero model calls. The saved IDs, current rule pins and decisions are in the aggregate. Pricing gains have not been measured for this batch.

## Verification and reproduction

The three added discovery regressions and five rule regressions failed against the base where the new capabilities were absent. The 428-test full suite, ordinary and hosted HTTP checks, JavaScript check, clean wheel and offline Chrome check passed. The ordinary collector was accessed read-only. The experimental retrieval flag still requires an explicit invocation against an isolated index.

```sh
python -m unittest discover -s tests -p test_deadline_frontier.py -v
python -m unittest discover -s tests -p test_fed_rate_rules.py -v
python scripts/replay_deadline_frontier.py local/orbit-live-workbench/Expanded-frontier-20261225/frozen-catalog.json docs/acceptance/orbit-expanded-frontier-plan-2026-12-25.json
python scripts/replay_deadline_frontier.py local/orbit-live-workbench/Expanded-frontier-20261225/frozen-catalog.json docs/acceptance/orbit-expanded-frontier-plan-2026-12-25.json --expand-retrieval
python -m polyarb --data-dir local/orbit-live-workbench/Expanded-frontier-20261225 serve --observe-dir runtime/broad-discovery-20261211 --port 8777 --workbench
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8777 --frontier-archive --cross-event-frontier
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8777 --workbench-pair 7773996 7773995 --workbench-fed forward --workbench-catalog
```

The complete public-market catalog used for the pilot is retained locally. The repository publishes the frozen aggregate, plan and minimal rule fixtures. A fresh isolated rolling pass uses `scripts/refresh_market_catalog.py --source <collector-directory> --out <separate-directory> --sync --verified-frontier --include-retained --expand-retrieval`. A separate independent review may admit the Fed pair. The unobserved Arena interval remains a rule blocker. A representative forward pricing comparison still needs reviewed new families and an uninterrupted window.
