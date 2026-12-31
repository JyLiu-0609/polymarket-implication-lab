"""Check marginal pair coverage in the two previously frozen follow-up windows."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from polyarb.observation_window import add_prior, audit, require, WINDOWS, TIMING
from polyarb.util import digest
from scripts.replay_follow_windows import REPORT, replay

PRIOR = REPORT.with_name('orbit-prior-prices-2026-12-26.json')
SOURCE = '7cbb9ffb067fa7a75afc00c939cca520096a4b5d637444958a5900d68544fab1'


def extract(path, data):
    """Use published summaries only. Rebuild a transient read model without a live writer."""
    from contextlib import nullcontext
    from types import SimpleNamespace
    day=json.loads((path/'prior.local.json').read_text())
    require(len(day)==1432 and digest(day)==SOURCE,'different_summary_prefix')
    by_id={x['id']:x for x,_ in day}
    require(len(by_id)==len(day),'repeated_summary')
    targets=[]
    for stage in ('first','confirm'):
        s=json.loads((path/(stage+'.local.json')).read_text())
        require(s['stage']==stage and replay(s,data['plan'])==data[stage],'wrong_cohort')
        for x in s['rows']:
            r=audit(**x)
            full=by_id[r['id']]
            require(full['checks']==x['summary']['checks'] and full['at']==r['at']
                    and full['survey']['started']==x['run']['started_at'],'missing_binding')
            targets.append(dict(r,scan_start=x['run']['started_at']))
    db=sqlite3.connect(':memory:')
    try:
        db.execute('CREATE TABLE objects (kind,key,updated REAL,body)')
        db.executemany('INSERT INTO objects VALUES (?,?,?,?)',
                       [('scout_round',x['id'],t,json.dumps(x)) for x,t in day])
        add_prior(SimpleNamespace(connect=lambda:nullcontext(db)),targets)
    finally:
        db.close()
    rows=[]
    for r in targets:
        require(r['history']['state']=='recorded','history_unavailable')
        subset=[]
        for i,e in enumerate(r['entries']):
            if e['initial'] in TIMING and e['priced_ticks']:
                a,b,topic,g,*_=by_id[r['id']]['survey']['rows'][i]
                require(sorted((e['a'],e['b']))==[a,b] and e['group']==g,'wrong_pair')
                p=e['prior']
                subset.append([i,topic,p['attempts'],p['priced'],p['today'],p['group_priced']])
        rows.append(dict(at=r['at'],earlier=r['history']['rounds'],matches=subset))
    return rows


def summarize(rows,data):
    """Count requests against the factual prefix, not simulated policy feedback."""
    expected=data['first']['projection']+data['confirm']['projection']
    require(len(rows)==len(expected)==16,'wrong_round_count')
    total={key:Counter() for key in ('shared','spread_only','early_only','neither')}
    for r,c in zip(rows,expected):
        require(r['at']==c['at'] and r['earlier']>0,'wrong_round')
        wanted=[i for i,(_,_,why,ticks) in enumerate(c['cohort']) if why in TIMING and ticks]
        require([x[0] for x in r['matches']]==wanted,'missing_match')
        for i,topic,attempts,priced,today,group in r['matches']:
            require(all(type(x) is int for x in (attempts,priced,today))
                    and 0<=today<=priced<=attempts<=r['earlier']
                    and (group is None or type(group) is bool),'invalid_prior')
            ticks=set(c['cohort'][i][-1])
            a=bool(ticks.intersection(WINDOWS['early']))
            b=bool(ticks.intersection(WINDOWS['spread']))
            lane='shared' if a and b else 'spread_only' if b else 'early_only' if a else 'neither'
            counts=total[lane]
            counts['requests']+=1
            counts['previously_priced' if priced else 'only_blocked' if attempts else 'not_seen']+=1
            counts['already_priced_today']+=int(today>0)
            counts['group_unknown' if group is None else 'group_priced' if group else 'group_without_price']+=1
            counts['topic_'+topic]+=1
            if attempts and not priced:
                counts['only_blocked_'+topic]+=1
    return {k:dict(v) for k,v in total.items()}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path)
    args=parser.parse_args()
    data=json.loads(REPORT.read_text())
    saved=json.loads(PRIOR.read_text())
    require(saved['prefix']==SOURCE and saved['windows']==digest(data),'changed_inputs')
    require(summarize(saved['rows'],data)==saved['results'],'wrong_counts')
    if args.source_dir:
        require(extract(args.source_dir,data)==saved['rows'],'mismatched_prior')
        print('Reconstructed from 1,432 saved summaries and both recorded cohorts')
    print(json.dumps(saved['results'],indent=2))
