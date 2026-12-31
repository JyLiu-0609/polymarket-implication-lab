# Orbit newest listings and tagged discovery · 2026-12-25

The optional latest-ID feed reads public Gamma metadata in descending market ID order. It keeps separate cursors for the general catalog, the unfiltered latest-ID sample and each requested topic. Scope membership is replaced only after a successful restart and survives ordinary metadata imports. Market creation timestamps were checked separately. The market explorer shows the retained sample and distinguishes it from the full index. [Polymarket keyset parameters](https://docs.polymarket.com/api-reference/markets/list-markets-keyset-pagination), [official tag lookup](https://docs.polymarket.com/api-reference/tags/get-tag-by-slug).

## Public comparisons

Both comparisons started from copies of the same 21,333-market index, used three market-page requests per arm, and sent no book or model requests. The comparisons alternated arms. A page had a limit of 100 rows.

| Phase and arm | Distinct markets returned | Markets absent from the initial index | New catalog event IDs | Markets created in preceding 24 hours |
| --- | ---: | ---: | ---: | ---: |
| 1 · Ordinary ID order from catalog head | 300 | 0 | 0 | 0 |
| 1 · Descending ID from catalog head | 300 | 300 | 60 | 300 |
| 2 · Unfiltered descending ID | 300 | 300 | 77 | 300 |
| 2 · Politics, Economy and Tech tag pages | 294 | 268 | 28 | 110 |

The second comparison required three additional public tag lookups before the page runs. All 300 returned tagged rows reported the requested tag. Six rows overlapped across tags. The unfiltered latest-ID arm returned heavily sports and crypto listings. Its only newly qualifying event IDs were two crypto IDs. The tagged arm recovered three newly qualifying technology IDs and 10 eligible IDs whose topic title classifier still returned unknown. These figures count market and event IDs. They do not establish economic independence or priceability. [Observed timestamps, query scope and results](orbit-latest-tagged-listings-2026-12-25.json).

## Same-corpus discovery replay

On the same 294 tagged markets, with identical prior catalog and price-study exclusions and 12 available slots, the existing title classification let 13 eligible markets reach discovery and retained two proposals. Allowing explicitly confirmed official tags to nominate unclassified markets let 110 eligible markets reach discovery and retained seven proposals. The added five comprised an Indian political deadline, an Artemis III launch deadline and three Treasury yield threshold groups. Three Treasury groups share yield-curve exposure and should be counted separately from verified independent economic drivers. The previously retained two Anthropic proposals remained. All seven are unreviewed. The scope keeps the original contract, liquidity and pricing requirements.

In the actual Chrome preview, the researcher opened a Treasury contract from the newest-ID sample, read both raw rules and passed the two contracts to the Workbench. The complete current metadata retained the pair as unproved. Chrome also opened the archived Artemis III candidate and sent its exact pair for a current rule read. One clarification request failed with a TLS transport error. One rerun after normal cooldown obtained the metadata and left the pair unproved. Both earlier and later Artemis results remained in history. No order books were requested from these browser paths.

## Verification and reproduction

The old code failed the cursor-isolation, newest ordering, deduplication, and tagged-discovery regressions for the added paths. The full suite passed 443 tests, plus ordinary and hosted HTTP, JavaScript syntax, isolated real Chrome and clean-wheel entry points.

```sh
python scripts/refresh_market_catalog.py --source runtime/broad-discovery-20261211 \
  --out local/orbit-live-workbench/latest-study --pages 3 --feed latest --restart-cursor
python scripts/refresh_market_catalog.py --source runtime/broad-discovery-20261211 \
  --out local/orbit-live-workbench/latest-study --pages 1 --feed latest --tag-id 100328 --restart-cursor \
  --verified-frontier --include-retained --expand-retrieval --tagged-frontier
python scripts/replay_deadline_frontier.py \
  local/orbit-live-workbench/Latest-catalog-20261225/research-preview/frozen-tag-sample.json \
  local/orbit-live-workbench/Latest-catalog-20261225/research-preview/frozen-tag-replay-plan.json \
  --expand-retrieval --tagged-sample
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8779 --latest-listing 8029977
```

Fresh API pulls return different listings and may include updated rules. The fixed local replay reproduces the two candidate lists with and without the final tag-sample flag. The repository publishes public aggregate evidence and focused tests. Independent rule review and an uninterrupted prospective pricing study are still pending. The next review will check the Treasury daily first-published yield and its correction rules, and the launch definition, time window and source in the Artemis markets.
