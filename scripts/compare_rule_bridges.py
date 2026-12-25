"""Compare rule-clause nominations with an existing catalog retrieval on a sealed public snapshot."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.audit import retrieve
from polyarb.clause_bridges import clause_candidates, event_ids, outcome_clause, select_events, title_terms
from polyarb.coverage import events, sector
from polyarb.logic import deterministic_review
from polyarb.market_catalog import FILE, RULE_LIMIT, connection, put, save
from polyarb.markets import eligibility, rule_hash
from polyarb.util import Blocked, digest, epoch, load_config, utc


def screen(catalog, cfg):
    known=set(catalog['prev'])|set(catalog['excluded'])
    cutoff=catalog['at']
    excluded=Counter()
    eligible={}
    for mid,m in catalog['rules'].items():
        category=sector(m)
        try:
            if category in ('crypto','sports'):
                raise Blocked('excluded_domain')
            ids=events(m)
            if len(ids)!=1:
                raise Blocked('event_identity_not_single')
            if ids & known:
                raise Blocked('history_overlap')
            if not m.get('_orbit_full_source') or len(json.dumps(m).encode())>RULE_LIMIT:
                raise Blocked('full_rule_unavailable')
            if not 0<=cutoff-epoch(m.get('_fetched_at'))<=cfg['discovery_pool_ttl_seconds']:
                raise Blocked('outside_retention_window')
            eligibility(m,cutoff,cfg)
        except Blocked as error:
            excluded[str(error)]+=1
            continue
        eligible[mid]=m
    return eligible,excluded


def compare(catalog, plan):
    quota=plan['placement_slots_per_arm']
    if (plan.get('protocol')!='orbit-cross-event-clause-discovery/1' or type(quota) is not int
            or not 1<=quota<=12 or len(catalog['rules'])!=plan['catalog_records']):
        raise ValueError('invalid registered review budget or catalog count')
    cfg=load_config()
    if plan.get('config_digest',digest(cfg))!=digest(cfg):
        raise ValueError('the eligibility configuration differs from the registered one')
    at=catalog['at']
    markets,excluded=screen(catalog,cfg)
    ids=event_ids(markets)
    existing,_=retrieve(list(markets.values()),cfg)
    control=[c for c in existing if c['retrieval'] in ('same_rule_text','topic_words_and_time')]
    arms={}
    for label,rows in (('catalog_title_control',control),('outcome_clause',clause_candidates(markets))):
        selected=select_events(rows,markets,quota)
        decisions=[]
        for pair in selected:
            a,b=pair['a'],pair['b']
            m,n=markets[a],markets[b]
            pair=dict(pair,event_ids=[ids[a],ids[b]],family='events:'+','.join(sorted((ids[a],ids[b]))),
                      title_overlap=sorted(title_terms(m)&title_terms(n)),topics=[sector(m),sector(n)],
                      titles=[m['question'],n['question']],
                      directional_checks=[dict(status=r['status'],reason=r['reason'])
                          for r in (deterministic_review(m,n,at),deterministic_review(n,m,at))])
            decisions.append(pair)
        arms[label]=dict(retrieved=len(rows),candidate_pairs=len(decisions),
                         title_disjoint=sum(not x['title_overlap'] for x in decisions),
                         status_counts=Counter(r['status'] for x in decisions for r in x['directional_checks']),
                         rows=decisions)
    return dict(snapshot_at=utc(at),config_digest=digest(cfg),catalog_count=len(catalog['rules']),eligible_count=len(markets),
                eligible_by_topic=Counter(sector(m) for m in markets.values()),
                explicit_yes_clause_count=sum(bool(outcome_clause(m['description'])) for m in markets.values()),
                excluded=excluded,budget_per_arm=quota,arms=arms,book_requests=0,model_calls=0)


def checked_triage(catalog, report, notes):
    """Bind developer witnesses to exact archived rules. This cannot approve a candidate."""
    if notes is None:
        return {}
    if notes.get('kind')!='developer_frozen_rule_triage' or epoch(notes['observed_at'])<catalog['at']:
        raise ValueError('invalid frozen-rule triage')
    archived={(row['a'],row['b']) for arm in report['arms'].values() for row in arm['rows']}
    reviewed={}
    for case in notes['cases']:
        key=tuple(case['pair'])
        if key not in archived or key in reviewed:
            raise ValueError('triage case does not match a selected pair')
        evidence=case['evidence']
        if len(evidence)!=2 or {x['market_id'] for x in evidence}!=set(key):
            raise ValueError('triage must cite both market versions')
        for item in evidence:
            market=catalog['rules'][item['market_id']]
            if (rule_hash(market)!=item['rule_hash'] or not item['excerpt']
                    or item['excerpt'] not in market['description']):
                raise ValueError('triage quote no longer matches the frozen rules')
        directions=set()
        witnesses=[]
        for witness in case['witnesses']:
            a,b=(witness[k] for k in ('antecedent','consequent'))
            values=witness['outcomes']
            if ({a,b}!=set(key) or set(values)!=set(key) or (a,b) in directions
                    or values[a] is not True or values[b] is not False or not witness['scenario'].strip()):
                raise ValueError('invalid counterexample outcomes')
            directions.add((a,b))
            witnesses.append({**witness,'paired_payout':int(not values[a])+int(values[b])})
        reviewed[key]=dict(finding=case['finding'],open_question=case['open_question'],witnesses=witnesses,
                           evidence=evidence,observed_at=notes['observed_at'],scope=notes['kind'])
    return reviewed


def index_result(out, catalog, report, reviewed):
    out.mkdir(exist_ok=False)
    cfg=load_config()
    markets=catalog['rules']
    at=catalog['at']
    with connection(out/FILE) as db:
        for arm,dataset in report['arms'].items():
            for row in dataset['rows']:
                a,b=(markets[row[k]] for k in ('a','b'))
                current=dict(row,comparison_arm=arm)
                observation=[a['_fetched_at'],b['_fetched_at']]
                item=dict(candidate=current,markets=[a,b],as_of=utc(at),catalog_observed_at=observation,
                          review=dict(status='unreviewed',reason='archived_clause_lead_requires_current_rule_review',
                                      frozen_directional=row['directional_checks']))
                if triage:=reviewed.get((row['a'],row['b'])):
                    item['review']['developer_triage']=triage
                key=digest([row['a'],row['b'],rule_hash(a),rule_hash(b)])
                topic=row['topics'][0] if row['topics'][0]==row['topics'][1] else 'cross_domain'
                db.execute('INSERT OR IGNORE INTO nominations VALUES(?,?,?,?,?)',
                           (key,topic,'unreviewed',at,json.dumps(item,ensure_ascii=False)))
                for market in (a,b):
                    save(db,[market],cfg,at,epoch(market['_fetched_at']),'collector_pool')
        put(db,'clause_bridge_comparison',{**report,'arms':{k:{f:v for f,v in x.items() if f!='rows'}
                                                           for k,x in report['arms'].items()}})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog',type=Path)
    parser.add_argument('plan',type=Path)
    parser.add_argument('--preview',type=Path)
    parser.add_argument('--developer-triage',type=Path,help='append exact-rule hypothetical witnesses to the preview')
    args=parser.parse_args()
    plan=json.loads(args.plan.read_text())
    contents=args.catalog.read_bytes()
    if hashlib.sha256(contents).hexdigest()!=plan['snapshot_sha256']:
        parser.error('the catalog differs from the preregistered snapshot')
    catalog=json.loads(contents)
    del contents
    report=compare(catalog,plan)
    notes=json.loads(args.developer_triage.read_text()) if args.developer_triage else None
    reviewed=checked_triage(catalog,report,notes)
    report['developer_triage']=[dict(pair=list(pair),**item) for pair,item in reviewed.items()]
    if args.preview:
        index_result(args.preview,catalog,report,reviewed)
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
