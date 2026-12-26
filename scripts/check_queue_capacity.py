"""Offline comparison for a frozen full-queue snapshot. No acquisition or admission."""
from collections import Counter
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.bridge_index import events
from polyarb.intake import classify
from polyarb.logic import deterministic_review
from polyarb.util import digest


SOURCE_DIGEST = '05d1d79bad9723fb866fdb85cde390389bab1bc8caa15aba04605bcb2e2e03c4'


def group_ids(row, markets):
    a,b = (set(events(markets[row[k]])) for k in ('a','b'))
    return a | b if a and b else set()


def unseen_first(rows, markets, prior, limit):
    used = set(prior)
    chosen, rest = [], []
    for row in rows:
        group = group_ids(row,markets)
        if group and used.isdisjoint(group):
            chosen.append(row)
            used.update(group)
            if len(chosen)==limit:
                break
        else:
            rest.append(row)
    return (chosen+rest)[:limit]


def summarize(rows, markets, prior, at):
    domains, decisions, reasons = Counter(), Counter(), Counter()
    all_ids, used, pairs = set(), set(), set()
    disjoint = missing = 0
    for row in rows:
        a,b = (markets[row[k]] for k in ('a','b'))
        pairs.add(tuple(sorted((row['a'],row['b']))))
        group = group_ids(row,markets)
        if not group:
            missing += 1
        elif group.isdisjoint(used):
            used.update(group)
            disjoint += 1
        all_ids.update(group)
        topics = {classify(m['question']) for m in (a,b)}
        domains[topics.pop() if len(topics)==1 else 'mixed'] += 1
        result = deterministic_review(a,b,at)
        decisions[result['status']] += 1
        reasons[result['reason']] += 1
    return dict(directions=len(rows),pairs=len(pairs),known_ids=len(all_ids),
                ids_absent_from_quoted_groups=len(all_ids-set(prior)),missing_id_rows=missing,
                greedy_disjoint_directions=disjoint,title_category=dict(domains),
                verdicts=dict(decisions),reasons=dict(reasons),selection_digest=digest(rows))


def replay(source):
    if digest(source) != SOURCE_DIGEST:
        raise ValueError('wrong frozen source')
    rows, markets, prior = source['rows'], source['universe'], source['prior']
    n = min(len(rows),source['plan']['budget'])
    first = rows[:n]
    alternate = unseen_first(rows, markets, prior, n)
    if len(first)!=len(alternate):
        raise ValueError('unmatched allocation')
    return dict(source_digest=SOURCE_DIGEST, snapshot=source['created_at'],
                plan=source['plan'], scope={k:source[k] for k in
                    ('catalog_size','queue_rows','eligible','excluded','retrieved','deferred')},
                prefix=summarize(first,markets,prior,source['at']),
                unseen_first=summarize(alternate,markets,prior,source['at']),
                overlap=len(set(map(digest,first)) & set(map(digest,alternate))),
                pricing=None,book_requests=0,model_calls=0)


def anonymize(source):
    """Publish order and overlap only. Omit all titles, rule bodies and pool IDs."""
    if digest(source) != SOURCE_DIGEST:
        raise ValueError('wrong frozen source')
    market_codes, event_codes, rows = {}, {}, []
    for item in source['rows']:
        pair = [market_codes.setdefault(item[k],len(market_codes)+1) for k in ('a','b')]
        group = group_ids(item,source['universe'])
        ids = [event_codes.setdefault(e,len(event_codes)+1) for e in sorted(group)]
        rows.append([*pair,sorted(ids)])
    return dict(prior=sorted(event_codes[i] for i in source['prior'] if i in event_codes), rows=rows)


def check_projection(projection, receipt):
    """Reproduce allocations without relying on the reported decisions."""
    if digest(projection) != receipt['projection_digest']:
        raise ValueError('wrong projection')
    rows = projection['rows']
    n = receipt['plan']['budget']
    if len(rows) != receipt['scope']['deferred']:
        raise ValueError('incomplete candidate projection')
    blocked = set(projection['prior'])
    chosen = []
    for i,(_,_,members) in enumerate(rows):
        if members and blocked.isdisjoint(members):
            blocked.update(members)
            chosen.append(i)
            if len(chosen) == n:
                break
    if len(chosen) < n:
        taken = set(chosen)
        chosen.extend([i for i in range(len(rows)) if i not in taken][:n-len(chosen)])
    prefix = list(range(min(n,len(rows))))
    for name,indices in [('prefix',prefix), ('unseen_first',chosen)]:
        pairs, ids, used = set(), set(), set()
        disjoint = missing = 0
        for i in indices:
            a,b,members = rows[i]
            pairs.add(tuple(sorted((a,b))))
            ids.update(members)
            if not members:
                missing += 1
            elif used.isdisjoint(members):
                used.update(members)
                disjoint += 1
        expected = dict(directions=len(indices),pairs=len(pairs),known_ids=len(ids),
                        ids_absent_from_quoted_groups=len(ids-set(projection['prior'])),
                        missing_id_rows=missing,greedy_disjoint_directions=disjoint)
        if any(receipt[name][k] != v for k,v in expected.items()):
            raise ValueError('allocation mismatch')
    if len(set(chosen).intersection(prefix)) != receipt['overlap']:
        raise ValueError('wrong overlap')


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='original frozen local public market sample')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    receipt = json.loads((root/'docs/acceptance/orbit-queue-coverage-2026-12-26.json').read_text())['allocation']
    data = json.loads((root/'data/orbit-queue-projection-2026-12-26.json').read_text())
    check_projection(data,receipt)
    print('PASS: archived selection denominators, pair counts, event-ID overlap and missing groups')
    if args.source:
        raw = json.loads(args.source.read_text())
        if anonymize(raw) != data or dict(replay(raw),projection_digest=digest(data)) != receipt:
            raise ValueError('original market evidence differs')
        print('PASS: original metadata, rule checks and domain breakdown')


if __name__ == '__main__':
    main()
