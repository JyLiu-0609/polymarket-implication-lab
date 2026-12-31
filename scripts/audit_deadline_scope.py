"""Recheck only the already retained groups that lacked slots in every visit."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.markets import rule_hash
from polyarb.review_window import checked, deadline_detail, pending_groups, without_slot, require
from scripts.replay_review_allocation import verify, REPORT


def classify(records,markets):
    pools=[checked(x) for x in records]
    _,groups=pending_groups(pools,[without_slot(x['run']) for x in records])
    seen=set()
    stats=Counter()
    labels=set()
    matched=set()
    gaps=[]
    late=0
    for r in records:
        for c in r['run']['candidates']:
            if c['family'] not in groups or c['queue_key'] in seen:
                continue
            seen.add(c['queue_key'])
            pair=[]
            for leg in ('a','b'):
                key=c['rule_hash_'+leg]
                m=markets.get(key)
                if not m or m.get('id')!=c[leg] or rule_hash(m)!=key:
                    break
                pair.append(m)
            if len(pair)!=2:
                stats['unavailable']+=1
                continue
            d=deadline_detail(*pair)
            if not d:
                stats['no_hint']+=1
                continue
            labels.add(c['family'])
            stats[d['window']]+=1
            late+=int(d.get('late_confirmation') is True)
            if d['window'] in ('contained','ends_later','earlier_start'):
                matched.add(c['family'])
            if d['window']=='earlier_start':
                gaps.append(d['gap_us'])
    require(len(seen)==sum(stats.values()),'unbalanced')
    return dict(groups=len(groups),versions=len(seen),hint_groups=len(labels),explicit_groups=len(matched),
                three_day_hits=late,categories=dict(sorted(stats.items())),gap_microseconds=sorted(gaps))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path,required=True)
    path=parser.parse_args().source_dir
    verify(json.loads(REPORT.read_text()),path)
    markets=json.loads((path/'market-versions.local.json').read_text())
    for stage in ('first','later'):
        records=json.loads((path/(stage+'.local.json')).read_text())['rows']
        print(stage,json.dumps(classify(records,markets)))
