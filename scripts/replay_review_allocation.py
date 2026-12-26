"""Reproduce equal-count allocations on the saved, ordered review pools."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from polyarb.review_window import STAGES, checked, compare, require, SLOTS, pending_groups, without_slot
from polyarb.util import digest, epoch

REPORT=ROOT/'docs/acceptance/orbit-review-allocation-2026-12-26.json'
PLAN='f679c75debe8be9b53e7ae955dffc7f9c4757bb5d78d124565f2e0a21ea35796'


def project(sample,plan):
    """Number keys, pairs and exact group labels consistently within each cohort."""
    require(digest(plan)==PLAN==sample['plan'] and SLOTS==48,'plan_changed')
    stage=sample['stage']
    records=sample['rows']
    require(stage in ('first','later') and len(records)==(8 if stage=='first' else 6)
            and len({x['id'] for x in records})==len(records),'unexpected_sample')
    versions,pairs,groups={},{},{}
    rows=[]
    previous=0
    for x in records:
        require(previous<epoch(x['started'])<=x['published']<=epoch(sample['at']),'noncausal_order')
        require((epoch(x['started'])>epoch(plan['at']))==(stage=='later'),'overlapping_selection')
        items=checked(x)
        previous=x['published']
        entries=[]
        for key,pair,group,temporary,proved,status in items:
            version=versions.setdefault(key,len(versions)+1)
            pid=pairs.setdefault(pair,len(pairs)+1)
            gid=groups.setdefault(group,len(groups)+1) if group else None
            entries.append([version,pid,gid,temporary,proved,status])
        rows.append(dict(start=x['started'],at=x['at'],published=previous,items=entries,
                         no_slot=without_slot(x['run'])))
    pending,_=pending_groups([x['items'] for x in rows],[x['no_slot'] for x in rows])
    return dict(digest=digest(sample),frozen_at=sample['at'],rows=rows,pending=pending,
                results=compare([x['items'] for x in rows]))


def verify(data,source=None):
    plan=data['plan']
    require(digest(plan)==PLAN and SLOTS==48,'plan_changed')
    previous=0
    for stage,n in (('first',8),('later',6)):
        cohort=data[stage]
        rows=cohort['rows']
        require(len(rows)==n,'missing_sample')
        identity={}
        for x in rows:
            require(previous<epoch(x['start'])<=epoch(x['at'])<=x['published']<=epoch(cohort['frozen_at'])
                    and (epoch(x['start'])>epoch(plan['at']))==(stage=='later'),'changed_order')
            previous=x['published']
            seen=set()
            for key,pair,group,temporary,proved,status in x['items']:
                require(all(type(i) is int and i>=1 for i in (key,pair))
                        and (group is None or type(group) is int and group>0)
                        and type(temporary) is bool and type(proved) is bool
                        and key not in seen and identity.setdefault(key,pair)==pair
                        and status in STAGES and (proved or status=='unrequested'),'invalid_projection')
                seen.add(key)
        require(compare([x['items'] for x in rows])==cohort['results'],'different_result')
        require(pending_groups([x['items'] for x in rows],[x['no_slot'] for x in rows])[0]
                ==cohort['pending'],'changed_pending')
        if source:
            local=json.loads((source/(stage+'.local.json')).read_text())
            require(local['stage']==stage and project(local,plan)==cohort,'source_mismatch')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',type=Path)
    args=parser.parse_args()
    data=json.loads(REPORT.read_text())
    verify(data,args.source_dir)
    for stage in ('first','later'):
        print(stage,json.dumps(data[stage]['results'],sort_keys=True),data[stage]['pending'])
