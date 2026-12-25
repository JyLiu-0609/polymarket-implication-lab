"""Independent, read-only audit of one frozen schedule. No service or schema initialization."""
import argparse
import json
import sqlite3
import zlib
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('directory',type=Path)
args=p.parse_args()
path=(args.directory/'lab.sqlite3').resolve()
db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
db.execute('BEGIN')


def objects(kind):
    return {k:json.loads(v) for k,v in db.execute('SELECT key,body FROM objects WHERE kind=?',(kind,))}


def healthy(tick):
    x=tick['stream']
    if x.get('state')!='connected' or not x.get('connection_session'):
        return False
    stamp=datetime.fromisoformat(x['updated_at']).timestamp()
    return -2<=tick['at']-stamp<=35


now=datetime.now(timezone.utc)
plan=objects('worker')['plan']
pulse=objects('worker').get('pulse',{})
slots=objects('measurement_slot')
rounds=objects('scout_round')
observations=Counter()
decisions=Counter()
timing=Counter()
issues=[]
missing=0
checked=0
totals=Counter()
for slot in slots.values():
    rid=slot.get('run')
    if not rid:
        issues.append([slot['slot'],'no_final_publication',slot.get('failure')])
        continue
    summary=rounds[rid]
    for key in ('first','repeat','first_groups','valid','positive','trades'):
        totals[key]+=summary[key]
        if slot[key]!=summary[key]:
            issues.append([slot['slot'],'inconsistent_count',key])
    stream=summary['stream']
    left=plan['start']+slot['slot']*plan['period']
    right=min(plan['end'],left+plan['period'])
    observations.update(stream.get('observations',{}))
    decisions.update(summary.get('blocked',{}))
    intervals=stream.get('verified_intervals',[])
    priceable=stream.get('priceable_intervals',[])
    for label,windows in [('verified',intervals),('priceable',priceable)]:
        prior=left
        for a,b in windows:
            if a<prior or not 0<b-a<=4 or (label=='priceable' and [a,b] not in intervals):
                issues.append([slot['slot'],'invalid_interval',label])
            timing[label]+=max(0,min(b,right)-max(left,a))
            prior=b
    ticks=sorted([json.loads(zlib.decompress(row[0])) for row in db.execute(
        "SELECT body FROM scout_cache WHERE run=? AND kind='discovery_tick'",(rid,))],key=lambda t:t['at'])
    if not ticks and stream.get('ticks',0):
        missing+=1
        if rid not in objects('eviction'):
            issues.append([slot['slot'],'missing_unexplained_ticks'])
        continue
    if len(ticks)!=stream.get('ticks',0):
        issues.append([slot['slot'],'tick_count_mismatch'])
    fresh,priced=[],[]
    for a,b in zip(ticks,ticks[1:]):
        if not (healthy(a) and healthy(b) and 0<b['at']-a['at']<=4
                and a['stream']['connection_session']==b['stream']['connection_session']):
            continue
        fresh.append([a['at'],b['at']])
        def valid(t):
            return {r['id'] for r in t['rows'] if r.get('synchronized') and 'best' in r}
        if valid(a)&valid(b):
            priced.append(fresh[-1])
    if fresh!=intervals or priced!=priceable:
        issues.append([slot['slot'],'recomputed_interval_mismatch'])
    checked+=len(ticks)
if set(rounds)-{row.get('run') for row in slots.values()}:
    issues.append(['publication_without_slot_receipt'])
print(json.dumps(dict(as_of=now.isoformat(),scheduled=plan['end']-plan['start'],
    elapsed=min(plan['end'],now.timestamp())-plan['start'],runtime=pulse.get('runtime'),
    requested=plan['slots']*plan['window'],verified=timing['verified'],priceable=timing['priceable'],
    ticks_rechecked=checked,evicted_rounds=missing,complete_rounds=len(rounds),totals=totals,
    initial_blocked=decisions,observations=observations,issues=issues),indent=2))
db.close()
if issues:
    raise SystemExit(1)
