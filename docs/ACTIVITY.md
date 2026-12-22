# Orbit · Research activity

Real public quotes, simulated orders only. Dates use Taipei time. The last snapshot time marks the latest completed round in the sample. Gaps are unobserved. An empty day gives no evidence about profitability.

| Day | Last snapshot | Rounds | Verified stream seconds | Rounds with zero seconds | New market IDs | New groups | First pairs | Revisit requests | Priced requests |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-12-22 (partial) | 23:24:01 | 10 | 496.060 | 1 | 9,692 | 6 | 16 | 114 | 31 |
| 2026-12-21 | No sample | 0 | — | — | — | — | — | — | — |
| 2026-12-20 | No sample | 0 | — | — | — | — | — | — | — |
| 2026-12-19 | No sample | 0 | — | — | — | — | — | — | — |
| 2026-12-18 | 16:22:44 | 85 | 4,233.888 | 5 | 62,296 | 94 | 4,724 | 967 | 707 |
| 2026-12-17 | No sample | 0 | — | — | — | — | — | — | — |
| 2026-12-16 | No sample | 0 | — | — | — | — | — | — | — |

A new group can contain many thresholds. First pairs count once across the local archive, regardless of direction. Priced requests include revisits. Stream seconds require consecutive healthy samples on one connection. A REST snapshot can still be usable during a stream gap.

## Rule and price checks

| Day | Detailed rounds | First pairs priced | Stale requests | Out of sync | Qualified pairs | Conservative paired fills¹ | Codex calls | Nominations | Reviews |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-12-22 (partial) | 10 | 8 | 68 | 19 | 0 | 0 | 0 | 0 | 0 |
| 2026-12-18 | 58 | 595 | 3,925 | 397 | 0 | 0 | 22 | 12 | 16 |

¹ Distinct pairs with both legs filled in a conservative simulation at the required margin. Settlement is still pending at observation time. Early rounds with only aggregate counters appear in the first table. Model counts include separate comparison studies.

## What survived the costs?

| Day | Instrumented rounds | Requests | Priced | Positive before fees | Positive after fees | Meets reserve and profit target | Priority revisits | Priced priority revisits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 2026-12-22 (partial) | 3 | 37 | 8 | 0 | 0 | 0 | 12 | 0 |

Only rounds with saved cost breakdowns appear here. One request contributes once per stage if any feasible size on its final saved curve passes. Priority revisits use indicative prices for scheduling. Every decision requires actual sell orders on both books.

See [the maintenance guide](MAINTENANCE.md) for the command and publication checks.
