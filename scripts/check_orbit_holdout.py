"""Screen a frozen catalog for a new matched quote study without contacting markets."""
import argparse
from collections import Counter, defaultdict
from itertools import permutations
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.coverage import events, sector
from polyarb.expanded import predicate
from polyarb.logic import deterministic_review
from polyarb.markets import eligibility, rule_hash
from polyarb.thresholds import observation
from polyarb.util import Blocked, digest, load_config, utc


def readiness(data, expected_digest, prior_plans):
    if digest(data)!=expected_digest:
        raise ValueError('catalog differs from the frozen input')
    if not prior_plans:
        raise ValueError('include earlier study plans when screening an existing project')
    study_events={c['event'] for plan in prior_plans for c in plan['cases']}
    study_ids={mid for plan in prior_plans for c in plan['cases'] for mid in c['pair']}
    quoted=set(data['prev'])
    seen=set(data['excluded'])
    cfg=load_config()
    groups=defaultdict(dict)
    recognized=set()
    for mid,m in data['rules'].items():
        members=events(m)
        if len(members)!=1 or sector(m) in ('crypto','sports','unknown'):
            continue
        try:
            eligibility(m,data['at'],cfg)
            spec, obs=predicate(m),observation(m)
        except (Blocked,TypeError,ValueError,KeyError):
            continue
        if not spec and not obs:
            continue
        recognized.add(mid)
        event=next(iter(members))
        if spec:
            groups[event,'predicate',spec.group][mid]=m
        if obs:
            groups[event,'observation',obs[0]][mid]=m
    results=[]
    distinct=set()
    counts=Counter(groups_with_two_or_more_rules=0,in_collector_quote_history=0,
                   in_prior_study=0,excluded_by_frozen_catalog=0,eligible_to_consider_for_freeze=0)
    for (event,_,_),members in sorted(groups.items()):
        if len(members)<2:
            continue
        counts['groups_with_two_or_more_rules']+=1
        if event in distinct:
            continue
        for left,right in permutations(sorted(members),2):
            a,b=members[left],members[right]
            verdict=deterministic_review(a,b,data['at'])
            if verdict['status']!='proven':
                continue
            distinct.add(event)
            if event in quoted:
                state='in_collector_quote_history'
            elif event in study_events or study_ids.intersection(members):
                state='in_prior_study'
            elif event in seen:
                state='excluded_by_frozen_catalog'
            else:
                state='eligible_to_consider_for_freeze'
            counts[state]+=1
            results.append(dict(event=event,pair=[left,right],topic=sector(a),
                rules=[rule_hash(a),rule_hash(b)],status=state,reason=verdict['reason']))
            break
    return dict(catalog_at=utc(data['at']),catalog_digest=expected_digest,
                prior_studies=[plan['study'] for plan in prior_plans],recognized_markets=len(recognized),
                compatible_rule_groups=len(groups),counts=counts,groups=results,
                books_requested=0,model_calls=0)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog',type=Path)
    parser.add_argument('expected_digest')
    parser.add_argument('--prior-plan',type=Path,action='append',required=True)
    args=parser.parse_args()
    print(json.dumps(readiness(json.loads(args.catalog.read_text()),args.expected_digest,
                               [json.loads(p.read_text()) for p in args.prior_plan]),indent=2))
