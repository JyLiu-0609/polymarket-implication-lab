# Sources, versions and data conditions

Accessed during the delivery run on **December 6, 2026, Asia/Taipei** (the captures carry original UTC timestamps on December 5).

| Source | Used for |
|---|---|
| [Polymarket API overview](https://docs.polymarket.com/getting-started/api.md) | Official Gamma/CLOB hosts and public-data access |
| [Discover markets](https://docs.polymarket.com/market-data/discover-markets.md) | Keyset pagination, next_cursor/after_cursor, explicit ID lookup, protocol selection |
| [Market details](https://docs.polymarket.com/market-data/market-details.md) | Per-market fee schedules, trading state, protocol identifiers and cash minimum documentation |
| [Prices and books](https://docs.polymarket.com/market-data/prices-order-books.md) | BUY/ask direction, batch reads and original book timestamps |
| [Real-time data](https://docs.polymarket.com/market-data/realtime-data.md) | Market stream, initial depth, updates and heartbeat |
| [Fees](https://docs.polymarket.com/trading/fees.md) | Supported exponent=1 fee calculation; actual rates come from the market, not the category table |
| [Binance Spot market-data API](https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/market) | Original BTCUSDT one-minute K-line fields and intervals |
| [AFT 2025 paper](https://doi.org/10.4230/LIPIcs.AFT.2025.27) | Research motivation and layered dependency screening, authors Saguillo, Ghafouri, Kiffer and Suarez-Tangil; paper CC BY 4.0 |
| [Official SDK migration](https://docs.polymarket.com/migrate/clob-sdk-to-unified-sdk.md) | Avoid depending on the archived py-clob-client for a new integration |
| [Polymarket terms](https://polymarket.com/tos) | Platform/data conditions remain applicable; public API accessibility is not a redistribution license |

The legacy `/markets` response exposed deprecation/sunset headers during probing. This implementation uses `/markets/keyset`. The current unified SDK limit-order, estimate, order-book and market-data implementations were also inspected. They did not establish an unauthenticated authoritative minimum-order acceptance test, so the cash/share discrepancy was retained as a limitation.

The old `py-clob-client` repository is archived and explicitly directs users to the unified SDK; this project uses the currently documented public wire API instead.

Original user-supplied files inspected: Semantic_Arbitrage_Lab_v0_1.zip, Polymarket_Arbitrage_Lab_v0_4.zip, and the older v0.2/v0.3 archive inventories. No v0.7 was found. The v0.1 artifacts actually contain 2,086 market records, 500 retrieval candidates and seven reviews. These counts are archival facts, not this delivery's fresh scan results. v0.4 contains a broader scanner/background workflow but a large monolithic implementation; this project reuses the strategy's conservative Decimal/evidence principles and selected supplied rule/review cases, with a new modular implementation. Archives, old bulk snapshots and reports are kept in ignored `local/` and not republished. Archive hashes and inspected counts are in `data/provenance.json`.

Original project code is MIT. Third-party rules/data/research are not relicensed by this repository. The public reproduction bundle is deliberately small and consists of factual price records, minimal rule cases, timestamps and research annotations, with source attribution. It does not grant rights to mirror the full platform, redistribution services, or logos/images. Bulk original exchange data are fetched locally on demand and ignored by Git. The terms effective August 11, 2026 include restrictions on automated scraping/unauthorized collection and on specified professional capital-market users and data redistribution. Public API documentation is not a blanket waiver. This personal research bundle is limited, excludes bulk archives, and grants no third-party data license. Commercial or broader redistribution eligibility has not been established; this is not a legal opinion.

Only public, unauthenticated market data are collected. No wallet address, private account ledger, signing key, model key, CLI credential, proxy credential or authentication response belongs in a commit. `.env.example` contains empty placeholders; `.env`, runtime, local archives, CLI downloads, logs and virtual environments are ignored. The release check scans tracked paths, sizes and common key formats before upload. GitHub authentication stays in the user's local credential store.

Forward-study additions (checked 2026-12-06): official [market clarifications](https://docs.polymarket.com/market-data/market-details.md#market-clarifications), [order minimums](https://docs.polymarket.com/trading/place-orders.md), [persistent public stream and heartbeat](https://docs.polymarket.com/market-data/realtime-data.md), and the [pinned official Python SDK order builder](https://github.com/Polymarket/py-sdk/blob/8b4d0129ef7edaa466f29eb1ce6d1dcabd50d73b/src/polymarket/_internal/actions/orders/limit.py). The small `data/forward_*` artifacts are real public rule/depth evidence, carry their actual capture times and contain no private account or wallet data. Runtime tapes remain local; no redistribution license over third-party rules/data is asserted by the code's MIT license.

The Orbit trial contains public Gamma market and event IDs, decision labels, derived costs and aggregate timing. It omits full order books, private accounts and raw socket messages. The close/low and movie fixtures preserve the public rule fields used for the programmatic checks. The All Critics source is named in the rule text even though the separate Gamma source field is empty. These are historical rule snapshots, with no claim about the future rating or any live trade.
