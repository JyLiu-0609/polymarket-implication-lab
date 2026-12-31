# Orbit S3 · Full thirty-minute public transport control

S3 completed all 30 preregistered minute slots from 15:15:33 to 15:45:34 UTC. The observation lasted 1800.728 wall seconds and 1800.721 monotonic seconds. A separate eight-second pre-window exposed connection startup, with first depth observed after 1.799 seconds. All 60 planned case-slots were recorded per arm. The same four assets used strict price age, skew, fee, order and size gates in both arms. Public requests comprised 30 batched book calls and 32 rule or clarification reads, with no fallback book calls. A single WebSocket connection produced 547 frames without reconnecting, 500 by the final scheduled check.

## Scheduled REST and WebSocket

| Same-market YES + NO control | Slots per arm | Priceable, REST / WebSocket | Stale, REST / WebSocket | Same exchange timestamps |
| --- | ---: | ---: | ---: | ---: |
| Treasury 5.00% | 30 | 25 / 25 | 5 / 5 | 28 |
| Artemis III June | 30 | 16 / 16 | 14 / 14 | 30 |
| Total | 60 | 41 / 41 | 19 / 19 | 58 |

Both sources priced exactly the same 41 slots. The remaining 19 slots failed the unchanged age gate in both sources. No slot returned a qualifying net floor. The study provides no direct estimate for cross-market relationships.

## Offline timing on the same captured updates

Using the recorded tape, the replay compares one check on the first eligible synchronized update, or the original scheduled endpoint if no update used the check, against the same scheduled WebSocket baseline. It uses only already-received constraints. From 58 possible adjacent pair intervals, 44 had continuous usable rule context. The other 14 crossed rule refresh boundaries and were excluded from this comparison.

| Same-market control | Comparable windows | Scheduled priceable | Update policy priceable | Gained / lost |
| --- | ---: | ---: | ---: | ---: |
| Treasury 5.00% | 22 | 19 | 21 | 2 / 0 |
| Artemis III June | 22 | 11 | 13 | 2 / 0 |
| Total | 44 | 30 | 34 | 4 / 0 |

The four additional quote decisions were 42.332–58.846 seconds before their scheduled endpoints. They correspond to three distinct observed market, quantity and net-floor points. All four net floors were negative, ranging from −$3.85215 to −$2.12635. This measures an offline scheduling gain in priceability on these controls. It leaves prospective performance, cross-market rules, and executable profit unverified. Keep event-triggered timing experimental and test it on independently reviewed, previously unpriced event families.

```sh
python scripts/summarize_quote_transports.py \
  local/orbit-live-workbench/S3-warm-20261225 \
  --fixed-control --heldout --timing-replay --depth-diagnostics
```

The command uses the retained terminal local data and makes no new market requests. The public record includes aggregate measurements and the four paired timing results. The raw tape and databases stay local. This study is separate from S2. [Preregistered protocol](orbit-s3-warm-control-plan.json) · [Measured evidence](orbit-s3-warm-control-result-2026-12-25.json).
