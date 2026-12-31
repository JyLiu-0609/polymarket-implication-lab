# Orbit | Quote failure and revisit evidence

The daily view follows Taipei dates and completed survey rows. The starting cohort on December 23 had 14,970 first requests. Of these, 1,246 priced on the initial snapshot and 3,156 more during follow-up in that round. Another 363 pairs priced on a later visit that day. The existing daily field `first_priced` retains the eventual total of 4,765. The home screen now shows 4,402 successful first requests for that date. A fresh snapshot and the historical daily data in the research overview now share one SQLite read transaction.

## How much was recoverable?

Three closed dates, December 23–25, covered 1,289 completed rounds, 30,584 requests and 68,968.748 reported seconds of stream observations. Gaps remain outside those seconds. Each request has a recorded outcome. Initial pricing was available on 2,239 requests. Another 5,375 priced during same-round follow-up for 7,614 in total. Follow-up used additional time. The summary measures historical reach and cannot establish the cost of a fresh deployment.

| First recorded blocker | Initial requests | Recovered | Remaining |
| --- | ---: | ---: | ---: |
| Stale book | 21,978 | 3,419 | 18,559 |
| Asynchronous legs | 5,186 | 1,947 | 3,239 |

[Day counts, domains and other blockers](orbit-request-quality-2026-12-26.json). A late success can count once in the daily pair cohort and once as a priced revisit request. Per-domain lanes use recorded topics. Failure reasons live at round level. Missing or contradictory recovery details produce unknowns. Repeated event IDs are proxies for concentration.

On December 26 the latest eight completed summaries at extraction had initial snapshots from 10:59:27 to 11:13:04 Taipei. The 108 requests initially blocked on timing had paired REST records. All 77 stale pairs exceeded 30 seconds on at least one exchange clock at dispatch. The other 31 failed the two-second exchange skew check despite identical receipt times. Follow-up recovered 2 and 6 respectively. These records cannot distinguish quiet markets from upstream caching or independently establish clock accuracy. They support testing fresh depth signals ahead of faster polling. [Timestamp evidence](orbit-clock-attribution-2026-12-26.json).

## Same-count historical comparison

The [selection plan](orbit-revisit-plan-2026-12-26.json) was frozen after reading daily totals and before running this comparison. Preserve every first request. Clip both arms to six recorded revisits per round. The alternative retains the first two choices, prefers another known event group, and then ranks by most recent successful selected observation. An unsuccessful selection clears the hint. History resets each day. Earlier rounds must have been written before the next round began.

| Taipei day | Revisit slots per arm | Recorded prefix priced | Alternative priced | Distinct pairs, prefix → alternative |
| --- | ---: | ---: | ---: | ---: |
| Dec 23 | 2,400 | 511 | 555 | 2,142 → 2,096 |
| Dec 24 | 3,328 | 840 | 854 | 2,939 → 2,896 |
| Dec 25 | 1,668 | 320 | 321 | 1,637 → 1,629 |

The alternative priced 1,730/7,396 (23.39%) versus 1,671/7,396 (22.59%). Classified requests outside sports and crypto rose from 518 to 569 priced. Summed daily event-group counts rose from 292 to 294 and daily distinct pairs fell by 97. Neither arm had a qualifying outcome. The logged pool depends on the original policy. The comparison holds selection count fixed, and leaves network cost and outcomes of unobserved pairs unknown. The collector continues to use the existing order. Require a separate untouched comparison with coverage and cost controls before adoption.

## Did more priced visits expand coverage?

An exploratory follow-up after viewing the initial replay joins each arm's selected revisits to all first requests. A priced unordered market pair counts once per day. Neither selection logic nor the original frozen sample changed.

| Taipei day | Priced pairs with baseline | With alternative | Gained | Lost | Priced group proxies in each arm |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dec 23 | 4,775 | 4,751 | 0 | 24 | 174 |
| Dec 24 | 917 | 903 | 0 | 14 | 91 |
| Dec 25 | 368 | 365 | 0 | 3 | 61 |

The alternative covered 6,019 priced pair-days against 6,060 for the baseline. Each arm covered 326 priced group-days. These sums allow repeats on different dates. Further optimizing for request success alone would reward revisiting already priced pairs. Preserve the current policy. On subsequent dates, compare the gained and lost sets before considering any ranking change. The daily drawer reports both outcomes. The 4,775 baseline total includes pairs first seen on previous days, whereas 4,765 above refers only to the first-seen cohort over all recorded visits.

## Reproduce

```sh
python3 scripts/replay_revisits.py
python3 -m unittest discover -s tests -p test_request_quality.py -v
python3 -m unittest discover -s tests -p test_revisit_replay.py -v
python3 -m unittest discover -s tests -p test_timing.py -v
```

The [derived replay sample](../../data/orbit-revisits-2026-12-26.jsonl) has one line per completed round in publication order. Each line contains the date and ordered rows of day-local anonymous pair number, day-local group number (0 unknown), topic, first flag, priced flag and qualified flag. The replay checks the sample digest and all published allocation results. Rechecking recovery associations and publication times requires retained local source summaries. Use `python3 scripts/replay_revisits.py --source "$collector"` against the original frozen cohort. Archived clock tests separately recompute ages and skews. The public sample contains no rule bodies, private databases or raw depth.

Chrome exercised the day picker, domain selector, both replay arms, blocker table, mobile width and a real blocked quote drawer. Use `scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8788 --request-day 2026-12-23` through Python on the local observer. The separate `--blocked-clock` check needs a retained timing rejection in the current view. Independent review of this code and admission for a prospective trial remain pending.
