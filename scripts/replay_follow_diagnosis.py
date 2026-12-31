"""Audit existing 30-check windows. No network or changes to follow scheduling."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from polyarb.observation_window import audit, require, PRICED, TIMING
from polyarb.util import digest, epoch

REPORT=ROOT/'docs/acceptance/orbit-follow-diagnosis-2026-12-26.json'
PLAN='c30181c356cd5995503134be77c7f468399a5e0c8818a6a62edd89caaa0b814d'


def pattern(counts):
    if counts is not None:
        return ('neither','one','both')[sum(x>0 for x in counts)]


def project(sample):
    """Keep the original request order. Use anonymous pair/group numbers within a block."""
    labels={}
    def label(key):
        return labels.setdefault(key,len(labels)+1)
    result=[]
    for raw in sample['rows']:
        r=audit(raw['summary'],raw['run'],raw['ticks'])
        group=dict(at=r['at'],requests=r['requests'],state=r['state'])
        result.append(group)
        if r['state']!='recorded':
            group.update(reason=r['reason'])
            continue
        rows=[]
        for x in r['entries']:
            item=[label(tuple(sorted((x['a'],x['b'])))),label(x['group']) if x['group'] else None,x['initial']]
            d=x['diagnosis']
            if not d:
                label_status='unknown' if x['initial'] in TIMING else 'direct' if x['initial'] in PRICED else 'other'
                rows.append(item+[None,None,label_status,None,None])
                continue
            early=None if d['early'] is None else sum(v>0 for v in d['early'])
            reason=None
            if d['stage']=='synchronized_unpriced':
                reason=x['observations'][d['synchronized_ticks'][0]-1]
            rows.append(item+[early,next(iter(x['priced_ticks']),None),d['stage'],reason,pattern(d['changes'])])
        group.update(rows=rows,covered=r['covered'])
    return result


def summarize(rounds):
    """Pick on the prefix only. Charge all remaining slots even after a later hit."""
    stages=Counter()
    causes=Counter()
    unrecovered=Counter()
    paths={}
    hits={'ordered':set(),'activity':set(),'full':set()}
    unknown=checks=eligible=early_hits=0
    seconds=0.
    for n,r in enumerate(rounds):
        require(type(r['requests']) is int and r['requests']>=0,'bad_requests')
        if r['state']=='unknown':
            unknown+=r['requests']
            continue
        require(r['state']=='recorded' and len(r['rows'])==r['requests'] and 0<=r['covered']<=60,'bad_round')
        seconds+=r['covered']
        prefix={}
        for i,(pair,group,reason,activity,tick,stage,block,changed) in enumerate(r['rows']):
            require(type(pair) is int and pair>0 and (group is None or type(group) is int and group>0),'bad_labels')
            require(activity is None or type(activity) is int and 0<=activity<=2,'bad_activity')
            require((tick is not None)==(stage=='priced') and
                    (tick is None or type(tick) is int and 1<=tick<=30),'bad_hit')
            require(bool(block)==(stage=='synchronized_unpriced') and changed in (None,'both','one','neither'),'bad_evidence')
            if reason not in TIMING or stage=='unknown':
                expected='unknown' if reason in TIMING else 'direct' if reason in PRICED else 'other'
                require(stage==expected and activity is None and changed is None,'bad_stage')
                if stage=='unknown':
                    unknown+=1
                else:
                    stages[stage]+=1
                continue
            require(stage in ('priced','synchronized_unpriced','no_sync'),'bad_stage')
            stages[stage]+=1
            if block:
                causes[block]+=1
            if stage=='no_sync':
                unrecovered[changed or 'unknown']+=1
            key=(n,i)
            paths[key]=(pair,group)
            eligible+=1
            if tick:
                hits['full'].add(key)
            if tick and tick<=5:
                hits['ordered'].add(key)
                hits['activity'].add(key)
                early_hits+=1
            else:
                prefix[key]=activity or 0
        order=list(prefix)[:4]
        activity_order=sorted(prefix,key=prefix.get,reverse=True)[:4]
        for name,selection in [('ordered',order),('activity',activity_order)]:
            hits[name].update(hits['full'].intersection(selection))
        checks+=len(order)*25
    def metrics(keys):
        groups={paths[k][1] for k in keys}
        return dict(hits=len(keys),pairs=len({paths[k][0] for k in keys}),groups=len(groups-{None}),
                    missing_group_hits=sum(paths[k][1] is None for k in keys))
    return dict(requests=sum(r['requests'] for r in rounds),eligible=eligible,unknown=unknown,
                recorded_seconds=round(seconds,3),stages=dict(stages),first_block_after_sync=dict(causes),
                changed_legs_without_sync=dict(unrecovered),early_hits=early_hits,
                assigned_per_arm=checks+5*eligible,all_checks=30*eligible,
                only_activity=len(hits['activity']-hits['ordered']),only_ordered=len(hits['ordered']-hits['activity']),
                **{name:metrics(keys) for name,keys in hits.items()})


def verify(doc):
    """Recompute every assignment, including the subsequent block and its denominator."""
    require(digest(doc['plan'])==PLAN,'unexpected_plan')
    blocks=doc['blocks']
    require(set(blocks)=={'archive_1','archive_2','recent','subsequent'},'missing_block')
    seen=set()
    for key,block in blocks.items():
        later=key=='subsequent'
        rows=block['rounds']
        require(len(rows)==block['rows_checked']==(4 if later else 8),'missing_round')
        previous=epoch(doc['plan']['at'])
        for row in rows:
            at=epoch(row['at'])
            require(at not in seen,'repeated_round')
            seen.add(at)
            if later:
                require(previous<epoch(row['survey_started'])<=at,'wrong_check_window')
                previous=at
            else:
                require(at<epoch(doc['plan']['at']),'wrong_archive_window')
        require(summarize(rows)==block['result'],'aggregate_mismatch')
    clocks=doc['clock_audit']
    totals=Counter()
    for round_data,check in zip(blocks['subsequent']['rounds'],clocks['rounds'],strict=True):
        if check['state']=='unknown':
            require('counts' not in check and check['reason'],'bad_unknown')
            continue
        require(check['state']=='matched' and check['at']==round_data['at'] and
                check['requests']==summarize([round_data])['eligible'],'wrong_clock_round')
        counts=check['counts']
        require(set(counts)<={'exchange_only','arrival_only','both','within_limits','old_on_receipt','aged_after_receipt'}
                and all(type(k) is int and k>=0 for k in [*counts.values(),check['without_clock']])
                and sum(counts.values())+check['without_clock']==30*check['requests'],'bad_clock_counts')
        first=check['first_pair_reference']
        legs,old=check['distinct_leg_refs'],check['leg_old']
        require(first.keys()<=counts.keys() and all(type(v) is int and 0<v<=counts[k] for k,v in first.items())
                and type(old) is int and type(legs) is int and 0<=old<=legs<=2*sum(first.values())
                and bool(legs)==bool(counts)==bool(first),'invalid_distinct_counts')
        totals.update(counts)
    require(dict(totals)==clocks['total'],'bad_clock_total')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report',type=Path,nargs='?',default=REPORT)
    doc=json.loads(parser.parse_args().report.read_text())
    verify(doc)
    for key,block in doc['blocks'].items():
        print(key,json.dumps(block['result'],sort_keys=True))


if __name__=='__main__':
    main()
