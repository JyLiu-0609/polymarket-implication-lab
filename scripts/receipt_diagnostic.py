"""Offline-only aggregate diagnostics of the frozen B/C initial REST requests."""
import argparse
import gzip
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.pricing import Fee, available_depth, sweep
from polyarb.util import Blocked, dec, digest
from scripts.check_studies import FIXTURE, RESULT, build, results
from scripts.diagnose_m4 import minimum
from scripts.replay_diversity import private_input, read
from scripts.replay_quality import rest


def join(receipts, observations):
    """Return one-to-one matches in receipt order, never using position as a key."""
    def index(rows):
        out = {}
        for slot, candidate, value in rows:
            if type(slot) is not int or slot < 0 or not isinstance(candidate, str) or not candidate:
                raise Blocked('missing_join_key')
            if (slot, candidate) in out:
                raise Blocked('duplicate_join_key')
            out[slot, candidate] = value
        return out
    left, right = index(receipts), index(observations)
    if not left or left.keys() != right.keys():
        raise Blocked('unmatched_requests')
    mismatches = sum(a != b for a, b in zip(left, right, strict=True))
    return [(left[k], right[k]) for k in left], mismatches


def ranks(values):
    """Top four known pre-request values per round, ties in receipt order as in C."""
    known = [i for i, v in enumerate(values) if v is not None]
    top = sorted(known, key=lambda i: -values[i])[:4]
    return ['unknown' if v is None else 'top4' if i in top else 'other' for i, v in enumerate(values)]


def positional_errors(published):
    """Negative control only. Public flags may agree for unrelated candidates."""
    audited = (r for batch in published['audited'] for r in batch)
    return sum(r['priced'] != o['rest']['priced']
               for r, o in zip(audited, published['observations'], strict=True))


def size(books, markets, cfg):
    """Diagnose only the first common lot. Exposure is a separate execution constraint."""
    step = dec(cfg['quantity_step'])
    required = [minimum(b, step) for b in books]
    if None in required:
        return 'cash_minimum_unreachable', None, None
    q = max(required)
    over = q > dec(cfg['max_unhedged_shares'])
    if q > min(available_depth(b, step) for b in books):
        return 'common_depth', q, over
    if q > dec(cfg['max_shares']):
        return 'share_cap', q, over
    fills = [sweep(b, q, Fee.market(m), step=step) for b, m in zip(books, markets, strict=True)]
    capital = (sum(f['notional'] + f['fees'] for f in fills)
               + q*dec(cfg['buffer_per_pair']) + dec(cfg['fixed_cost']))
    return ('budget' if capital > dec(cfg['budget_per_trade']) else 'feasible'), q, over


def matched(root):
    with gzip.open(FIXTURE, 'rt') as f:
        published = json.load(f)
    if build(root) != published or results(published) != json.loads(RESULT.read_text()):
        raise Blocked('original_fixture_mismatch')
    slots, orders = read(root, 'index')['slots'], read(root, 'order')
    _, batches = private_input(root)
    if len({s for s, _, _ in slots}) != len(slots) or len({r for _, r, _ in slots}) != len(slots):
        raise Blocked('ambiguous_round')
    receipts, observations = [], []
    for (slot, run, sha), batch in zip(slots, batches, strict=True):
        block = read(root, slot)
        if digest(block) != sha or (block['slot'], block['run']) != (slot, run):
            raise Blocked('mismatched_frozen_round')
        cfg = block['config']
        if dec(cfg['max_unhedged_shares']) != 20 or dec(cfg['budget_per_trade']) != 100:
            raise Blocked('changed_risk_limits')
        order = [o for o in orders if o['run'] == run]
        groups = ranks([r['liquid'] for r in batch])
        for o, r, group in zip(order, batch, groups, strict=True):
            if not r['proof'] or tuple(o['pair']) != tuple(sorted(r['direction'])):
                raise Blocked('receipt_or_proof_mismatch')
            receipts.append((slot, o['candidate'], (group, r)))
        for c in block['candidates']:
            if any(digest(block['books'][ref]) != ref for ref in c.get('decision_books', [])):
                raise Blocked('changed_decision_book')
            check, books = rest(block, c)
            original = published['observations'][len(observations)]
            if original['slot'] != slot or original['rest'] != check:
                raise Blocked('rest_replay_mismatch')
            diagnosis = None
            if check['priced'] or check['status'].startswith('no_feasible_size:'):
                diagnosis = size(books, [block['markets'][c[k]] for k in 'ab'], cfg)
                if (diagnosis[0] == 'feasible') != check['priced']:
                    raise Blocked('size_replay_mismatch')
            observations.append((slot, c['id'], ((c['a'], c['b']), check, diagnosis)))
    if not len(orders) == len(observations) == len(published['observations']) == 155:
        raise Blocked('unexpected_cohort')
    pairs, mismatches = join(receipts, observations)
    return pairs, mismatches, positional_errors(published)


def report(root):
    pairs, mismatches, wrong_flags = matched(root)
    groups = {g: dict(requests=0, clock=Counter(), priced=0, positive=0)
              for g in ('top4', 'other', 'unknown')}
    sizes = {}
    excluded = Counter()
    joined_errors = 0
    for (group, receipt), (direction, check, diagnosis) in pairs:
        if direction != receipt['direction'] or check['positive'] != receipt['positive']:
            raise Blocked('joined_outcome_mismatch')
        joined_errors += check['priced'] != receipt['priced']
        row = groups[group]
        row['requests'] += 1
        row['clock'][check.get('clock', 'unknown')] += 1
        row['priced'] += check['priced']
        row['positive'] += check['positive']
        if diagnosis:
            cause, q, over = diagnosis
            sizes.setdefault(cause, []).append((q, over))
        else:
            excluded[check['status']] += 1
    if joined_errors:
        raise Blocked('joined_pricing_mismatch')
    sizing = {}
    for cause, values in sizes.items():
        known = [float(q) for q, _ in values if q is not None]
        sizing[cause] = dict(requests=len(values), median_minimum_shares=median(known) if known else None,
                            above_20_shares=sum(over is True for _, over in values),
                            unknown_exposure=sum(over is None for _, over in values))
    eligible = sum(map(len, sizes.values()))
    return dict(fixture_reconciled=True, matched=len(pairs),
                positional_key_mismatches=mismatches, positional_priced_mismatches=wrong_flags,
                joined_priced_mismatches=joined_errors, budget_including_fees_and_buffer=100,
                liquidity_by_round=groups, initial_size_checks=eligible,
                excluded_from_sizing=excluded, minimum_lot_by_cause=sizing)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('frozen', type=Path)
    print(json.dumps(report(parser.parse_args().frozen), indent=2, sort_keys=True))
