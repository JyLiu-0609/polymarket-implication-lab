"""Audit the original equal-slot Gamma sample without reselecting or accessing the network."""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from polyarb.catalog_study import portfolio_topic, shared_curve_subject, treasury_curve_subject
from polyarb.certificates import require_checked
from polyarb.coverage import events
from polyarb.discovery import family
from polyarb.domain_outcomes import ARMS,counts,pin
from polyarb.logic import deterministic_review
from polyarb.market_catalog import entries
from polyarb.util import Blocked,digest,epoch,load_config,utc

RECEIPT=ROOT/'docs/acceptance/orbit-domain-frontier-2026-12-26.json'
PINS={'receipt':'00424611f7055ebb58aa4db9a60c4f031112d098d6206016a13baa35b8e39ffe',
      'plan':'e9950277b4b7cf9b24b77f81a8a356ec9589d89c59188c4dd1cdd278e296f732',
      'ordinary':'4cad58af99f5468aa455e999b11afc8b52ca227120ec77f46c6673680fed904b',
      'portfolio':'35687f811d55c05d7b9662f853fb9e44ffc47bfc89a2f98be7c5006da80bf5b6'}


def require(ok):
    if not ok:
        raise Blocked('different_domain_evidence')


def checked(market,now,cfg):
    try:
        require_checked(market,now,cfg)
        return True
    except Blocked:
        return False


def audit(source):
    def frozen(path,key):
        data=json.loads(path.read_text())
        require(digest(data)==PINS[key])
        return data
    receipt=frozen(RECEIPT,'receipt')
    plan=frozen(source/'replay-plan.json','plan')
    data=json.loads((source/'contract-sample.json').read_text())
    require(digest(data)==receipt['catalog_digest']==plan['catalog_digest'])
    now=data['at']
    require(utc(now)==receipt['source_at'] and epoch(plan['registered_at'])<=now)
    cfg=load_config()
    rules=data['rules']
    tags={k:set(v) for k,v in data['confirmed_public_tags'].items()}
    labels={s['tag_id']:s['slug'] for s in receipt['official_samples']}
    prior=set(data['prev'])|set(data['excluded'])
    curves={treasury_curve_subject(m) for m in rules.values() if events(m)&prior}-{None}
    funnel=Counter(retained=len(rules))
    by_tag=defaultdict(Counter)
    eligible=set()
    for mid,m in rules.items():
        received=epoch(m['_fetched_at'])
        require(m['id']==mid and now-cfg['discovery_pool_ttl_seconds']<=received<=now)
        require(tags[mid] and tags[mid]<={int(t['id']) for t in m['tags']})
        entry=next(entries([m],cfg,now,received,'collector_pool'))
        category,status=entry[3],entry[4]
        if status=='eligible':
            funnel['eligible']+=1
            if category in ('crypto','sports'):
                status='outside_topic'
            else:
                eligible.add(mid)
                status='searched'
                if category=='unknown':
                    funnel['unlabeled_searched']+=1
        if status=='negative_risk_or_unknown_unsupported':
            funnel['negative_risk' if m.get('negRisk') is True else 'negative_risk_unknown']+=1
        funnel[status]+=1
        for tag in tags[mid]:
            by_tag[labels[tag]][status]+=1
    require(sum(sum(x.values()) for x in by_tag.values())==receipt['raw_rows'])
    result={}
    arms={}
    for arm in ARMS:
        archive=frozen(source/(arm+'-replay-verified.json'),arm)
        require(archive['actual_quote_requests']==archive['model_calls']==0 and archive['valid_quotes'] is None)
        original=receipt['arms'][arm]
        selected=[]
        for old,batch in zip(archive['passes'],original['passes'],strict=True):
            require(old['searched_markets']==len(eligible) and old['at']==utc(now)
                    and len(batch['selected'])==plan['budget']['placement_slots_per_pass'])
            for (label,item),ref in zip(old['placements'].items(),batch['selected'],strict=True):
                ids=(ref['a'],ref['b'])
                require(ids==(item['a'],item['b']) and set(ids)<=eligible
                        and ref['status']==item['status']=='unreviewed')
                a,b=(rules[mid] for mid in ids)
                topic,basis=portfolio_topic(a,b,tags)
                ev=events(a)|events(b)
                require((topic,basis)==(ref['evaluation_topic'],ref['topic_basis']) and label==family(a,b)
                        and ev and not (ev&prior) and a['description'] and b['description'])
                subject=shared_curve_subject(a,b)
                require(subject==ref.get('portfolio_subject'))
                if ids not in result:
                    verdict=deterministic_review(a,b,now)
                    result[ids]=dict(a=ids[0],b=ids[1],pins=[pin(a),pin(b)],slots={},topic=topic,basis=basis,
                        events=sorted(ev),subject=subject or label,known=subject in curves,
                        verdict=verdict['status'],reason=verdict['reason'],
                        clarifications=all(checked(m,now,cfg) for m in (a,b)))
                row=result[ids]
                row['slots'][arm]=len(selected)+1
                selected.append(row)
        require(len(selected)==original['placements']==12)
        arms[arm]=counts(selected)
    require(sum(len(row['slots'])==2 for row in result.values())==receipt['shared_placements'])
    return dict(at=utc(now),source=plan['catalog_digest'],evidence=PINS,funnel=funnel,by_tag=by_tag,
                arms=arms,rows=list(result.values()))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path,help='original frozen Domain-frontier directory')
    print(json.dumps(audit(parser.parse_args().source),indent=2,sort_keys=True))
