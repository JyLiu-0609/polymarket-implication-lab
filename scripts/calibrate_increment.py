"""Offline counting calibration with synthetic threshold cards. No model or validation data."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.demo import DEMO_NOW, fixtures
from polyarb.logic import deterministic_review
from polyarb.markets import token
from polyarb.pricing import Book, size_curve
from polyarb.util import Blocked, digest, load_config

FAMILY = 'synthetic-BTC-2026'
# Ordered market IDs are threshold levels in thousands of dollars, all in one family.
# Both retrieval lists are scripted fixtures, independent of outcomes.
FULL = ((160, 100), (100, 150), (161, 100), (162, 100), (163, 100), (164, 100),
        (165, 100), (166, 100), (167, 100), (170, 100), (100, 171))
FIXED = ((180, 100), (181, 100), (150, 100), (170, 100), (171, 100), (100, 180),
         (182, 100), (183, 100), (160, 100))
REVIEWS, PRICES = 9, 2


def freeze():
    """Build one common input snapshot before scoring either arm."""
    base = fixtures()[-1]
    levels = sorted({v for pair in FULL + FIXED for v in pair})
    markets, books = {}, {}
    for level in levels + [184]:
        mid = f'calibration-{level}'
        market = dict(base, id=mid, conditionId=mid, questionID=mid, slug=mid,
                      clobTokenIds=json.dumps([mid + '-yes', mid + '-no']),
                      question=f'Will Bitcoin reach ${level},000 by December 31, 2026?')
        if level == 182:
            market['additionalContext'] = 'Synthetic unresolved clarification'
        markets[level] = market
        # Keep receipt current even for the intentionally stale exchange timestamp.
        for side in ['no', 'yes']:
            price = '.35' if side == 'no' and level > 100 else '.90'
            if side == 'yes' and level == 100:
                price = '.55'
            tid = token(market, side)
            stamp = DEMO_NOW - (31 if level == 181 else 0)
            raw = dict(asset_id=tid, market=mid, timestamp=str(int(stamp * 1000)),
                       tick_size='.01', min_order_size='5', asks=[dict(price=price, size='80')])
            books[tid] = dict(raw=raw, sent_at=DEMO_NOW - .05, received_at=DEMO_NOW,
                              origin='synthetic')
    # Each world represents one possible maximum relative to all integer thresholds.
    oracle = {(a, b): next((x for x in range(99, 185) if x >= a and x < b), None)
              for a, b in FULL + FIXED if 182 not in (a, b)}
    return dict(family=FAMILY, at=DEMO_NOW, cfg=load_config(), markets=markets, books=books,
                groups=[levels, [184]], offscreen_probe=(184, 100), late_level=183,
                full=FULL, fixed=FIXED, reviews=REVIEWS, prices=PRICES,
                witnesses=[(a, b, x) for (a, b), x in sorted(oracle.items())])


def quote(snapshot, a, b):
    def parse(market, side):
        return Book.parse(snapshot['books'][token(market, side)], market, side)
    try:
        return size_curve(a, b, parse(a, 'no'), parse(b, 'yes'),
                          snapshot['at'], snapshot['cfg'])['decision']
    except Blocked as exc:
        return str(exc)


def hit(pair, control):
    if pair in control:
        return 'direct'
    if pair[::-1] in control:
        return 'reverse'
    return None


def score(snapshot, nominations):
    full = snapshot['full']
    control = full[:snapshot['reviews']]
    oracle = {(a, b): x for a, b, x in snapshot['witnesses']}
    if len(set(nominations)) != len(nominations) or len(nominations) != snapshot['reviews']:
        raise ValueError('inconsistent review budget or duplicate nomination')
    rows = []
    attempts = 0
    for pair in nominations:
        if not any(set(pair) <= set(group) for group in snapshot['groups']):
            raise ValueError('nomination outside shared visibility')
        a, b = (snapshot['markets'][level] for level in pair)
        at = snapshot['at']
        known = at + 1 if snapshot['late_level'] in pair else at
        status = deterministic_review(a, b, known)['status']
        if known > at:
            status = 'late'
        elif status not in ('proven', 'rejected'):
            status = 'unknown'
        elif pair not in oracle or (status == 'proven') != (oracle[pair] is None):
            raise ValueError('review contradicts independent finite-world oracle')
        decision = None
        if status == 'proven' and attempts < snapshot['prices']:
            attempts += 1
            decision = quote(snapshot, a, b)
        full_hit = hit(pair, full)
        budget_hit = hit(pair, control)
        rows.append(dict(direction=list(pair), family=snapshot['family'], review=status,
                         counterexample=oracle.get(pair), full_hit=full_hit, budget_hit=budget_hit,
                         eligible=full_hit is None,
                         budget_only_omission=bool(full_hit and not budget_hit),
                         incremental_proof=not full_hit and status == 'proven', quote=decision))
    incremental = [r for r in rows if r['incremental_proof']]
    priced = sum(r['quote'] in ('positive_conditional_quote', 'no_positive_size') for r in incremental)
    families = {r['family'] for r in incremental}
    full_families = {snapshot['family'] for _ in full}  # Every level is the same asset and window.
    tested = sum(r['quote'] is not None for r in incremental)
    return dict(nominations=len(nominations), reviewed=len(rows), pricing_attempts=attempts,
                eligible_directions=sum(r['eligible'] for r in rows),
                incremental_directions=len(incremental),
                incremental_families=len(families), families_absent_from_full=len(families - full_families),
                incremental_positive=sum(r['quote'] == 'positive_conditional_quote' for r in incremental),
                incremental_pricing_attempts=tested,
                incremental_priceable=priced,
                incremental_priceable_rate=priced / tested if tested else None,
                rows=rows)


def run(held_out=()):
    if FAMILY in held_out:
        raise ValueError('development family overlaps held-out families')
    snapshot = freeze()
    manifest = digest(snapshot)
    probe = snapshot['offscreen_probe']
    if any(set(probe) <= set(group) for group in snapshot['groups']):
        raise ValueError('offscreen probe became visible')
    control = score(snapshot, snapshot['full'][:snapshot['reviews']])
    fixed = score(snapshot, snapshot['fixed'])
    if digest(snapshot) != manifest or control['pricing_attempts'] != fixed['pricing_attempts']:
        raise ValueError('changed snapshot or unequal pricing attempts')
    return dict(source='synthetic_fixed_nominations', manifest_sha256=manifest,
                model_calls=0, real_increment=None, not_co_visible=[list(probe)],
                full_control=[list(pair) for pair in snapshot['full']], control=control, fixed=fixed)


if __name__ == '__main__':
    print(json.dumps(run(), indent=2, sort_keys=True))
