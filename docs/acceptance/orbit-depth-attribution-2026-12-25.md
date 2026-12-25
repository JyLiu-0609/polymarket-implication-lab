# Orbit depth attribution · 2026-12-25

The optional eight-second Workbench wait now records the frames that actually changed each leg's cached depth or supplied its initial snapshot. It shows the last exchange and local receipt times, plus how often a returned timestamp was already too old at receipt. A heartbeat supplies no depth update. The reported frame counts describe activity observed during this request. Pricing still uses the original freshness, skew, proof, and depth rules. [Polymarket market WebSocket](https://docs.polymarket.com/api-reference/wss/market), [Polymarket batch order-book response](https://docs.polymarket.com/api-reference/market-data/get-order-books-request-body).

## What the existing S1 tape shows

Replay started from the saved subscription and processed the accepted records in order. It kept the original 48 planned pair intervals and attributed updates only within the 28 completed intervals. Before this change the independent check reproduced the scheduled decisions from their referenced snapshots. The new check also inspects received depth frames **between** those checks to look for an unseen qualifying timing signal. Its aggregate exposes receipt states and possible cues separately from executed checks.

| Fixed economic anchor | A / B update frames | Completed intervals with updates, out of 7 | Result when a relevant frame was received |
| --- | ---: | ---: | --- |
| Gemini benchmark | 0 / 2 | 2 | 2 stale |
| Anthropic earnings guidance | 28 / 8 | 6 | 11 stale, 25 asynchronous |
| US unemployment | 0 / 0 | 0 | No new depth frame in the completed window |
| WTI settlement | 0 / 0 | 0 | No new depth frame in the completed window |

Across all four pairs, 8 of 28 completed pair intervals contained an update, and zero contained a qualifying timing signal in the recorded frames. None of the leg updates in these 38 relevant frames was already over the 30-second age limit at receipt. A companion book was stale or the two clocks were too far apart. Those two findings identify limited co-occurrence of the evidence the app received. The tape cannot establish whether the exchange had other usable states or whether an unnumbered feed omitted messages. S1 still ended on a clock discontinuity. Its 20 missing intervals are unknown. There is no priceability or profitability gain from this replay.

## Reproduction

The [S1 plan](orbit-v1-shadow-S1-plan.json) and [original findings](orbit-v1-shadow-S1.md) remain the same. The new command also rejects a missing local tape sequence. The existing interrupted-prefix switch is required.

```sh
python -m unittest discover -s tests -p 'test_workbench_watch.py' -v
python -m unittest discover -s tests -p 'test_orbit_shadow.py' -v
python scripts/check_orbit_shadow.py local/orbit-live-workbench/S1-shadow --allow-partial --depth-attribution
python scripts/refresh_market_catalog.py --source runtime/broad-discovery-20261211 --out local/orbit-live-workbench/Depth-preview-20261225 --sync
python -m polyarb --data-dir local/orbit-live-workbench/Depth-preview-20261225 serve --observe-dir runtime/broad-discovery-20261211 --port 8776 --workbench
```

The preview uses an existing local metadata snapshot and four retained public IDs for the two frozen browser controls. A freshly synced catalog can omit older retained markets. A broad title query may paginate. Exact ID search is available for reproducing a control already present in the index. As markets change, the initial book can pass by itself, which correctly skips the optional wait.

The independent business review remains pending. For priceability, the useful next comparison is a new intact window over rule-reviewed economic families with no previous pricing record. Compare matched gains and losses under the same budget and freshness gates. Conditional economics and distinct families are separate results.

## Real Chrome controls and version evidence

The two public controls were fixed before submitting either study. Both live rule versions matched the pins in the [recorded plan and aggregate](orbit-depth-attribution-result-2026-12-25.json).

- Werwulf, study `415e84d7636047f585e72bd21ba9aebb`. Real title search, both rule details, a real REST book request and the bounded stream wait ran from Chrome. Leg A received one initial snapshot that was already old on arrival. Leg B received three accepted frames, all fresh on arrival. The three revised pair states were blocked as stale. Chrome reopened the same diagnostic after refreshing the page.
- Anthropic, study `52926414cb304af6837f48c4e4c8eb8e`. Chrome selected both exact IDs and sent one real study request. The initial REST books passed with a 0.426-second exchange-time difference. The chosen 12 shares did not produce a requested-size quote. The best valid size was 22.73 shares at a conditional net floor of −$1.72475. No WebSocket wait was needed. Chrome reopened the saved evidence and confirmed the price table, cost, fee, depth, and payout columns after reload without making a new market request.
- Initial browser checks exposed a missing index in the clean preview and a broad title query that did not show Anthropic's IDs on page one. Both stopped at search before sending a study request. The preview was backed by a copy of an existing 21,333-row metadata index plus two retained market records. The exact-ID lookup avoided the page ambiguity. One later browser assertion expected a diagnostic on the already-fresh Anthropic quote. The read-only saved-price check verified the correct path.

The two original Workbench regressions failed on base `e31dfb8`. The final 420-test suite passed. The wheel checks ran the four offline entry points and independent evidence replay. Browser checks used an isolated Chrome profile.

```sh
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8776 --workbench-pair 7298990 7298986 --workbench-sync --workbench-depth --workbench-catalog --market-search Werwulf Werwulf
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8776 --workbench-saved-price 52926414cb304af6837f48c4e4c8eb8e
```
