# Cross-event prerequisites · December 26, 2026

**Keep this as a separate search option.** At 24 deterministic checks per arm the addition reached five more event IDs but three fewer directions where all constituent events were absent from the previous local archive. Both arms selected the same previously known conditional proof. No new proof, pricing sample or evidence of profit. Independent review pending at `66945d51c2637265a23412a9545170927abad791`.

|As of (Taipei)|Rolling pool|Seen in 300 s|Eligible|Baseline directions|Prerequisite matches (outside baseline)|Selected leads|
|---|---:|---:|---:|---:|---:|---:|
|A · 14:41:04|10,000|3,219|1,349|6,410|12 (7)|5|
|B · 14:48:10|10,616|2,843|842|4,369|2 (1)|0|

Public-market metadata from two read transactions on one active collector. The publication times refer to the latest complete runs used for configuration. The pool moves separately. We checked rule version, retrieval time and eligibility (including $100 liquidity). The [projection](orbit-prerequisites-2026-12-26.json) breaks down first exclusion reasons. The two eligible lists shared 97 market IDs. Pool age measures metadata, not book freshness. Neither list estimates the whole market.

A informed the design. Before opening B we fixed the protocol, reader and selector (SHA-256 of `polyarb/prerequisites.py` was `03a4b3211fa9a94b3c5486a40e4cc63b6e51891fe132a84c6a4089794479a657` at 14:45:35). B is one later read with identical configuration, not a full day or independent replication.

Both arms take up to 12 directions per read. C uses the ordinary template retrieval order without later study extensions. P first looks for matched subject and positive rule clauses across distinct events, preferring equal cutoff dates, then fills from C. Both exclude queued directional rule versions, previous quoted pairs in either orientation and constituent event IDs in the collector's recorded groups. Use each event ID once per arm across A and B, with an additional limit of one matched prerequisite per subject and kind. Count overlap with a separate frozen 191-entry research index. Search space and CPU cost differ, the check budgets match. Outside means missing from the entire baseline direction list in that read.

|Arm|Checks|Event IDs|IDs absent in prior index|Checks with all IDs absent|Outside directions selected|Conditional proofs|
|---|---:|---:|---:|---:|---:|---:|
|C|24|24|22|22|0|1|
|P|24|29|24|19|2|1|

P added five pending leads to a separate copy of the archive (191 to 196). Two concern playoff advancement, two token valuation versus launch and one IPO valuation versus listing. Both outside directions concern tokens. B matched two raw directions, both using event IDs already selected in A. Distinct teams can share a round's event ID, and one company can have several IDs. Neither ID counts nor fresh directions establish economic independence. No AI calls or order books. The proof shared by both arms concerns an already studied revenue threshold. A template result alone cannot authorize a forward trial.

## Verify

Recount the pseudonymous projection from the repository root. Direction labels represent specific rules. This allows counting and checking overlap only. Original market texts, source databases and the queue are local. Rebuilding selection requires the original inputs.

```sh
python3 - <<'PY'
import json
d=json.load(open('docs/acceptance/orbit-prerequisites-2026-12-26.json'))
seen=set(d['prior_members'])
for name in ('control','proposed'):
    rows=[r for b in d['snapshots'] for r in b['selected'][name]]
    ids=[x for r in rows for x in r['members']]
    assert len(ids)==len(set(ids))
    print(name,len(rows),len(ids),len(set(ids)-seen),
          sum(not seen.intersection(r['members']) for r in rows),
          sum(r['outside'] for r in rows),
          [r['direction_version'] for r in rows if r['status']=='proven'])
PY
python3 -m unittest discover -s tests -p 'test_prerequisites.py' -v
python3 scripts/discover_prerequisites.py --collector "$COLLECTOR"
```

The last command previews your **current** existing collector without accessing the network. To append only pending leads, add `--workspace "$ISOLATED_INDEX"` pointing to a separate local research directory. The archive remembers saved prerequisite subjects and members. A preview alone has no archive memory. Neither operation starts feed monitoring. No automatic collector change.

In an observer serving that index, open 候选档案 → 来源 → 跨事件前置条件. Inspect dates, exception questions and both texts, then carry the direction to the workbench. The original isolated index supported `python3 scripts/check_dashboard.py --chrome-pipe --url "$URL" --prerequisite-cases`. Chrome opened three actual records and preserved the token pair's order in the workbench (11 GET requests). No quotes requested. An initially failing regression counted one business under two pairs of event IDs. The subject cap reduced it from two to one. Re-import added zero records. Full local suite, clean wheel and HTTP checks passed. Do not broaden this ranking on the present evidence.
