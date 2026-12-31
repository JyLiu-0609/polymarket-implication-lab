"""Offline, equal review slots. Does not contact markets, assign jobs or admit directions."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.audit import retrieve
from polyarb.deadline_windows import scan,allocate
from polyarb.market_catalog import connection, unpack
from polyarb.rule_comparison import fields
from polyarb.coverage import sector
from polyarb.util import digest, load_config,epoch

SLOTS=12


def compare(db):
    study=scan(db)
    active=[unpack(x) for x in db.execute("SELECT body FROM markets WHERE status='eligible' ORDER BY id")]
    ranked,_=retrieve(active,load_config(),templates=True)
    rows=study['rows']
    arm=allocate(rows,ranked,SLOTS)
    index={(p['a'],p['b']) for p in ranked}
    pool=[r for r in rows if r['state'] in ('nested_time_only','history_needed','read_terms')]
    # Same identifiers alone cannot establish version equality.
    matched=set()
    for item in db.execute('SELECT body FROM nominations'):
        stored=json.loads(item['body'])
        a,b=stored['markets']
        key=(a['id'],b['id'])
        if (key==(stored['candidate']['a'],stored['candidate']['b']) and
                all(m['id'] in study['markets'] and digest(fields(m))==digest(fields(study['markets'][m['id']]))
                    for m in (a,b))):
            matched.add(key)
    gaps=[epoch(r['gap'][1])-epoch(r['gap'][0]) for r in pool if r['gap']]
    def summary(records):
        return dict(pairs=len(records),events=len({r['event'] for r in records}),
                    states=dict(Counter(r['state'] for r in records)),
                    retained_same_fields=sum((r['a'],r['b']) in matched for r in records),
                    retained_same_ids=sum(bool(r['nominations']) for r in records),
                    reverse_only=sum(not r['nominations'] and bool(r['opposite']) for r in records))
    def selected(key):
        group=[rows[i] for i in arm[key]]
        return dict(summary(group),title_topics=dict(Counter(sector(study['markets'][r['a']]) for r in group)),
                    directions=[[p['a'],p['b'],p['event'],p['state']] for p in group])
    return dict(scope='stored eligible catalog, identical event and body, different deadlines',
                inventory=digest([[r['id'],r['status'],sha256(r['body']).hexdigest()]
                                 for r in db.execute('SELECT id,status,body FROM markets ORDER BY id')]),
                nominations=digest([list(r) for r in db.execute('SELECT key,status,body FROM nominations ORDER BY key')]),
                historical_gaps=dict(count=len(gaps),at_most_one_second=sum(g<=1 for g in gaps),
                                     at_most_one_minute=sum(g<=60 for g in gaps),over_day=sum(g>86400 for g in gaps)),
                catalog=study['total'],eligible=study['eligible'],unusable=study['skipped'],
                markets=len(study['markets']),all_pairs=summary(rows),screened=summary(pool),
                retrieved=arm['retrieved'],both_directions=sum((r['a'],r['b']) in index and
                (r['b'],r['a']) in index for r in pool),limit=SLOTS,remaining=len(arm['waiting']),
                ordinary=selected('ordinary'),event_first=selected('event_first'),pricing=None,
                checks='historical retrieval replay only, no model, independent proof or book requests')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('catalog',type=Path)
    with connection(parser.parse_args().catalog,readonly=True) as db:
        print(json.dumps(compare(db),sort_keys=True,indent=2))
