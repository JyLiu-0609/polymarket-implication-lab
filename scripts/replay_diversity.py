"""Equal-budget, offline selection within a fixed logged pool. No production ranking changes."""
import argparse
import gzip
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.logic import deterministic_review
from polyarb.markets import rule_hash
from polyarb.survey import topic
from polyarb.util import Blocked, dec, digest, epoch


def read(root, name):
    with gzip.open(root/(str(name)+'.json.gz'),'rt') as f:
        return json.load(f)


def economic_family(domain, group, title):
    """Conservative proxy. Do not count unlabelled assets as independent events."""
    if domain == 'crypto':
        for symbol, words in [('BTC','bitcoin|btc'), ('ETH','ethereum|eth'),
                              ('SOL','solana|sol'), ('XRP','xrp')]:
            if re.search(r'\b('+words+r')\b',title,re.I):
                return 'asset:'+symbol
        return None
    if domain == 'sports':
        return group if re.fullmatch(r'events:\d+',group) else None
    if domain in ('earnings','rates'):
        # Keep issuer exposure together, including overlapping annual and quarterly windows.
        if 'anthropic' in title.lower():
            return 'issuer-Anthropic'
        if '30-year Treasury' in title:
            return 'Treasury-30y'
    return None


def choose(rows, k, method, families, domains):
    """History is specific to one arm. The selector never reads proof or price outcomes."""
    queue = list(rows)
    picks = []
    while queue and len(picks) < k:
        def rank(r):
            rank = ()
            if method in ('stratified','combined'):
                rank += (r['domain']=='unknown', domains[r['domain']])
            if method in ('family','stratified','combined'):
                rank += (r['family'] is None, families[r['family']])
            if method in ('liquidity','combined'):
                rank += (r['liquid'] is None, -(r['liquid'] or 0))
            return rank
        i = min(range(len(queue)), key=lambda i:rank(queue[i]))
        selected = queue.pop(i)
        picks.append(selected)
        families[selected['family']] += 1
        domains[selected['domain']] += 1
    return picks


def outcome(picks, baseline, proof_available):
    pairs, families, priced, priced_groups, proofs = set(), set(), set(), set(), set()
    repeats, same, unknown = 0, 0, 0
    for x in picks:
        fid, key = x['family'], x['pair']
        if key in pairs:
            repeats += 1
        elif fid is None:
            unknown += 1
        elif fid in families:
            same += 1
        pairs.add(key)
        if fid is not None:
            families.add(fid)
        if x['priced']:
            priced.add(key)
            if fid is not None:
                priced_groups.add(fid)
        if x['proof'] is True:
            proofs.add(x.get('direction',key))
    return dict(requests=len(picks), unique_pairs=len(pairs), families=len(families),
                unknown_family=unknown, pair_repeats=repeats, same_family_new_pairs=same,
                repeat_fraction=repeats/len(picks) if picks else None,
                grouped_redundancy=(same+repeats)/len(picks) if picks else None,
                priced_requests=sum(r['priced'] for r in picks), priced_pairs=len(priced),
                priced_families=len(priced_groups), domains=len({r['domain'] for r in picks}-{'unknown'}),
                mix=dict(Counter(r['domain'] for r in picks)),
                positive=sum(r['positive'] for r in picks),
                proof_directions=len(proofs) if proof_available else None,
                new_vs_observed_proofs=len(proofs-baseline) if proof_available else None,
                lost_vs_observed_proofs=len(baseline-proofs) if proof_available else None)


def compare(rounds, k, proof_available):
    methods = ['observed','family','stratified']
    if proof_available:
        methods += ['liquidity','combined']
    result = {}
    for method in methods:
        families, domains = Counter(), Counter()
        picks = [r for rows in rounds for r in choose(rows, k, method, families, domains)]
        if method == 'observed':
            original = {r.get('direction',r['pair']) for r in picks if r['proof']}
        result[method] = outcome(picks,original,proof_available)
    return result


def private_input(root):
    idx = read(root,'index')
    orders = read(root,'order')
    out = []
    for slot,run,sha in idx['slots']:
        block = read(root,slot)
        if digest(block) != sha:
            raise Blocked('changed_frozen_round')
        order = [r for r in orders if r['run']==run]
        cs = {r['id']:r for r in block['candidates']}
        if len(order)!=len(cs) or {r['candidate'] for r in order} != set(cs):
            raise Blocked('incomplete_request_order')
        result = []
        # No later refreshed liquidity may enter the first decision of this round.
        earliest = min((v['sent_at'] for v in block['books'].values()),default=0)
        for receipt in order:
            c = cs[receipt['candidate']]
            a, b = (block['markets'][c[k]] for k in 'ab')
            review = c['review']
            cert = review['certificate']
            if (receipt['review_id'] != review['certificate_id'] or cert['as_of'] > receipt['at']
                    or [c['rule_hash_a'],c['rule_hash_b']] != [rule_hash(a),rule_hash(b)]):
                raise Blocked('proof_receipt_mismatch')
            replay = deterministic_review(a,b,cert['as_of'])
            valid = replay['status']=='proven' and replay.get('certificate_id')==receipt['review_id']
            liquid = None
            if all(m.get('liquidityNum') is not None and epoch(m['_fetched_at'])<=earliest for m in (a,b)):
                liquid = float(min(dec(m['liquidityNum']) for m in (a,b)))
            domain = topic(c)
            group = economic_family(domain,c['family'],c['question_a'])
            result.append(dict(pair=tuple(receipt['pair']), direction=(c['a'],c['b']),
                               family=group,domain=domain,liquid=liquid,proof=valid,
                               priced=valid and bool(c.get('curve')),
                               positive=valid and c['status']=='positive_conditional_quote'))
        out.append(result)
    broad = []
    for batch in read(root,'broad'):
        broad.append([dict(pair=tuple(sorted((a,b))),family=f if f.startswith('events:') else None,
                           domain=d, liquid=None, proof=None, priced=p, positive=pos,
                           first=first) for a,b,d,f,first,p,pos,_ in batch])
    return broad,out


def encode(rounds):
    # Anonymous, stable within each cohort only. No titles, IDs or raw books.
    refs = {}
    def code(kind, value):
        if value is None:
            return None
        return refs.setdefault((kind,value),len(refs))
    output = []
    for rows in rounds:
        amounts = sorted({r['liquid'] for r in rows if r['liquid'] is not None})
        batch = []
        for r in rows:
            row = {k:code(k,v) if k in ('pair','family','direction') else v for k,v in r.items()}
            if row['liquid'] is not None:
                row['liquid'] = amounts.index(row['liquid'])+1
            batch.append(row)
        output.append(batch)
    return output


def summarize(broad, m4):
    all_broad = [r for rows in broad for r in rows]
    all_m4 = [r for rows in m4 for r in rows]
    first = [r for r in all_broad if r['first']]
    groups = Counter()
    new_by_round = []
    for batch in broad:
        before = len(groups)
        groups.update(r['family'] for r in batch)
        new_by_round.append(len(groups)-before)
    ranked = sorted(groups.values(),reverse=True)
    return dict(first_ten_batch_group_coverage=sum(new_by_round[:10]),
                later_group_coverage=sum(new_by_round[10:]),
                top_ten_event_requests=sum(ranked[:10]),
                broad_rounds=len(broad), broad_recorded_order=compare(broad,12,False),
                broad_all=outcome(all_broad,set(),False), first_requests=len(first),
                first_domain_mix=dict(Counter(r['domain'] for r in first)),
                repeat_against_all_history=len(all_broad)-len(first),
                m4_rounds=len(m4), m4_receipt_order=compare(m4,4,True),
                m4_input_proofs=sum(r['proof'] for r in all_m4),
                m4_unavailable_prior_liquidity=sum(r['liquid'] is None for r in all_m4),
                m4_all=outcome(all_m4,{r['direction'] for r in all_m4 if r['proof']},True))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('private',type=Path)
    p.add_argument('--compact',type=Path)
    args = p.parse_args()
    broad, m4 = [encode(rows) for rows in private_input(args.private)]
    if args.compact:
        with args.compact.open('x') as f:
            json.dump([broad,m4],f,separators=(',',':'))
            f.write('\n')
    print(json.dumps(summarize(broad,m4),indent=2,sort_keys=True))
