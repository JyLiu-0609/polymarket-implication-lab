# Which pairs recovered in the next minute?

Local replay, December 26, 2026 · [anonymous input](orbit-follow-selection-2026-12-26.json) · code `72e9f6660df6345bbab51c45b461e62e681b0b2b`. Independent review pending.

**Keep the production policy unchanged.** Four slots per round gave 3/32 archived recoveries in saved order and 4/32 prioritizing younger books. The latter selected one fewer event label. It won two rounds, lost one and tied five. In the later browser check at 14:58:05 Taipei the result went the other way (2/4 vs 1/4). That round is outside the eight-round sample.

## Scope and evidence

This is an exploratory replay. Earlier aggregates were visible. At 14:53:54 Taipei we fixed the two orders and the latest eight published observations at the next read. The initial file write at 14:54:06 stopped on decimal encoding. At 14:54:17 we recovered by the original publication cutoff and checked the newest run ID and the existing serialized prefix. This was a second read. No substitution of later rounds. The partial file cannot certify the unwritten suffix. The anonymous file records the local scope and recovered input digests.

Eight rounds from 14:39:09 (first initial snapshot) to 14:53:51 (last follow-up end). 480 seconds requested, 447.668 seconds credited by the existing connection check. The 96 attempts represent 95 unordered pairs and 24 recorded family labels. Four were priceable initially, 76 first blocked as stale, 14 as asynchronous and two for order size or budget. The stream recovered 14 of the 76 and none of the 14. Final historical pricing count 18/96, zero positive. These were existing collector outcomes. This code made no orders, book requests or change to any quality gate.

The original paired REST books shared send and receipt timestamps within each pair, spanning **16 distinct intervals**. We do not have unique HTTP request identifiers. 76 attempts had a leg older than 30 seconds at send. 83 breached two seconds of exchange skew, including 69 also old at send. Each interval included at least one of these 69. No pair breached receipt skew or five seconds of request duration. This rules out local arrival skew as the sole explanation for this cohort. It cannot distinguish infrequent exchange updates from timestamp semantics. Do not infer that a faster request would make these pairs tradeable.

## Equal follow-up budget

From just the 90 observed initial timing blocks, select up to four per round in saved candidate order or by the maximum age when both original books were received (earliest of exchange timestamps and send times to the last receipt). Use input order on ties, unknown ages last. No selection by later result. One hit if any of the 30 saved two-second slots was priceable. Equal slots do not imply equal network cost. Ten selections overlapped. The 32 pairs per arm covered 19 and 18 family labels respectively. No estimate of out-of-sample benefit.

All 14 saved recovery costs matched a replay of the original size. **None passed both historical certificate binding and clarification checks.** The frozen market data lacked the clarification receipt on both legs for all 14. A subsequent check could still read nine original reviews and found no certificate or ID. Five full reviews were no longer available for that distinction. Missing evidence does not prove an exception happened or establish an executable trade.

## Reproduce

Run `python3 -m unittest discover -s tests -p test_follow_selection.py -v` from the repository root to recount the projection and check timing, overlap, missing values and ordering. Each array follows the declared columns. IDs are local labels. Null cost means no applicable saved recovery check. Recomputing raw clocks, terms and costs requires the local originals. A separate formula over initial book times gave the same two selections in each of the eight rounds. This is developer verification only.

In a read-only local observer, open 补价回放 → 初始盘口与补价选样. Select a row to inspect the recorded pair, the 30 follow-up statuses and saved cost. `python3 scripts/check_dashboard.py --chrome-pipe --url "$URL" --follow-replay` needs retained rounds, matched costs and a workbench-enabled observer. Chrome verified both orders, costs, round switching, mobile layout and workbench transfer without requesting a quote. The rolling view advances as new summaries are published.

Before another ranking test, check whether a separately authorized run can retain complete contemporary rule evidence for both legs. Never use a current clarification response to certify a historical outcome.
