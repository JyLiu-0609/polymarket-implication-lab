# Orbit rule-read recovery · 2026-12-25

Orbit requests both explicit market IDs in one public Gamma request and checks the two returned IDs before continuing. It still checks each market's clarifications separately. The research history retains the status and elapsed time of each metadata attempt. Both market rules must pass the existing proof checks before Orbit requests executable asks. [Polymarket discovery](https://docs.polymarket.com/market-data/discover-markets), [Polymarket market details and clarifications](https://docs.polymarket.com/market-data/market-details).

A study has one shared recovery attempt with a two-second transport deadline after a recognized transient network error. Rate limits, HTTP refusals, incomplete IDs and rule mismatches remain visible failures. Orbit checks STOP before retrying and before the initial order-book request. Price freshness, synchronization, depth, fees and profitability rules are unchanged. [Polymarket rate limits](https://docs.polymarket.com/api-reference/rate-limits).

| Evidence | Observed outcome |
| --- | --- |
| Three preregistered real pairs, two passes per arm | Both methods read the expected rules and clarifications for all six studies. Individual reads used 24 Gamma requests. Batching used 18, a 25% reduction. No natural retries, book requests or model calls occurred in this comparison. |
| Controlled timeout at the first request | One synthetic local timeout followed by one successful real Gamma retry. Both real clarification reads completed, rule versions matched, and there were zero requests for books. |
| Actual Chrome, public Werwulf markets | Searched, selected both markets, read the rules, requested the books, and reopened the saved Gamma evidence after reload. The two exchange timestamps were about 10.5 and 52.2 seconds old at receipt. Orbit recorded `stale_book` and withheld pricing. |

The control measures request count. It leaves the natural recovery rate and the impact on valid pricing unknown. Public request timings and the browser study ID are in the [aggregate evidence](orbit-gamma-recovery-result-2026-12-25.json). The [preregistered sample](orbit-gamma-recovery-plan-2026-12-25.json) freezes the exact expected rule versions.

## Verification

Five targeted regressions failed on base `6c69ee3` before the fix. The final suite includes a sixth regression for concurrent clarification failures and covers incomplete responses, explicit rate limits and STOP. The complete suite passed 415 tests. A clean wheel reproduced the four offline commands and independent replay. Actual Chrome used the local debugging pipe on the isolated preview.

```sh
python -m unittest discover -s tests -p test_workbench_metadata_recovery.py -v
python scripts/compare_workbench_metadata.py docs/acceptance/orbit-gamma-recovery-plan-2026-12-25.json runtime/broad-discovery-20261211
python -m polyarb --data-dir local/orbit-live-workbench/Gamma-preview-20261225 serve --observe-dir runtime/broad-discovery-20261211 --port 8775 --workbench
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8775 --workbench-pair 7298990 7298986 --workbench-metadata --workbench-catalog --market-search Werwulf Werwulf
```

Rule versions and book timestamps can change. The metadata comparison reads the listed markets from the observer directory and does not write there. The local Workbench keeps new studies in the separate preview directory. The independent review and an uninterrupted follow-up with previously unquoted economic families are pending.
