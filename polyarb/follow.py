"""Bounded, observation-only comparison after a discovery scan."""
import time
from collections import Counter

from .continuous import Collector
from .forward import directory_bytes
from .health import coverage_interval
from .logic import deterministic_review
from .markets import rule_hash, token, tradable
from .pricing import Book, fresh, size_curve
from .stream import available
from .util import Blocked, digest, epoch, utc


def admit(candidate, markets, store, now, cfg):
    """Recheck both versions. Recover minimums from the exact REST records."""
    a, b = (markets[candidate[leg]] for leg in 'ab')
    if (candidate['review']['status'] != 'proven' or a['id'] == b['id']
            or deterministic_review(a, b, now)['status'] != 'proven'):
        raise Blocked('no_current_independent_proof')
    refs = candidate.get('constraint_ids') or []
    if len(refs) != 2:
        raise Blocked('missing_constraint_sources')
    legs = {}
    times = []
    for leg, m, side, ref in zip('ab', (a, b), ('no', 'yes'), refs):
        if rule_hash(m) != candidate['review']['rule_hash_'+leg]:
            raise Blocked('changed_rules')
        tradable(m, now)
        record = store.get('book', ref) if ref else None
        if not record or digest(record) != ref or record.get('origin') != 'live':
            raise Blocked('missing_or_changed_constraints')
        book = Book.parse(record, m, side)
        if not 0 <= book.received - book.sent <= cfg['max_request_latency_seconds']:
            raise Blocked('constraint_request_latency')
        times.extend((epoch(m.get('_fetched_at')), book.received))
        legs[book.token_id] = {**record, 'snapshot_id': ref}
    if len(legs) != 2 or max(times) > now + 2 or now-min(times) > cfg['catalog_ttl_seconds']:
        raise Blocked('invalid_or_stale_metadata')
    return (candidate['id'], a, b, min(times)), legs


def observe(pair, records, now, cfg):
    cid, a, b, oldest = pair
    row = {'id': cid, 'synchronized': False}
    try:
        if now-oldest > cfg['catalog_ttl_seconds']:
            raise Blocked('stale_metadata')
        ra, rb = records[token(a, 'no')], records[token(b, 'yes')]
        if not ra.get('connection_session') or ra['connection_session'] != rb['connection_session']:
            raise Blocked('connection_mismatch')
        row['refs'] = [r['tape_ref'] for r in (ra, rb)]
        row['constraints'] = [r['constraints_source_snapshot'] for r in (ra, rb)]
        ba, bb = Book.parse(ra, a, 'no'), Book.parse(rb, b, 'yes')
        fresh((ba, bb), now, cfg)
        row['synchronized'] = True
        curve = size_curve(a, b, ba, bb, now, cfg)
        row.update(status=curve['decision'], best=curve['best'])
    except KeyError:
        row['status'] = 'waiting_for_depth'
    except Blocked as exc:
        row['status'] = str(exc)
    return row


def follow(store, result, cfg):
    run = result['id']
    markets = store.get('run_markets', run)
    pairs, constraints, skipped = [], {}, Counter()
    for c in result['candidates']:
        if (c['a'] == c['b'] or c['review']['status'] != 'proven'
                or c['status'] == 'deferred_by_book_budget'):
            continue
        try:
            pair, legs = admit(c, markets, store, time.time(), cfg)
            pairs.append(pair)
            constraints.update(legs)
        except Blocked as exc:
            skipped[str(exc)] += 1
    report = {'run': run, 'requested_seconds': cfg['discovery_stream_seconds'],
              'observation_only': True, 'admitted': len(pairs), 'tokens': len(constraints),
              'skipped': dict(skipped), 'ticks': 0, 'covered_seconds': 0.0}
    if not pairs or not available():
        return {**report, 'state': 'no_eligible_pairs' if not pairs else 'websocket_unavailable'}
    limit = cfg['discovery_storage_limit_bytes']
    remaining = limit - directory_bytes(store.directory) - 2*1024*1024
    if remaining <= 0:
        return {**report, 'state': 'storage_limit'}
    root = store.directory/'discovery_stream'
    directory = (root/'rolling' if cfg.get('background') else root)/run
    tape_limit = min(cfg.get('forward_tape_limit_bytes', 512*1024*1024), remaining)
    collector = Collector(constraints, directory, {**cfg, 'forward_tape_limit_bytes': tape_limit},
                          check_sequences=True)
    counts, synchronized, valid, positive = Counter(), set(), set(), set()
    previous = None
    interval = 2
    start = time.time()
    end = start + report['requested_seconds']
    deadline = time.monotonic() + report['requested_seconds']
    report.update(started_at=utc(start), state='completed', interval_seconds=interval)
    collector.start()
    try:
        while time.time() < end and time.monotonic() < deadline:
            if cfg.get('background') and not store.get('control','watch',False):
                report['state'] = 'paused'
                break
            if store.get('control', 'emergency_stop', False):
                report['state'] = 'stopped'
                break
            if directory_bytes(store.directory) >= limit:
                report['state'] = 'storage_limit'
                break
            if collector.fatal or collector.state.constraints_invalid:
                report['state'] = collector.fatal or 'constraint_change'
                break
            collector.recover_if_stale()
            records = collector.capture(constraints)
            now = time.time()
            stream = collector.snapshot_status(now)
            if not stream['connection_healthy'] or any(
                    r['connection_session'] != stream.get('connection_session') for r in records.values()):
                records = {}
            tick = {'at': now, 'session': run, 'stream': stream}
            rows = [observe(p, records, now, cfg) for p in pairs]
            covered, _ = coverage_interval(previous, tick, interval)
            report['covered_seconds'] += covered
            report['ticks'] += 1
            previous = tick
            store.put('discovery_tick', f"{run}/{report['ticks']}", {**tick, 'rows': rows})
            for row in rows:
                counts[row['status']] += 1
                if row['synchronized']:
                    synchronized.add(row['id'])
                if 'best' in row:
                    valid.add(row['id'])
                if row['status'] == 'positive_conditional_quote':
                    positive.add(row['id'])
            time.sleep(max(0, min(now+interval-time.time(), deadline-time.monotonic(), end-time.time())))
    finally:
        collector.stop()
    if report['state']=='completed' and time.time()-end>max(10,interval*2):
        report['state']='observation_gap'
    if report['state'] == 'completed' and not report['covered_seconds']:
        report['state'] = 'no_verified_interval'
    report.update(finished_at=utc(), covered_seconds=round(report['covered_seconds'], 3),
                  frames=collector.status['frames'], reconnects=collector.status['reconnects'],
                  last_error=collector.status.get('last_error'), observations=dict(counts),
                  synchronized_pairs=len(synchronized), valid_pairs=len(valid), positive_pairs=len(positive))
    return report
