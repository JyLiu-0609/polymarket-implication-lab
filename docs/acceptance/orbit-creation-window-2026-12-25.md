# Orbit · Explicit creation-time clauses

The tagged political catalog surfaced two public markets on a qualifying arrest of Rahul Gandhi, one by March 31 and one by June 30, 2027. Their descriptions are identical and explicitly start the observation at each market's creation. The effective deadlines are 23:59 Eastern on each market's specified date. The June contract was created at 2026-12-23 17:49:37.537520 UTC and the March contract at 17:49:37.833406 UTC. Both trading openings were 17:49:47 UTC.

The v1 Workbench now shows why this direction is a rule-review candidate. The broader contract begins 0.295886 seconds before the narrower one and ends later. Both rules require physical custody under the same criminal process or transport criteria. This assessment awaits independent review, including disposition and fallback rules. A hypothetical first qualifying arrest on May 1 makes June YES and March NO. The reversed basket NO(June) + YES(March) then pays $0. The example is a counterexample to the reverse direction, with no assertion about any actual arrest.

Actual Chrome used the retained catalog to select the markets, read current Gamma rules and clarifications, saved both results, then reopened each after refresh. Both rules-only requests saved zero book records. A saved-history Chrome assertion reproduced an erroneous UTC clock labeled Eastern. The fixed page displayed 12:49 Eastern on December 23, with no new market requests. The checker rejects a changed rule version. This case is a separate political lead. It does not create a validated cross-market pricing cohort.

[Public market rules](https://polymarket.com/event/rahul-gandhi-arrested-byptptpt) · [Recorded versions, timestamps and study IDs](orbit-creation-window-2026-12-25.json).

```sh
python -m unittest discover -s tests -p test_creation_deadline.py -v
python scripts/check_dashboard.py --chrome-pipe --url http://127.0.0.1:8781 \
  --workbench-pair 8014134 8014132 --workbench-catalog --workbench-rules-only \
  --workbench-metadata --workbench-deadline creation-start
```

All three targeted checks exposed the missing rule path on baseline `d8c03bd` and passed after implementation. Browser reproduction requires an isolated local observer, the two public market entries in its catalog and network access to current official rules. If an upstream rule or clarification changes, the stored pins must be independently reviewed again before use.
