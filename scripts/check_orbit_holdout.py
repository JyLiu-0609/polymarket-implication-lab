"""Screen a frozen catalog for a new matched quote study without contacting markets."""
import argparse
from collections import Counter, defaultdict
from itertools import permutations
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.coverage import events, sector
from polyarb.expanded import predicate
from polyarb.logic import deterministic_review
from polyarb.markets import eligibility, rule_hash
from polyarb.thresholds import observation
from polyarb.util import Blocked, digest, epoch, load_config, utc


def report_coverage(reports,rules,metadata,cutoff):
    archived=defaultdict(set)
    archives=[]
    for name,rows in metadata:
        for row in rows:
            if epoch(row['received_at'])>cutoff:
                raise ValueError('prior metadata is after the candidate cutoff')
            for mid,market in row['markets'].items():
                if str(market.get('id'))!=mid:
                    raise ValueError('prior metadata identity mismatch')
                archived[mid].update(events(market))
        archives.append(dict(source=name,sha256=digest(rows),receipts=len(rows)))
    market_ids,prior_events,sources=set(),set(),[]
    for name,report in reports:
        pairs=set()
        for row in report['strata']:
            pair=row['pair']
            observations=row['stats']['observations']
            if (not isinstance(pair,list) or len(pair)!=2
                    or any(not isinstance(mid,str) or not re.fullmatch('[1-9][0-9]{0,15}',mid) for mid in pair)
                    or type(observations) is not int or observations<0):
                raise ValueError('invalid prior quote stratum')
            if observations:
                pairs.add(tuple(sorted(pair)))
        markets={mid for pair in pairs for mid in pair}
        market_ids.update(markets)
        mapped={event for mid in markets for event in events(rules.get(mid,{}))|archived[mid]}
        prior_events.update(mapped)
        sources.append(dict(source=name,sha256=digest(report),observed_pairs=len(pairs),
                            events=sorted(mapped),pairs=[list(pair) for pair in sorted(pairs)]))
    mapping={mid:sorted(events(rules.get(mid,{}))|archived[mid]) for mid in sorted(market_ids)}
    return dict(sources=sources,archives=archives,events=sorted(prior_events),market_events=mapping,
                unmapped_market_ids=[mid for mid,ids in mapping.items() if not ids])


def readiness(data, expected_digest, prior_plans, *, prior_reports=(), prior_metadata=(), strict_history=False):
    if digest(data)!=expected_digest:
        raise ValueError('catalog differs from the frozen input')
    if not prior_plans:
        raise ValueError('include earlier study plans when screening an existing project')
    study_events={c['event'] for plan in prior_plans for c in plan['cases']}
    study_ids={mid for plan in prior_plans for c in plan['cases'] for mid in c['pair']}
    coverage=report_coverage(prior_reports,data['rules'],prior_metadata,data['at'])
    if strict_history and (not prior_reports or coverage['unmapped_market_ids']):
        raise ValueError('prior reports missing or contain unmapped market IDs')
    study_events.update(coverage['events'])
    study_ids.update(coverage['market_events'])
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
    result=dict(catalog_at=utc(data['at']),catalog_digest=expected_digest,
                prior_studies=[plan['study'] for plan in prior_plans],recognized_markets=len(recognized),
                compatible_rule_groups=len(groups),counts=counts,groups=results,
                books_requested=0,model_calls=0)
    if prior_reports:
        result['prior_report_coverage']=coverage
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog',type=Path)
    parser.add_argument('expected_digest')
    parser.add_argument('--prior-plan',type=Path,action='append',required=True)
    parser.add_argument('--prior-report',type=Path,action='append',default=[],help='retained strata report with observed pairs')
    parser.add_argument('--prior-metadata',type=Path,action='append',default=[],help='archived metadata.ndjson for observed markets no longer in the catalog')
    parser.add_argument('--strict-history',action='store_true',help='require reports and an event mapping for each observed market')
    args=parser.parse_args()
    print(json.dumps(readiness(json.loads(args.catalog.read_text()),args.expected_digest,
                               [json.loads(p.read_text()) for p in args.prior_plan],
                               prior_reports=[(p.name,json.loads(p.read_text())) for p in args.prior_report],
                               prior_metadata=[(p.parent.name+'/'+p.name,
                                   [json.loads(line) for line in p.read_text().splitlines()]) for p in args.prior_metadata],
                               strict_history=args.strict_history),indent=2))
