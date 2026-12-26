"""Frozen as-of nomination diagnostic. No network, collector, model or approval."""
from collections import Counter, defaultdict
from itertools import permutations
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from polyarb.coverage import sector, events
from polyarb.logic import deterministic_review
from polyarb.markets import eligibility
from polyarb.util import digest, load_config, Blocked


def measure(data, expected, limit=120):
    if digest(data)!=expected:
        raise ValueError('catalog digest')
    prev=set(data['prev'])
    excluded=set(data['excluded'])
    at=data['at']
    rules=data['rules']
    cfg=load_config()
    families=defaultdict(list)
    exclusions=Counter()
    for mid,m in rules.items():
        try:
            eligibility(m,at,cfg)
        except Blocked as e:
            exclusions[str(e)]+=1
            continue
        ids=events(m)
        if sector(m) in ('sports','crypto') or m.get('sportsMarketType'):
            exclusions['dominant_sector']+=1
        elif len(ids)!=1:
            exclusions['no_unique_event_id']+=1
        elif ids & (prev|excluded) or mid in data['prior']:
            exclusions['seen']+=1
        else:
            families[next(iter(ids))].append(mid)
    # One unordered comparison per family, both directions. Unknown titles
    # remain unclassified. They are not evidence of diversification.
    tested=Counter()
    examples=[]
    for key in sorted(families,key=digest):
        ids=families[key]
        if len(ids)<2:
            continue
        a,b=min(permutations(ids,2),key=digest)
        for left,right in ((a,b),(b,a)):
            x=deterministic_review(rules[left],rules[right],at)
            tested[x['status']]+=1
            examples.append(dict(family=key,a=left,b=right,status=x['status'],
                                 reason=x['reason'],sector=sector(rules[left])))
        if len(examples)>=limit:
            break
    return dict(at=at,digest=expected,scope='metadata only, no fresh quote implied',
                rules=len(rules),families=len(families),exclusions=dict(exclusions),
                multi=sum(len(ids)>1 for ids in families.values()),
                audited_directions=len(examples),statuses=dict(tested),rows=examples)


if __name__=='__main__':
    print(json.dumps(measure(json.loads(Path(sys.argv[1]).read_bytes()),sys.argv[2]),indent=2))
