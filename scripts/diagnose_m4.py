"""Single read-only SQLite snapshot. Keep all aggregate counts apart from retained samples."""
import argparse
import gzip
import json
import re
import sys
import time
from collections import Counter
from decimal import ROUND_CEILING
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.pricing import Book, available_depth, quote
from polyarb.store import Store
from polyarb.util import Blocked, dec, digest, utc
from polyarb.worker import score


def minimum(book, step):
    shares = cost = dec(0)
    for price, size in book.asks:
        level = (size // step)*step
        units = ((book.minimum_cash-cost)/(price*step)).to_integral_value(rounding=ROUND_CEILING)
        if units*step <= level:
            floor = (book.minimum_shares/step).to_integral_value(rounding=ROUND_CEILING)
            return max(shares+units*step, floor*step)
        shares += level
        cost += level*price
    return None


def sizing(books, markets, now, cfg):
    step = dec(cfg['quantity_step'])
    sizes = [minimum(b, step) for b in books]
    common = min(available_depth(b, step) for b in books)
    if None in sizes:
        return 'leg_total_ask_value_below_cash_minimum'
    required = max(sizes)
    if required > common:
        return 'insufficient_common_depth'
    if required > dec(cfg['max_shares']):
        return 'above_share_cap'
    try:
        quote(*markets, *books, required, now, cfg)
    except Blocked as exc:
        return str(exc)
    return 'unexpected_feasible_minimum'


def distribution(values):
    return dict(n=len(values), median=round(median(values), 3) if values else None,
                maximum=round(max(values), 3) if values else None)


def read_tape(root, run):
    """Only published rounds. File rotation may race the read. Count missing refs explicitly."""
    receipts = {}
    if re.fullmatch('live-[0-9a-f]{12}', run):
        for f in (root/'discovery_stream'/'rolling'/run/'tape').glob('*.jsonl.gz'):
            try:
                with gzip.open(f, 'rt') as lines:
                    for line in lines:
                        event = json.loads(line)
                        if 'received_at' in event:
                            receipts[(f.name, event['tape_session'], event['seq'])] = event['received_at']
            except (OSError, EOFError, ValueError):
                continue
    return receipts


def timing(counts, ages, rx, skew, now, cfg):
    ttl, sync = cfg['max_book_age_seconds'], cfg['max_book_skew_seconds']
    stale = sum(age > ttl for age in ages)
    counts['exchange_stale_'+str(stale)] += 1
    if skew > sync:
        counts['exchange_skew'] += 1
    if None in rx:
        counts['unknown_receipt'] += 1
        return
    if max(now-x for x in rx) > ttl:
        counts['old_receipt'] += 1
    if abs(rx[0]-rx[1]) > sync:
        counts['receipt_skew'] += 1
    if stale and all(now-x <= ttl for x in rx):
        counts['old_exchange_recent_receipts'] += 1


def report(directory):
    initial, final, stream, sizing_blocks = (Counter() for _ in range(4))
    rest_time = dict(stale_book=Counter(), asynchronous_books=Counter())
    push_time = dict(stale_book=Counter(), asynchronous_books=Counter())
    missing, evicted, tapes, costs = [], [], {}, []
    required_sizes, blocked_caps = [], []
    rest_ages, delays, skew, recovery, methods = [], [], [], Counter(), Counter()
    ticks_read = 0
    with Store.readonly(directory).snapshot() as s:
        plan = s.get('worker','plan')
        cfg = s.get('worker','config')
        pulse = s.get('worker','pulse')
        now = time.time()
        slots = sorted(s.all('measurement_slot', plan['slots']+1), key=lambda r:r['slot'])
        scored = score(plan, slots, pulse, now)
        if digest(cfg) != plan['config_id']:
            raise Blocked('changed_worker_configuration')
        for row in slots:
            run = row.get('run')
            if not run:
                missing.append(row['slot'])
                continue
            summary = s.get('scout_round',run)
            final.update(summary['blocked'])
            original = s.get('initial_run',run)
            published = s.get('run',run)
            if not (original and published):
                evicted.append(row['slot'])
                continue
            outcomes = {c['id']:c for c in published['candidates']}
            for c in original['candidates']:
                if 'first_quote' not in c:
                    continue
                status = c.get('quote_error',c['status'])
                initial[status] += 1
                end = outcomes[c['id']]
                if not c.get('curve') and end.get('curve'):
                    recovery[status] += 1
                if end.get('curve'):
                    costs.append(float(end['curve']['best']['net_floor']))
                if not c.get('decision_books'):
                    continue
                raw = [s.get('book', ref) for ref in c['decision_books']]
                markets = [s.get('market', ref) for ref in c['decision_metadata']]
                if ([digest(v) for v in raw] != c['decision_books']
                        or [digest(m) for m in markets] != c['decision_metadata']):
                    raise Blocked('unavailable_decision_inputs')
                methods.update([','.join(r['method'] for r in raw)])
                books = [Book.parse(r, m, side) for r, m, side in zip(raw, markets, ('no','yes'), strict=True)]
                at = c['decision_at']
                ages = [at-b.exchange for b in books]
                delta = abs(books[0].exchange-books[1].exchange)
                if status in rest_time:
                    timing(rest_time[status], ages, [b.received for b in books], delta, at, cfg)
                    if status == 'stale_book':
                        rest_ages.append(max(ages))
                        delays.append(max(b.received-b.sent for b in books))
                    else:
                        skew.append(delta)
                if status.startswith('no_feasible_size:'):
                    reason = sizing(books, markets, at, cfg)
                    sizing_blocks[reason] += 1
                    step = dec(cfg['quantity_step'])
                    minima = [minimum(b, step) for b in books]
                    if None not in minima:
                        required_sizes.append(float(max(minima)))
                        if max(minima) > dec(cfg['max_unhedged_shares']):
                            blocked_caps.append(float(max(minima)))
            tapes[run] = []
            for n in range(1, row['stream']['ticks']+1):
                tick = s.get('discovery_tick', f'{run}/{n}')
                if not tick:
                    raise Blocked('missing_retained_tick')
                ticks_read += 1
                for point in tick['rows']:
                    stream[point['status']] += 1
                    if point['status'] in push_time:
                        tapes[run].append((tick['at'], point))
    # Release the SQLite snapshot before decompressing external tape files.
    for run, points in tapes.items():
        receipts = read_tape(directory, run)
        last = {}
        for at, p in points:
            refs = [(r['file'],r['tape_session'],r['seq']) for r in p['refs']]
            rx = [receipts.get(ref) for ref in refs]
            counts = push_time[p['status']]
            timing(counts, [p['age_a'],p['age_b']], rx, p['skew'], at, cfg)
            if last.get(p['id']) == refs:
                counts['same_refs_as_previous_blocked_observation'] += 1
            last[p['id']] = refs
    fields = ('scheduled_wall_seconds','elapsed_wall_seconds','actual_runtime_seconds',
              'requested_observation_seconds','verified_observation_seconds','priceable_seconds',
              'coverage_of_request','coverage_of_full_wall','max_remaining_coverage',
              'complete_rounds','last_book_success','last_valid_pair_at','counts','observations',
              'clock_anomalies','worker_alive','heartbeat_age_seconds','state','permanent_blockers')
    return dict(as_of=utc(now), code_id=plan['code_id'], config_id=plan['config_id'],
                schedule_start=utc(plan['start']), schedule_end=utc(plan['end']),
                aggregate={key:scored[key] for key in fields}, unpublished_slots=missing,
                publication_gaps_seconds=[round(g['seconds'],3) for g in scored['gaps_over_15_minutes']],
                final_blocked=final, excluded_detail_slots=evicted,
                retained=dict(initial=initial, recovered_to_priced=recovery, methods=methods,
                              rest_timing=rest_time, oldest_stale_age_seconds=distribution(rest_ages),
                              slowest_request_on_stale_seconds=distribution(delays),
                              asynchronous_exchange_skew_seconds=distribution(skew),
                              size_block_causes=sizing_blocks, minimum_pair_shares=distribution(required_sizes),
                              above_sequential_exposure_cap=len(blocked_caps),
                              best_final_net_dollars=distribution(costs),
                              ticks_read=ticks_read, push=stream, push_timing=push_time))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    print(json.dumps(report(parser.parse_args().directory), indent=2, sort_keys=True))
