# Orbit · Unified local research workspace · 2026-12-26 Taipei

The workspace combines specified read-only sources into a new local directory. The collector, original catalogs and original Workbench databases stay in place. The first catalog supplies feed observations. Additional snapshots add markets by observation time and keep distinct candidate records and original labels. A conflicting Workbench record ID aborts the build. Imported histories keep their original record IDs and bodies and remain searchable beyond the 100-new-record retention limit.

## Observed result

Two independent builds from the same local inputs produced **22,212 market IDs, 156 candidate versions and 26 original study records**. Four candidate records had different archived bodies under the same original candidate key. Both versions remain in the preview. Counts describe the local catalog and archive. The source snapshots are not an estimate of currently open markets.

On the same local address, Chrome verified market search, candidate rules and counterexamples, the quote-delay study's two scopes, and finding and reopening a priced Anthropic archive by record ID. It also verified that a fresh Workbench result could be saved and reopened after a reload. The collector's scan and watch controls were disabled on the observer.

The predefined live acceptance check used NO and YES of the same Treasury market, `8029977`. Both official metadata reads succeeded and one public batch returned both sell books. The book ages were 26.44 seconds against the existing 30-second limit, with zero exchange-time and receipt-time skew. Twelve requested paired shares failed minimum cash. The best admissible size was 15.64 shares, with $18.1425 spend, $0.0541 in fees included in that spend, $0.09820 buffer and a $15.64 conditional payout floor. The resulting net floor was **−$2.60070**. Neither asset was bought. The local history contains 27 records including this observation.

[Assembly, live test plan and exact results](orbit-unified-workspace-2026-12-26.json).

## Start the observer

Create a workspace using the explicit local sources you retain. A catalog source must contain `market-catalog.sqlite3`. A history source must contain the original `workbench.sqlite3`. A `--study` entry selects one intact historical study from a supplied catalog. Omit study flags when the source has no such replay.

```sh
python3 scripts/assemble_orbit_workspace.py "$new_workspace" \
  --catalog current-index "$market_index" \
  --catalog clauses "$clause_index" --study clause_bridge_comparison clauses \
  --catalog timing "$timing_index" --study decision_delay_replay timing \
  --history earlier "$archived_workbench"
python3 -m polyarb --data-dir "$new_workspace" serve --port 8788 --read-only \
  --workbench --observe-dir "$collector"
```

Open the [local workspace](http://127.0.0.1:8788/?mode=live). Use 目录与覆盖 for the archived research and 双腿研究台 for current rule and quote checks. In 研究历史, search by a market ID or saved research ID.

The 494-test suite and clean installation checks succeeded. Only the same-market control was newly priced. An independently approved rule proposal is still necessary for the first new cross-market forward comparison. Independent code review remains pending.
