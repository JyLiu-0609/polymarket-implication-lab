"""Reproduce paired selection and timing diagnostics on the seen ABC development sample."""
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.replay_diversity import choose


def sets(rows):
    """Request identity survives revisits. A distinct pair needs only one priced request."""
    priced = [r for r in rows if r['priced']]
    return dict(requests={r['request'] for r in rows},
                pairs={r['pair'] for r in rows},
                families={r['family'] for r in rows if r['family'] is not None},
                priced_requests={r['request'] for r in priced},
                priced_pairs={r['pair'] for r in priced},
                priced_families={r['family'] for r in priced if r['family'] is not None})


def unknown_proof(row):
    return row['proof'] is None or (row['proof'] is True and row.get('direction') is None)


def proofs(rows):
    return {r['direction'] for r in rows if r['proof'] is True}


def delta(control, selected):
    return dict(control=len(control), selected=len(selected), retained=len(control & selected),
                gained=len(selected - control), lost=len(control - selected))


def compare(rounds, k, methods):
    pool = {(i, j): dict(r, request=(i, j))
            for i, batch in enumerate(rounds) for j, r in enumerate(batch)}
    # Selection sees ordinal request IDs and pre-quote fields only.
    inputs = [[dict(request=(i, j), domain=r['domain'], family=r['family'], liquid=r['liquid'])
               for j, r in enumerate(batch)] for i, batch in enumerate(rounds)]
    budget = sum(min(k, len(batch)) for batch in rounds)
    complete = bool(pool) and not any(map(unknown_proof, pool.values()))
    full_proofs = proofs(pool.values()) if complete else None
    arms = {}
    for method in ['observed', *methods]:
        families, domains = Counter(), Counter()
        rows = [pool[r['request']] for batch in inputs
                for r in choose(batch, k, method, families, domains)]
        selected = sets(rows)
        if len(selected['requests']) != budget:
            raise ValueError('unequal request budget')
        if method == 'observed':
            control = selected
            control_proofs = proofs(rows) if complete else None
        arm = {key: delta(control[key], values) for key, values in selected.items()}
        arm.update(repeat_requests=len(rows) - len(selected['pairs']),
                   unknown_family_requests=sum(r['family'] is None for r in rows),
                   unknown_proof_requests=sum(map(unknown_proof, rows)),
                   proof_directions=delta(control_proofs, proofs(rows)) if complete else None,
                   proofs_outside_logged_pool=len(proofs(rows) - full_proofs) if complete else None,
                   positive_requests=sum(r['positive'] for r in rows))
        arms[method] = arm
    return dict(rounds=len(rounds), per_round_cap=k, budget=budget,
                pool={k: len(v) for k, v in sets(pool.values()).items()},
                pool_proof_directions=len(full_proofs) if complete else None, arms=arms)


def liquidity(rounds, rest_by_round=None):
    """Bound overlap across every permutation within the same slot and REST label."""
    groups = defaultdict(Counter)
    for i, batch in enumerate(rounds):
        highest = max((r['liquid'] for r in batch if r['liquid'] is not None), default=None)
        counts = Counter()
        for r in batch:
            key = ('unknown' if r['liquid'] is None else
                   'highest_available' if r['liquid'] == highest else 'other_known')
            groups[key]['requests'] += 1
            groups[key]['rest_priced'] += int(r['priced'])
            counts[key, r['priced']] += 1
        if rest_by_round is None:
            continue
        for (key, priced), n in counts.items():
            clocks = [r.get('clock', 'unknown') for r in rest_by_round[i] if r['priced'] == priced]
            missing = clocks.count('unknown')
            failed = len(clocks) - missing - clocks.count('within_time_limits')
            # At most n labels can overlap. At most len(clocks) - n labels can fall outside.
            for name, total in [('clock_failure', failed), ('clock_unknown', missing)]:
                groups[key][name + '_min'] += max(0, total + n - len(clocks))
                groups[key][name + '_max'] += min(total, n)
    if rest_by_round is not None:
        for group in groups.values():
            for name in ('clock_failure', 'clock_unknown'):
                group[name + '_bounds'] = [group.pop(name + s) for s in ('_min', '_max')]
    return {key: dict(group) for key, group in groups.items()}


def timing(records):
    """Post-decision diagnostic. Trigger checks proxy subsequent updates, never trades."""
    groups = defaultdict(list)
    for r in records:
        count = len(r.get('trigger', []))
        key = ('no_window' if 'trigger' not in r else
               'zero' if not count else 'one' if count == 1 else 'multiple')
        groups[key].append(r)
    result = {}
    for key, rows in groups.items():
        rest = [r['rest'] for r in rows]
        skew = [r['exchange_skew'] for r in rest if 'exchange_skew' in r]
        depth = [r['compared'] for r in rows if r.get('compared')]
        nonempty = [r for r in depth if r['nonempty']]
        result[key] = dict(
            requests=len(rows), clock=dict(Counter(r.get('clock', 'unknown') for r in rest)),
            rest_priced=sum(r['priced'] for r in rest),
            skew_observations=len(skew), median_exchange_skew_seconds=median(skew) if skew else None,
            depth_comparison_missing=len(rows) - len(depth),
            empty_at_comparison=len(depth) - len(nonempty), comparable=len(nonempty),
            same_asks=sum(d['same_asks'] for d in nonempty) if nonempty else None,
            trigger_checks=sum(len(r['trigger']) for r in rows) if key != 'no_window' else None,
            trigger_recoveries=sum(not r['rest']['priced'] and any(t['priced'] for t in r['trigger'])
                                   for r in rows) if key != 'no_window' else None)
    return result


def quality(fixture):
    # Quality is candidate-ordered, audited is receipt-ordered. Check slot totals only.
    by_slot = defaultdict(list)
    for r in fixture['observations']:
        by_slot[r['slot']].append(r['rest'])
    slots = fixture['scope']['included']
    if set(by_slot) != set(slots) or len(set(slots)) != len(slots):
        raise ValueError('inconsistent retained slots')
    mismatches = 0
    for slot, batch in zip(slots, fixture['audited'], strict=True):
        labels = [r['priced'] for r in batch]
        outcomes = [r['priced'] for r in by_slot[slot]]
        if Counter(labels) != Counter(outcomes):
            raise ValueError('inconsistent slot pricing totals')
        mismatches += sum(a != b for a, b in zip(labels, outcomes, strict=True))
    return dict(position_mismatches=mismatches, request_timing_by_liquidity=None,
                liquidity_vs_initial_priceability=liquidity(fixture['audited'], [by_slot[i] for i in slots]),
                initial_clock_by_later_trigger_count=timing(fixture['observations']),
                prior_trade_activity=None, raw_ask_quantities=None,
                limitations=[
                    'No common request key across quality and receipt orders. Slot totals agree.',
                    'Bounds count possible overlaps within slot and initial pricing label, per group independently.',
                    'Clock failures exclude unknown timing. Timing within limits alone cannot establish a price.',
                    'Highest available includes ties and sole ranks. Broad liquidity is unavailable.',
                    'Coalesced checks reflect later updates and window availability. Trade activity is unknown.',
                    'Depth comparisons cover first paired push versus REST. No raw size or duration estimate.'])


def study(fixture):
    return dict(scope=fixture['scope'], quality=quality(fixture),
                broad=compare(fixture['broad'], 12, ['family', 'stratified']),
                audited=compare(fixture['audited'], 4, ['family', 'stratified', 'liquidity', 'combined']),
                limitations=[
                    'Already-seen development subset. Retention is selective. No unseen validation.',
                    'Broad uses recorded order and final prices. Audited uses receipt order and initial REST.',
                    'Family IDs are event-group proxies in broad and conservative risk proxies in audited.',
                    'Request budget counts logged selections. Actual network or proof costs are unknown.',
                    'Proof gains reflect truncation within the logged pool. Independent discovery is unmeasured.'])


def main():
    raw = (ROOT/'data'/'abc_development.json.gz').read_bytes()
    if hashlib.sha256(raw).hexdigest() != 'e3a93ae3285914e9bfcad0719513c3e0c770cd870b15f2095d07da8aa0f14faf':
        raise ValueError('changed development sample')
    print(json.dumps(study(json.loads(gzip.decompress(raw))), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
