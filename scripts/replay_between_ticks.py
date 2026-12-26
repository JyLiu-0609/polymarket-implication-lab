"""Four consecutive published follow rounds. No private tape or market IDs in the report."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.follow_clocks import replay
from polyarb.observation_window import require
from polyarb.store import Store
from polyarb.util import epoch


def cohort(rows, since):
    records = sorted(rows,key=lambda r:epoch(r['at']))
    require(records and epoch(records[0]['at'])<=epoch(since),'prior_boundary_not_retained')
    selected = [r for r in records if epoch(r['at'])>epoch(since)][:4]
    require(len(selected)==4,'window_in_progress')
    require(len({r['id'] for r in selected})==len({epoch(r['at']) for r in selected})==4,
            'ambiguous_publications')
    return selected


def encode(row):
    # - excluded, . neither, = both, + earlier only, x periodic only.
    slots = ['-']*29
    for tick,base,early,fired,moved in row['checks']:
        require(2<=tick<=30 and slots[tick-2]=='-' and (not moved or fired)
                and (moved or base==early),'invalid_choice')
        slots[tick-2] = '.+x='[2*base+early]
    return ''.join(slots)


def recount(paths):
    require(all(isinstance(s,str) and len(s)==29 and set(s)<=set('-.=+x') for s in paths),
            'invalid_path')
    chars = Counter(''.join(paths))
    count = 29*len(paths)-chars['-']
    require(count>0,'no_comparable_intervals')
    base = {i for i,s in enumerate(paths) if set(s)&set('=x')}
    early = {i for i,s in enumerate(paths) if set(s)&set('=+')}
    return dict(intervals=count,periodic=chars['=']+chars['x'],earlier=chars['=']+chars['+'],
                wins=chars['+'],losses=chars['x'],periodic_requests=len(base),earlier_requests=len(early),
                matched_requests=sum(set(s)!={'-'} for s in paths),added_requests=len(early-base),
                lost_requests=len(base-early))


def inspect(store,r):
    obs = r['stream']
    entry = dict(at=r['at'],stream=obs['state'],requests=len(r['checks']),first=r['first'],repeat=r['repeat'],
                 requested_seconds=obs.get('requested_seconds'),observed_seconds=obs.get('covered_seconds'),
                 initial_and_recovered_priced=r['valid'],positive=r['positive'])
    raw = replay(store,r['id'])
    detail = raw.get('between',{})
    if raw['state']!='matched' or detail.get('state')!='matched':
        return dict(entry,state='unknown',reason=raw.get('reason') or detail.get('reason','no_intervals'))
    require(raw['at']==r['at'] and detail['delay_ms']==100,'wrong_clock_source')
    paths = [encode(x) for x in detail['rows']]
    measured = recount(paths)
    require(all(detail[k]==v for k,v in measured.items()),'recount_error')
    return dict(entry,state='matched',paths=paths,counts=measured,max_age=raw['max_age'],
                max_skew=raw['max_skew'],excluded=detail['excluded'],pair_seconds=detail['pair_seconds'],
                advanced=detail['advanced'],triggered=detail['triggered'])


def verify(report):
    rows=report['rounds']
    require(len(rows)==4 and report['delay_ms']==100 and
            all(epoch(a)<epoch(b['at']) for a,b in zip([report['after']]+[r['at'] for r in rows[:-1]],rows)),
            'wrong_cohort')
    matched = [x for x in rows if x['state']=='matched']
    for x in rows:
        require(x['requests']==x['first']+x['repeat'] and x['state'] in ('unknown','matched'),'invalid_totals')
        if x['state']=='unknown':
            require(x.get('reason') and 'paths' not in x and 'counts' not in x,'unknown_with_claim')
            continue
        counts = recount(x['paths'])
        require(len(x['paths'])<=x['requests'] and counts==x['counts'] and
                all(type(n) is int and n>=0 for n in x['excluded'].values()) and
                sum(x['excluded'].values())+counts['intervals']==29*len(x['paths']) and
                counts['wins']+counts['losses']<=x['advanced']<=x['triggered']<=counts['intervals'],
                'wrong_interval_counts')
    return dict(rounds_verified=len(matched),unverified=4-len(matched),
                matched_subset=recount([s for x in matched for s in x['paths']]) if matched else None)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--verify',type=Path,help='check aggregate arithmetic on anonymous interval paths only')
    p.add_argument('--collector',type=Path)
    p.add_argument('--after')
    args=p.parse_args()
    if args.verify:
        print(json.dumps(verify(json.loads(args.verify.read_text())),indent=2))
        return
    if not args.collector or not args.after:
        p.error('specify --collector and --after, or --verify')
    store=Store.readonly(args.collector)
    with store.snapshot() as view:
        frozen=cohort(view.all('scout_round',limit=32),args.after)
    report=dict(after=args.after,delay_ms=100,rounds=[inspect(store,r) for r in frozen])
    verify(report)
    print(json.dumps(report,indent=2,sort_keys=True))


if __name__=='__main__':
    main()
