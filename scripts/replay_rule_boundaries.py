"""Recount a fixed, deliberately chosen two-family slice. No live requests."""
import argparse
from collections import Counter
from decimal import Decimal
from itertools import permutations
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from polyarb.audit import retrieve
from polyarb.markets import rule_hash
from polyarb.rule_boundaries import parse, compare
from polyarb.util import digest
from polyarb.observation_window import require

INPUT = ROOT/'docs/acceptance/orbit-boundaries-2026-12-26.json'


def project(path):
    """Rebuild from private snapshots locally. Never emit raw text, IDs or credentials."""
    def read(file, expected):
        data = json.loads((path/(file+'.local.json')).read_text())
        require(digest(data)==expected, 'changed_'+file)
        return data
    records = read('saved-rules','ebc6936b24407389053b85c7912595654762981a38f12560e0e043adf9587428')
    ledger = read('ledger','92cca90fc2fa90b86a8b777b1f12655a292bcfd0674786dfe889afa899d84196')
    case = read('case','10bbb9905b5d9cc7ca1bd73716a366fc1a042c201290f841db6a1a9c8d89fafb')
    index, pool = read('sets-2','2256d98673c31c23d915f49351d6e2eb1179c0835a581a4cc18cb09a81b6a97f')
    require(len(index)==len(set(index)) and len(pool)==len(set(pool)), 'duplicate_id')
    visits = Counter(key for r in case['rounds'] for key in r['kept'])
    require(set(visits)==set(case['items']), 'missing_round_key')
    hits = set()
    for key,pair in case['items'].items():
        a,b = pair['a'],pair['b']
        require(key==digest([a['id'],b['id'],rule_hash(a),rule_hash(b)]), 'unbound_pair')
        if compare(a,[b]):
            hits.add(key)
    rows = []
    order = list(records)
    for a,b,k,status,requested in ledger['rows']:
        left,right = records[a],records[b]
        require(k==digest([a,b,rule_hash(left),rule_hash(right)]), 'changed_pair')
        cmp = compare(left,[right])
        require(cmp and cmp['choices'][0]['payouts']==[[1,1],[2,0],[1,1]], 'changed_rules')
        if status:
            require(status[:2]==['needs_review','model_budget_exhausted'], 'changed_status')
        rows.append([order.index(a),order.index(b),bool(status),requested,visits[k]])
    require(hits=={k for _,_,k,_,_ in ledger['rows'] if k in visits},'unmatched_history')
    families = [parse(m)[0] for m in records.values()]
    # Vary only within-event input order. Each trial uses exactly the same nine bodies.
    meteors = [k for k in records if parse(records[k])[0]=='meteor']
    rates = [k for k in records if parse(records[k])[0]=='fed']
    trials = Counter()
    for keys in permutations(rates):
        ranked,_ = retrieve([records[k] for k in meteors+list(keys)],{},templates=True)
        edges = {(r['a'],r['b']) for r in ranked}
        require(all(compare(records[a],[records[b]]) for a,b in edges), 'unexpected_family')
        forward = sum(parse(records[a])[1]>parse(records[b])[1] for a,b in edges)
        trials[len(edges),forward] += 1
    return dict(counts=[len(index),len(pool),len(set(index)&set(pool))],
                visits=[len(case['rounds']),sum(visits.values()),len(visits)],
                families=families,values=[str(parse(m)[1]) for m in records.values()],
                rows=rows,baseline=[[n,f,t] for (n,f),t in sorted(trials.items())])


def summarize(d):
    n,p,both=d['counts']
    labels=d['families']
    values=list(map(Decimal,d['values']))
    require({(a,b) for a,b,*_ in d['rows']}==
            {(a,b) for a,b in permutations(range(len(values)),2) if labels[a]==labels[b]},
            'incomplete_directions')
    require(len(d['rows'])==len({tuple(row[:2]) for row in d['rows']}),'duplicate')
    counts=Counter()
    for a,b,queued,requested,visits in d['rows']:
        require(values[a]!=values[b],'duplicate_threshold')
        direction='conditional' if values[a]>values[b] else 'reverse_zero_witness'
        counts[direction]+=1
        counts['in_queue']+=queued
        counts['recorded_request']+=requested
        if visits:
            counts['prior_visits']+=visits
            counts['in_eight_rounds_'+direction]+=1
    return dict(distinct_market_ids=n+p-both,additional_ids=p-both,rounds_visits_unique=d['visits'],
                directions=len(d['rows']),**counts,
                baseline_directions_forward_permutations=d['baseline'])


if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--private',type=Path,help='locally verify the projection against the original snapshots')
    opt=args.parse_args()
    data=json.loads(INPUT.read_text())
    require(digest(data)=='d6c589326e464a56fed4ac90f9589c3e45a429dd780a4568004416e4d65886d1','projection_changed')
    if opt.private:
        require(project(opt.private)==data,'projection_mismatch')
    print(json.dumps(summarize(data),sort_keys=True))
