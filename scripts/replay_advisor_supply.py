"""Recount pre-refresh discovery supply without making network or model calls."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from polyarb.util import dec, digest, epoch
from polyarb.observation_window import require

SAMPLE=ROOT/'docs/acceptance/orbit-advisor-supply-2026-12-26.json'
LOCAL='2f3765d39def271615da3d256b97eda3282de1957aaefbc0044d883513648d15'
FROZEN='9c93419b95ee09bfb8da821689093a0114c373fc79b33d705494347359a9057f'


def project(sample):
    """Only relative order, equality codes, source, domain and age classes leave the archive."""
    require(digest(sample)==LOCAL,'source_changed')
    old=Counter(e for r in sample['history'] for e in r['events'])
    used={h for r in sample['history'] for h in r['template_ids']}
    markets=sample['corpus']+sample['catalog']
    original={m['id'] for m in sample['corpus']}
    require(len({m['id'] for m in markets})==len(markets),'overlapping_catalog')
    events,templates={},{}
    def rank(m):
        return old[m['e']],m['label'] is None,-dec(m['liq']),m['id']
    rows=[]
    for m in sorted(markets,key=rank):
        event=events.setdefault(m['e'],len(events))
        title=templates.setdefault(m['t'],len(templates))
        age=None if not m.get('at') else int((sample['when']-epoch(m['at']))//86400)
        require(age is None or age>=0,'future_row')
        rows.append([event,title,m['id'] not in original,m['e'] in old,m['t'] in used,
                     m['label'] or 'unknown',age])
    return dict(collector=sample['source'],additional=sample['extra'],minimum=sample['probe']['minimum'],
                rows=rows)


def bounds(data,expand=False,prefilter=False):
    inputs=[r for r in data['rows'] if expand or not r[2]]
    fresh=[r for r in inputs if not (r[3] or r[4])]
    chosen=[]
    events,templates=set(),set()
    for row in fresh if prefilter else inputs:
        e,t,_,seen,used,_,_=row
        if e in events or t in templates:
            continue
        events.add(e)
        templates.add(t)
        if not (seen or used):
            chosen.append(row)
    maximum=min(len({r[0] for r in fresh}),len({r[1] for r in fresh}))
    return dict(retained=data['collector']+(data['additional'] if expand else 0),
                eligible=len(inputs),novel_rows=len(fresh),upper_bound=maximum,
                selected=len(chosen),shortfall=max(0,data['minimum']-len(chosen)),
                from_catalog=sum(x[2] for x in chosen),domains=dict(Counter(x[5] for x in chosen)),
                whole_days_old=dict(Counter(str(x[6]) for x in chosen)))


def replay(data):
    require(digest(data)==FROZEN,'modified_input')
    return dict(archived_order=bounds(data),exclude_before_ranking=bounds(data,prefilter=True),
                expanded=bounds(data,expand=True),expanded_prefilter=bounds(data,True,True))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path,help='optional local sealed projection directory')
    args=parser.parse_args()
    data=json.loads(SAMPLE.read_text())
    if args.source_dir:
        sample=json.loads((args.source_dir/'study.local.json').read_text())
        require(project(sample)==data,'wrong_projection')
    print(json.dumps(replay(data),indent=2))
