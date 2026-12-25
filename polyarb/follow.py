"""Bounded follow-up. Only the continuous paper worker may recover a scan quote."""
import time
from collections import Counter

from .continuous import Collector
from .forward import directory_bytes
from .health import coverage_interval
from .certificates import recertify, check_binding
from .markets import rule_hash, token, tradable
from .pricing import Book, fresh, size_curve
from .stream import available
from .util import Blocked, digest, epoch, utc


def admit(candidate, markets, store, now, cfg):
    """Recheck both versions. Recover minimums from the exact REST records."""
    a, b = (markets[candidate[leg]] for leg in 'ab')
    if a['id'] == b['id']:
        raise Blocked('no_current_independent_proof')
    check_binding(candidate['review'], a, b)
    recertify(store, candidate['review'], a, b, now, cfg)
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


def bind(records, sources):
    """A token can occur in several REST batches. Keep the pair's own evidence."""
    if sources is None:
        return records
    bound={}
    for tid,source in sources.items():
        r=records[tid]
        for k in ('asset_id','market','min_order_size','tick_size','neg_risk'):
            if source['raw'].get(k)!=r['raw'].get(k):
                raise Blocked('stream_constraints_differ_from_pair')
        bound[tid]={**r,'constraints_source_snapshot':source['snapshot_id']}
    return bound


def observe(pair, records, now, cfg, curves=None, sources=None):
    cid, a, b, oldest = pair
    row = {'id': cid, 'synchronized': False}
    try:
        if now-oldest > cfg['catalog_ttl_seconds']:
            raise Blocked('stale_metadata')
        records=bind(records,sources)
        ra, rb = records[token(a, 'no')], records[token(b, 'yes')]
        if not ra.get('connection_session') or ra['connection_session'] != rb['connection_session']:
            raise Blocked('connection_mismatch')
        row['refs'] = [r['tape_ref'] for r in (ra, rb)]
        row['constraints'] = [r['constraints_source_snapshot'] for r in (ra, rb)]
        ba, bb = Book.parse(ra, a, 'no'), Book.parse(rb, b, 'yes')
        row.update(age_a=now-ba.exchange,age_b=now-bb.exchange,skew=abs(ba.exchange-bb.exchange))
        fresh((ba, bb), now, cfg)
        row['synchronized'] = True
        curve = size_curve(a, b, ba, bb, now, cfg)
        expiry = min(oldest + cfg['catalog_ttl_seconds'], epoch(a['endDate']), epoch(b['endDate']),
                     min(ba.sent, ba.received, ba.exchange, bb.sent, bb.received, bb.exchange)
                     + cfg['max_book_age_seconds'])
        row.update(status=curve['decision'], best=curve['best'], priceable_until=expiry,
                   receipt_at=max(ba.received, bb.received), latest_exchange_at=max(ba.exchange, bb.exchange))
        if curves is not None:
            curves[cid]=curve
    except KeyError:
        row['status'] = 'waiting_for_depth'
    except Blocked as exc:
        row['status'] = str(exc)
    return row


def recover(store, result, markets, records, curves, tick, now, sources=None):
    """Keep one confirmed recovery per pair, and any later first positive quote."""
    upgraded=[]
    for c in result['candidates']:
        curve=curves.get(c['id'])
        if not curve or c['status']=='positive_conditional_quote':
            continue
        if c.get('curve') and curve['decision']!='positive_conditional_quote':
            continue
        reason=c.get('quote_error','')
        if not c.get('curve') and reason not in ('stale_book','asynchronous_books','empty_ask_book') and not reason.startswith('no_feasible_size:'):
            continue
        a,b=markets[c['a']],markets[c['b']]
        snapshots=bind(records,sources[c['id']] if sources is not None else None)
        ra,rb=snapshots[token(a,'no')],snapshots[token(b,'yes')]
        if (not ra.get('connection_session') or ra['connection_session']!=rb.get('connection_session')
                or [r['constraints_source_snapshot'] for r in (ra,rb)]!=c['constraint_ids']):
            continue
        try:
            books=[Book.parse(r,m,side) for r,m,side in ((ra,a,'no'),(rb,b,'yes'))]
            fresh(books,now,result['config'])
            if any(r['origin']!='live' or not r.get('tape_ref') for r in (ra,rb)):
                continue
        except Blocked:
            continue
        ids=[store.evidence('book',r) for r in (ra,rb)]
        c.setdefault('initial_quote', {k:c[k] for k in ('status','quote_error','book_ids','quote_sample_received_at','curve',
                                                        'decision_at','decision_books','decision_metadata') if k in c})
        c.pop('quote_error',None)
        c.update(decision_books=ids,decision_at=now,decision_metadata=[store.evidence('market',m) for m in (a,b)],
                 status=curve['decision'],curve=curve,book_ids=ids,
                 quote_sample_received_at=max(ra['received_at'],rb['received_at']),
                 stream_tick=tick,stream_checked_at=utc(now))
        store.event(result['id'],'stream_repriced',dict(candidate=c['id'],tick=tick,books=ids,
                    previous=c['initial_quote']['status'],decision=c['status'],at=utc(now)))
        if c['status']=='positive_conditional_quote':
            upgraded.append(c)
    return upgraded


def summarize(result, report):
    candidates=result['candidates']
    resumed=[c for c in candidates if c.get('initial_quote',{}).get('quote_error')]
    report.update(recovered_pairs=len(resumed),
                  recovered_by_reason=dict(Counter(c['initial_quote']['quote_error'] for c in resumed)))
    result['rest_valid_quotes']=result['valid_quotes']
    result['rest_positive_quotes']=result['positive_snapshot_quotes']
    result['valid_quotes']=sum(bool(c.get('curve')) for c in candidates)
    result['positive_snapshot_quotes']=sum(c['status']=='positive_conditional_quote' for c in candidates)
    result['quote_reasons']=dict(Counter(c.get('quote_error',c['status']) for c in candidates))
    result['latest_valid_pair_at']=max((utc(c['quote_sample_received_at']) for c in candidates if c.get('curve')),default=None)


def follow(store, result, cfg, *, paper=False):
    run = result['id']
    markets = store.get('run_markets', run)
    pairs, constraints, skipped = [], {}, Counter()
    sources={}
    for c in result['candidates']:
        if (c['a'] == c['b'] or c['review']['status'] != 'proven'
                or c['status'] == 'deferred_by_book_budget'):
            continue
        try:
            pair, legs = admit(c, markets, store, time.time(), cfg)
            pairs.append(pair)
            sources[c['id']]=legs
            constraints.update(legs)
        except Blocked as exc:
            skipped[str(exc)] += 1
    active=bool(paper and cfg.get('background') and result.get('mode')=='LIVE_PUBLIC_DATA_PAPER_ONLY')
    report = {'run': run, 'requested_seconds': cfg['discovery_stream_seconds'],
              'observation_only': not active, 'admitted': len(pairs), 'tokens': len(constraints),
              'skipped': dict(skipped), 'ticks': 0, 'covered_seconds': 0.0, 'priceable_seconds': 0.0,
              'verified_intervals': [], 'priceable_intervals': []}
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
            # Repeated handshake failures with no data should not hold the
            # scanner for the entire follow window. Next cycle starts with
            # fresh REST depth and a new subscription. Never credit the gap.
            if (active and now-start>=15 and not collector.status['frames']
                    and collector.status['reconnects']>=2 and not stream['connection_healthy']):
                report['state']='no_frames_retry_next_scan'
                break
            if not stream['connection_healthy'] or any(
                    r['connection_session'] != stream.get('connection_session') for r in records.values()):
                records = {}
            tick = {'at': now, 'session': run, 'stream': stream}
            curves={}
            rows = [observe(p, records, now, cfg, curves, sources[p[0]]) for p in pairs]
            tick['priced']=[r['id'] for r in rows if 'best' in r]
            if cfg.get('measurement_only'):
                # Replace even on failed ticks. Bound availability by the next missed sample.
                priced = [r for r in rows if 'best' in r]
                latest = dict(at=now, pairs=len(priced))
                if priced:
                    witness = max(priced, key=lambda r: r['priceable_until'])
                    latest.update(receipt_at=witness['receipt_at'], latest_exchange_at=witness['latest_exchange_at'],
                                  priceable_until=min(witness['priceable_until'], end, now+2*interval))
                store.put('connection','measurement_tick',latest)
            covered, gap = coverage_interval(previous, tick, interval)
            tick['gap']=gap
            if covered:
                window=[previous['at'],now]
                report['verified_intervals'].append(window)
                if set(previous['priced']).intersection(tick['priced']):
                    report['priceable_seconds']+=covered
                    report['priceable_intervals'].append(window)
            report['covered_seconds'] += covered
            report['ticks'] += 1
            previous = tick
            store.put('discovery_tick', f"{run}/{report['ticks']}", {**tick, 'rows': rows})
            if active and curves:
                # Never combine different ticks, or a REST leg and a stream leg.
                ready=recover(store,result,markets,records,curves,report['ticks'],now,sources)
                if ready and not result['trades_this_run'] and not report.get('paper_attempted'):
                    from .http import Http
                    from .markets import MarketClient
                    from .pipeline import paper_choices
                    from .util import dec
                    ready.sort(key=lambda c:dec(c['curve']['best']['net_floor']),reverse=True)
                    report['paper_attempted']=True
                    client=MarketClient(Http(cfg,store),store,cfg)
                    trades,errors=paper_choices(store,client,cfg,run,markets,ready)
                    result['trades_this_run'].extend(t['id'] for t in trades)
                    result['execution_errors'].extend(errors)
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
        if cfg.get('measurement_only'):
            store.put('connection','measurement_tick',dict(at=time.time(),pairs=0))
    if report['state']=='completed' and time.time()-end>max(10,interval*2):
        report['state']='observation_gap'
    if report['state'] == 'completed' and not report['covered_seconds']:
        report['state'] = 'no_verified_interval'
    if active:
        summarize(result,report)
    report.update(unnumbered_updates=getattr(collector.state,'unnumbered',0),
                  finished_at=utc(), covered_seconds=round(report['covered_seconds'], 3),
                  frames=collector.status['frames'], reconnects=collector.status['reconnects'],
                  last_error=collector.status.get('last_error'), observations=dict(counts),
                  synchronized_pairs=len(synchronized), valid_pairs=len(valid), positive_pairs=len(positive))
    return report
