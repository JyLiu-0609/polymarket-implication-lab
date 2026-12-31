"""Replay fixed follow-up checks. Public projection contains no order books."""
from pathlib import Path
from collections import Counter
import argparse
import json
import math
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from polyarb.observation_window import audit, require, WINDOWS, TIMING
from polyarb.util import digest, epoch

REPORT=ROOT/'docs/acceptance/orbit-follow-windows-2026-12-26.json'
PLAN='dd78238435796a7bca18cfafbd7a7d0f68f963ea2edf2a31ffdd0f4996d7aeff'


def compact(rows):
    """Anonymized schedule inputs. Missing groups stay missing across both arms."""
    labels = {}
    def label(key):
        return labels.setdefault(key,len(labels)+1)
    result = []
    for r in rows:
        entry = dict(at=r['at'],requests=r['requests'],state=r['state'])
        if r['state']!='recorded':
            entry.update(reason=r['reason'])
        else:
            cohort = []
            for e in r['entries']:
                pair = tuple(sorted([e['a'],e['b']]))
                cohort.append([label(pair),label(e['group']) if e['group'] else None,e['initial'],e['priced_ticks']])
            entry.update(elapsed=r['elapsed'],covered=r['covered'],cohort=cohort)
        result.append(entry)
    return result


def compare_windows(projection):
    """Four checks in each arm. Unknown rows never become negative outcomes."""
    observations = []
    reasons = Counter()
    totals = Counter()
    for i,entry in enumerate(projection):
        require(type(entry['requests']) is int and entry['requests']>=0,'unknown_denominator')
        totals['requests'] += entry['requests']
        if entry['state']!='recorded':
            totals['unknown_requests'] += entry['requests']
            continue
        require(len(entry['elapsed'])==30 and len(entry['cohort'])==entry['requests']
                and all(math.isfinite(t) and 0<=t<=60 for t in entry['elapsed'])
                and all(t<u for t,u in zip(entry['elapsed'],entry['elapsed'][1:])), 'invalid_projection')
        for pair,group,why,slots in entry['cohort']:
            reasons[why]+=1
            if why not in TIMING:
                continue
            totals['timing_requests']+=1
            if slots is None:
                totals['unobserved_timing']+=1
                continue
            require(isinstance(slots,list) and sorted(set(slots))==slots
                    and all(type(j) is int and 1<=j<=30 for j in slots),'invalid_indices')
            observations.append((pair,group,why,slots,i))

    def summarize(indices):
        hits=set()
        delays=[]
        for index,(_,_,_,slots,i) in enumerate(observations):
            common=set(indices).intersection(slots)
            if common:
                hits.add(index)
                delays.append(projection[i]['elapsed'][min(common)-1])
        rows=[observations[j] for j in hits]
        return hits,dict(planned_checks=len(observations)*len(indices),priced=len(hits),
                         pairs=len({r[0] for r in rows}),groups=len({r[1] for r in rows if r[1] is not None}),
                         unknown_group=sum(r[1] is None for r in rows),
                         by_initial=dict(Counter(r[2] for r in rows)),
                         latest_first_hit=round(max(delays),3) if delays else None)
    a,early=summarize(WINDOWS['early'])
    b,spread=summarize(WINDOWS['spread'])
    both,full=summarize(range(1,31))
    return dict(requests=totals['requests'],unknown_requests=totals['unknown_requests'],
                recorded_rounds=sum(x['state']=='recorded' for x in projection),rounds=len(projection),
                requested_seconds=60*sum(x['state']=='recorded' for x in projection),
                observed_seconds=round(sum(x.get('covered',0) for x in projection),3),
                reasons=dict(reasons),timing_requests=totals['timing_requests'],
                unobserved_timing=totals['unobserved_timing'],compared=len(observations),
                early=early,spread=spread,all_ticks=full,gained=len(b-a),lost=len(a-b),
                shared=len(a&b),missed_by_both=len(both-a-b))


def replay(sample,plan):
    require(digest(plan)==sample['plan']==PLAN and plan['arms']==WINDOWS,'wrong_plan')
    records=sample['rows']
    require(len(records)==8 and len({x['summary']['id'] for x in records})==8,'wrong_cohort')
    times=[epoch(x['summary']['at']) for x in records]
    if sample['stage']=='confirm':
        require(times==sorted(times) and all(not x['run'] or epoch(x['run']['started_at'])>epoch(plan['at'])
                for x in records),'not_later')
    else:
        require(sample['stage']=='first' and times==sorted(times,reverse=True)
                and max(times)<=epoch(plan['at']),'wrong_baseline')
    projection=compact([audit(**x) for x in records])
    return dict(digest=digest(sample),frozen_at=sample['frozen_at'],projection=projection,
                result=compare_windows(projection))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path,help='local archived sample directory')
    args=parser.parse_args()
    data=json.loads(REPORT.read_text())
    require(digest(data['plan'])==PLAN and data['plan']['arms']==WINDOWS,'plan_mismatch')
    for stage in ('first','confirm'):
        item=data[stage]
        require(len(item['projection'])==8 and compare_windows(item['projection'])==item['result'],
                'summary_mismatch')
        print(stage,'projection matches the published counts')
        if args.source_dir:
            sample=json.loads((args.source_dir/(stage+'.local.json')).read_text())
            require(sample['stage']==stage and replay(sample,data['plan'])==item,'trace_mismatch')
            print(stage,'verified the saved tick summaries and assignments')


if __name__=='__main__':
    main()
