"""Offline selection among logged requests. Never used by the live collector."""
from collections import Counter

from .util import Blocked, epoch

LIMIT = 6


def choose(rows, last_priced):
    """Keep the first two, prefer a different known group, then recent successes."""
    picked = rows[:2]
    queue = rows[2:]
    groups = {r['group'] for r in picked}
    while queue and len(picked) < LIMIT:
        def rank(row):
            distinct = row['group'] and row['group'] not in groups
            return (bool(distinct), last_priced.get(row['pair'], -1))
        best = max(range(len(queue)), key=lambda i: rank(queue[i]))
        row = queue.pop(best)
        picked.append(row)
        groups.add(row['group'])
    return picked


def metrics(rows):
    def known_groups(entries):
        return len({r['group'] for r in entries if r['group']})
    priced = [r for r in rows if r['priced']]
    other = [r for r in priced if r['topic'] not in ('sports','crypto','other','unknown')]
    return dict(requests=len(rows), priced=len(priced), positive=sum(r['positive'] for r in rows),
                pairs=len({r['pair'] for r in rows}), groups=known_groups(rows),
                priced_groups=known_groups(priced), other_classified_priced=len(other),
                priced_by_topic=dict(Counter(r['topic'] for r in priced)))


def compare(rounds):
    recent = {}
    baseline, policy = [], []
    first_pairs, first_groups = set(), set()
    total_first = 0
    for index, rows in enumerate(rounds):
        if len({r['pair'] for r in rows}) != len(rows):
            raise ValueError('duplicate pair in one round')
        first = [r for r in rows if r['first']]
        revisits = [r for r in rows if not r['first']]
        total_first += len(first)
        for r in first:
            if r['priced']:
                first_pairs.add(r['pair'])
                if r['group']:
                    first_groups.add(r['group'])
        baseline.extend(revisits[:LIMIT])
        picked = choose(revisits, recent)
        policy.extend(picked)
        # Outcomes enter memory only after selection. An unpriced selection clears the hint.
        for r in first + picked:
            if r['priced']:
                recent[r['pair']] = index
            else:
                recent.pop(r['pair'], None)

    # Count each covered pair once across both first requests and selected revisits.
    def covered(rows):
        pairs = first_pairs.union(r['pair'] for r in rows if r['priced'])
        groups = first_groups.union(r['group'] for r in rows if r['priced'] and r['group'])
        return pairs, len(groups)

    original, old_groups = covered(baseline)
    alternative, new_groups = covered(policy)
    breadth = dict(first_priced_pairs=len(first_pairs),
                   baseline_pairs=len(original), policy_pairs=len(alternative),
                   gained=len(alternative - original), lost=len(original - alternative),
                   baseline_groups=old_groups, policy_groups=new_groups)
    return dict(first_requests=total_first, baseline=metrics(baseline), policy=metrics(policy),
                breadth=breadth)


def daily_comparison(rounds, published):
    """Only use outcomes from rounds published before the next snapshot began."""
    if not rounds or len(rounds) != len(published):
        return None
    previous = 0
    ordered = []
    for record, written in zip(rounds, published):
        survey = record['survey']
        try:
            started = epoch(survey.get('started'))
        except (Blocked, OverflowError):
            return None
        if not previous < started <= written:
            return None
        previous = written
        rows = []
        for a,b,topic,family,first,priced,positive,_ in survey['rows']:
            if any(type(x) is not bool for x in (first,priced,positive)) or (positive and not priced):
                return None
            group = None if family == 'unclassified' else family
            rows.append(dict(pair=tuple(sorted((a,b))), group=group, topic=topic,
                             first=first, priced=priced, positive=positive))
        ordered.append(rows)
    if not any(ordered):
        return None
    try:
        return compare(ordered)
    except ValueError:
        return None
