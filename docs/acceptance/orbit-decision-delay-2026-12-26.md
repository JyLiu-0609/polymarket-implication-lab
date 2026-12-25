# Orbit · Quote timing under decision latency · 2026-12-26 Taipei

This is a replay of the actual closed H1–H4 and S3 order-book archives. It tests the difference between the book seen at the signal and the book observable at a later decision. No new order books or models were requested. It does not verify live routing, orders, or profitability.

The first plan bound the source archives, denominator and delay levels before the replay. A separately recorded exploratory follow-up used the same archives and delays with the latest physically received books at decision time. The follow-up was defined after seeing the pinned-depth results and needs a new prospective sample before it can establish a production improvement. See the [frozen plans and aggregate receipt](orbit-decision-delay-2026-12-26.json).

## Cross-market development cohort

10 pairs and 130 matched intervals from H1–H4. Scheduled-only checks priced 11 intervals. Both policies get at most one actual quote check per pair and interval. A trigger whose delayed decision lands after the scheduled endpoint leaves the endpoint scheduled. A failed triggered check consumes the slot. Comparison with the original scheduled observations does not inject an additional delay into those recorded observations.

| Trigger delay | Book kept from signal | Latest observed book at decision | Gains / losses with latest book |
| --- | ---: | ---: | ---: |
| 0 ms | 35/130 | Same policy | 24 / 0 |
| 250 ms | 15/130 | 35/130 | 24 / 0 |
| 1000 ms | 9/130 | 33/130 | 23 / 1 |
| 3000 ms | 5/130 | 28/130 | 17 / 0 |

At 250 ms the 24 gains occur across five pairs and reduce to six distinct combinations of pair, size, spend and net floor. The distinct count reflects these fields among selected observations. It is not a count of independent trades. Every evaluated cross-market policy returned zero qualifying positive outcomes. Never count a depth replacement by itself as an economic price change.

## Same-market technical control

Across 57 matched same-market intervals, the scheduled baseline priced 43. The immediate trigger priced 47. Its pinned-book variant priced 20, 16 and 11 at 250, 1000 and 3000 ms. The decision-time variant priced 47 at each evaluated delay. Same-market controls stay separate from the 130 cross-market observations.

## Causal checks

- The delayed decision only uses frames observed at or before its due time, on the original uninterrupted connection. A stream interruption consumes the trigger and blocks pricing. A trace that ends before the due time remains an unknown outcome.
- The pinned comparator treats any replacement of a leg's source snapshot as a blocked pinned check. The newer snapshot can contain the same asks. The decision-time variant can price the last observed snapshot and reruns the original timing, fee and size rules.
- REST order constraints must have been received by the original signal. Proposal, metadata and original rule freshness checks still apply. Historical input hashes and an empty write-ahead log protect the sealed source. The observer never writes to the source directories.

## Product and verification

Orbit displays the historical study under *目录与覆盖 → 真实盘口历史回放 · 报价时机*. Switch between the cross-market cohort and same-market controls. Chrome compares the table to the actual local API receipt after navigation and reload.

```sh
python3 scripts/report_decision_delay.py "$plan" "$followup" \
  --archive H1 "$h1" --archive H2 "$h2" --archive H3 "$h3" --archive H4 "$h4" \
  --archive S3 "$s3" --preview "$new_preview"
python3 -m polyarb --data-dir "$new_preview" serve --port 8786 --read-only --workbench --observe-dir "$collector"
python3 scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8786 --decision-delay-study
python3 -m unittest discover -s tests -p test_quote_transport_summary.py -q
```

The local branch candidate and this retrospective result are pending independent review. The next matched prospective trial must bind an independently approved rule proposal, preregister the decision-time policy and record actual processing delay on both streams. Review the opportunity count by independently sourced event and by distinct price state. Keep the result unknown for a source gap. Do not loosen price, delay, or profitability gates based on retrospective gains.
