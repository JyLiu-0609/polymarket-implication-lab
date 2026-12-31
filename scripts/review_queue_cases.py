"""Rebuild an offline Orbit archive for the unseen-first arm's extra directions.

Manual annotations are post-selection challenges, never approvals or realized outcomes.
No fetch, model call, live queue mutation, or price path is reachable here.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from polyarb.bridge_index import events
from polyarb.intake import classify
from polyarb.market_catalog import FILE, connection, save
from polyarb.markets import rule_hash
from polyarb.util import digest, epoch, load_config, utc
from scripts.check_queue_capacity import SOURCE_DIGEST, group_ids, unseen_first
from scripts.compare_rule_bridges import checked_triage


ANNOTATIONS = ROOT/'data/orbit-queue-challenges-2026-12-26.json'
ANNOTATION_DIGEST = '11f64d893838e76cb1669edfa99bab9aba2bf80d128d9115556ace7ed3e27ed2'
SCENARIO = {'different_subject', 'wrong_way', 'opposite_tail'}


def read_cases(data):
    if digest(data) != ANNOTATION_DIGEST or data['source_digest'] != SOURCE_DIGEST:
        raise ValueError('wrong frozen annotations')
    return data


def shared_subject_cue(a, b):
    """Flag a shared placeholder with different bindings for review only."""
    body = a.get('description') or ''
    if b.get('description') != body:
        return False
    if not re.search(r'\blisted (?:team|club|player|senator)\b', body, re.I):
        return False
    if re.search(r'\blisted team[’\x27]s regular season win total', body, re.I):
        # Here the group label states a threshold. Compare team names in the title.
        matches = [re.match(r'^Will (.+?) have more than [\d.]+ wins\b', m['question']) for m in (a,b)]
        return all(matches) and matches[0][1] != matches[1][1]
    x, y = (m.get('groupItemTitle') for m in (a,b))
    return bool(x and y and x != y and x in a['question'] and y in b['question'])


def bind(rows, markets, at, notes):
    if len(rows) != len(notes['cases']):
        raise ValueError('incomplete selection')
    cases = []
    for row, note in zip(rows, notes['cases']):
        pair = [row['a'], row['b']]
        a, b = (markets[mid] for mid in pair)
        if (pair != note['pair'] or [a['id'], b['id']] != pair or
                note['versions'] != [rule_hash(a), rule_hash(b)] or
                not a['description'] or a['description'] != b['description']):
            raise ValueError('different binding or rule')
        if (note['kind'] in SCENARIO) != bool(note['scenario'].strip()):
            raise ValueError('missing or unexpected witness')
        witnesses = []
        if note['scenario']:
            witnesses.append(dict(antecedent=a['id'], consequent=b['id'],
                                  outcomes={a['id']: True, b['id']: False}, scenario=note['scenario']))
        evidence = [dict(market_id=m['id'], rule_hash=rule_hash(m),
                         excerpt=m['description'].splitlines()[0]) for m in (a,b)]
        cases.append(dict(pair=pair, evidence=evidence, witnesses=witnesses,
                          finding=note['finding'], open_question=note['open_question']))
    reviewed = checked_triage(dict(rules=markets, at=at), dict(arms=dict(extra=dict(rows=rows))),
                              dict(kind='developer_frozen_rule_triage', cases=cases,
                                   observed_at=notes['observed_at']))
    items = []
    for row, note in zip(rows, notes['cases']):
        a, b = (markets[mid] for mid in note['pair'])
        review = dict(status='unreviewed', reason='archived_clause_lead_requires_current_rule_review',
                      developer_triage=reviewed[tuple(note['pair'])])
        ids = sorted(set(events(a)) | set(events(b)))
        candidate = dict(row, family='events:'+','.join(ids), comparison_arm='unseen_first_only',
                         topic_source='developer_frozen_rule_triage',
                         actor_cue=shared_subject_cue(a,b), challenge=note['kind'])
        items.append(dict(candidate=candidate, markets=[a,b], as_of=utc(at), review=review,
                          catalog_observed_at=[a['_fetched_at'], b['_fetched_at']], sector=note['sector']))
    return items


def write_preview(directory, items, at):
    directory.mkdir(exist_ok=False)
    cfg = load_config()
    with connection(directory/FILE) as db:
        for item in items:
            a,b = item['markets']
            key = digest([a['id'],b['id'],rule_hash(a),rule_hash(b)])
            db.execute('INSERT INTO nominations VALUES(?,?,?,?,?)',
                       (key,item['sector'],'unreviewed',at,json.dumps(item,ensure_ascii=False)))
            for market in (a,b):
                save(db,[market],cfg,at,epoch(market['_fetched_at']),'collector_pool')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='frozen queue input, kept locally')
    parser.add_argument('--preview', type=Path, help='new, separate Orbit catalog directory')
    args = parser.parse_args()
    notes = read_cases(json.loads(ANNOTATIONS.read_text()))
    report = dict(scope=notes['scope'], directions=len(notes['cases']),
                  developer_topics=Counter(n['sector'] for n in notes['cases']),
                  findings=Counter(n['kind'] for n in notes['cases']),
                  hypothetical_witnesses=sum(bool(n['scenario']) for n in notes['cases']),
                  source_checked=False, independently_approved=None, priced=None)
    if args.source:
        src = json.loads(args.source.read_text())
        if digest(src) != SOURCE_DIGEST:
            raise ValueError('wrong frozen source')
        rows, markets, quota = src['rows'], src['universe'], src['plan']['budget']
        chosen = unseen_first(rows,markets,src['prior'],quota)
        extra = [r for r in chosen if r not in rows[:quota]]
        items = bind(extra,markets,src['at'],notes)
        labels = Counter()
        for item in items:
            topics = {classify(m['question']) for m in item['markets']}
            labels[topics.pop() if len(topics)==1 else 'mixed'] += 1
        # Count hits and unique groups separately. These are not rejected directions.
        used = set().union(*(group_ids(r,markets) for r in extra))
        outside = [r for r in rows if group_ids(r,markets) and group_ids(r,markets).isdisjoint(used)]
        flags = [r for r in outside if shared_subject_cue(markets[r['a']],markets[r['b']])]
        report.update(source_checked=True, title_topics=labels,
                      disjoint_pool=dict(directions=len(outside), flagged=len(flags),
                                         event_ids=len(set().union(*(group_ids(r,markets) for r in flags)))),
                      actor_flags=sum(i['candidate']['actor_cue'] for i in items),
                      actor_disagreements=sum(i['candidate']['actor_cue'] !=
                                              (i['candidate']['challenge']=='different_subject')
                                              for i in items))
        if args.preview:
            write_preview(args.preview,items,src['at'])
    elif args.preview:
        parser.error('--preview requires --source')
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
