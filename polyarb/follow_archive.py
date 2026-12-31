"""Private snapshots of published follow observations. Never load the paper ledger."""
import base64
from bisect import bisect_right
from collections import Counter, defaultdict
import gzip
import io
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .continuous import DepthState
from .follow_clocks import inputs, measure, receipts
from .markets import rule_hash, tradable
from .observation_window import PRICED, cost_fields, require
from .pricing import Book, Fee, quote, sweep
from .receipt import POLICY, public_book, subset, terms
from .util import Blocked, dec, digest, epoch

TAPE = r'[0-9]{8}T[0-9]{2}-[0-9a-f]{32}\.jsonl\.gz'
MAX_TAPE = 3 * 1024**2
MAX_EXPANDED = 32 * 1024**2
RUN = r'live-[0-9a-f]{12}'
LIMITS = (*POLICY, 'min_net_profit')
STREAM = set('state connections reconnects frames last_depth_at connection_session error updated_at '
             'connection_healthy last_pong_at last_error transport_state'.split())
ROW = set('id synchronized refs constraints age_a age_b skew status best priceable_until '
          'receipt_at latest_exchange_at'.split())
COST = set('gross_floor floor_after_fees conditions document_sensitivity quantity a b fee_a fee_b '
           'spend buffer capital conditional_payout_floor net_floor return_on_capital payoff_table '
           'common_depth snapshot_a snapshot_b age_a age_b skew_seconds maturity settlement_time_known '
           'maturity_note abnormal_resolution_floor relation_failure_loss normal_binary_assumption '
           'execution_ready minimum_policy request_latency_measured_a request_latency_measured_b'.split())


def _check_ticks(ticks):
    for tick in ticks:
        require(set(tick) <= {'at','session','stream','rows','priced','gap'} and
                set(tick['stream']) <= STREAM and not tick['stream'].get('error')
                and not tick['stream'].get('last_error'), 'private_or_incomplete_stream')
        for row in tick['rows']:
            require(set(row) <= ROW and set(row.get('best',{})) <= COST
                    and all(set(ref)=={'seq','tape_session','file'} for ref in row.get('refs',[])),
                    'unsupported_tick_fields')


def _check_frame(record):
    # Whitelist only public channel payloads. Do not copy reconnect errors.
    fields = {'kind','connection_session','seq','tape_session'}
    if record['kind']=='subscription':
        require(set(record) <= fields|{'at','tokens'},'invalid_subscription')
        return
    require(record['kind']=='events' and set(record) <= fields|{'received_at','events'},
            'stream_gap_or_error')
    for event in record['events']:
        allowed = set('event_type asset_id market timestamp hash seq epoch version tick_size '
                      'min_order_size neg_risk last_trade_price bids asks price_changes '
                      'price side size fee_rate_bps best_bid best_ask spread'.split())
        require(set(event) <= allowed, 'unsupported_public_frame')
        for side in ('asks','bids'):
            require(all(set(x)=={'price','size'} for x in event.get(side,[])),'unsupported_level')
        for change in event.get('price_changes',[]):
            require(set(change)<=allowed-{'price_changes','bids','asks'},'unsupported_change')


def _checked_tape(raw, remaining, *, capture=False):
    """Keep the replay format strict. Only capture may omit an empty trade reference."""
    projected = bytearray()
    changed = False
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        while line := stream.readline(2**20+1):
            remaining -= len(line)
            require(len(line) <= 2**20 and remaining >= 0, 'tape_read_limit')
            record = json.loads(line)
            edit = False
            if capture and record['kind']=='events':
                for event in record['events']:
                    if event.get('event_type')=='last_trade_price' and event.get('transaction_hash')=='':
                        del event['transaction_hash']
                        edit = True
            _check_frame(record)
            if edit:
                line = json.dumps(record,separators=(',',':'),allow_nan=False).encode()+b'\n'
                changed = True
            if capture:
                require(len(line)<=2**20 and len(projected)+len(line)<=MAX_EXPANDED, 'tape_read_limit')
                projected.extend(line)
        require(stream.tell()>0, 'empty_tape')
    return (gzip.compress(projected,mtime=0) if changed else raw), remaining


def _files(root, rid):
    require(re.fullmatch(RUN, rid), 'bad_round')
    directory = root / 'discovery_stream' / 'rolling' / rid / 'tape'
    require(directory.resolve().is_relative_to(root.resolve()) and directory.is_dir()
            and not any(p.is_symlink() for p in [directory, *directory.parents[:3]]), 'missing_tape')
    files = sorted(directory.glob('*.jsonl.gz'))
    require(1 <= len(files) <= 2, 'missing_tape')
    parts = []
    budget = MAX_TAPE
    expanded = MAX_EXPANDED
    for path in files:
        require(re.fullmatch(TAPE, path.name) and path.is_file() and not path.is_symlink(), 'invalid_tape')
        with path.open('rb') as f:
            data = f.read(budget+1)
        budget -= len(data)
        require(data and budget >= 0, 'compressed_tape_limit')
        data, expanded = _checked_tape(data,expanded,capture=True)
        parts.append([path.name, base64.b64encode(data).decode('ascii')])
    return parts


def _restore(directory, files):
    # Only the collector's own flat, bounded filenames are materialized.
    require(1 <= len(files) <= 2, 'missing_tape')
    compressed = MAX_TAPE
    expanded = MAX_EXPANDED
    for name, content in files:
        require(re.fullmatch(TAPE, name), 'invalid_tape')
        raw = base64.b64decode(content, validate=True)
        compressed -= len(raw)
        require(raw and compressed >= 0, 'compressed_tape_limit')
        raw, expanded = _checked_tape(raw,expanded)
        with (directory/name).open('xb') as f:
            f.write(raw)


def project(view, summary, directory):
    """Capture every request denominator, original checks and matching public data only."""
    rid = summary['id']
    saved = {}
    report, cfg, ticks, pairs = inputs(view, rid, saved=saved)
    require(pairs, 'no_timed_pairs')
    require(len(report['entries']) <= 128, 'too_many_requests')
    run = view.get('run',rid)
    if 'attempt' in run:
        final = view.get('round_transition',run['attempt']+'/completed')
        require(run.get('publication')=='final' and final and final.get('sha256')==digest(run),
                'unverified_publication')
    markets = view.get('run_markets',rid)
    require(not run.get('markets_id') or run['markets_id']==digest(markets), 'changed_markets')
    require(not run.get('config_id') or run['config_id']==digest(cfg), 'changed_policy')
    proposal = subset(summary, ('id','at','first','repeat','checks','valid','positive'))
    stream = subset(summary['stream'], ('run','started_at','finished_at','requested_seconds',
            'interval_seconds','ticks','covered_seconds','observations','admitted','valid_pairs',
            'synchronized_pairs','state','observation_only'))
    proposal['stream'] = stream
    header = subset(run, ('id','mode','finished_at','quote_attempts','valid_quotes'))
    header.update(config={k:cfg[k] for k in LIMITS}, stream_observation=stream, candidates=[])
    books = {}
    selected = {}
    for c in run['candidates']:
        if 'first_quote' not in c:
            continue
        item = subset(c, ('id','a','b','family','first_quote','status','quote_error',
                          'constraint_ids','stream_tick','stream_checked_at','proof_withdrawn'))
        initial = c.get('initial_quote', c.get('initial'))
        if initial:
            item['initial_quote'] = subset(initial, ('quote_error','status'))
        item['review'] = subset(c['review'], ('a','b','rule_hash_a','rule_hash_b'))
        for leg in 'ab':
            selected[c[leg]] = terms(markets[c[leg]])
        for ref in c.get('constraint_ids',[]):
            if ref:
                books[ref] = public_book(view.get('book',ref))
        first = initial or c
        if first['status'] in PRICED:
            item['initial_cost'] = cost_fields(first['curve']['best'])
            item['initial_receipts'] = first['book_ids']
            item['initial_at'] = first.get('decision_at')
        if c['id'] in pairs and c['status'] in PRICED:
            # Verify the published upgrade before discarding everything unrelated to replay.
            from .observation_window import replay_cost
            result = replay_cost(view,run,c,markets,ticks)
            require(result['state']=='cost_matched','unverified_upgrade')
            item['book_ids'] = c['book_ids']
        header['candidates'].append(item)
    _check_ticks(ticks)
    files = _files(directory,rid)
    original = measure(directory/'discovery_stream'/'rolling'/rid/'tape',
                       report,cfg,ticks,pairs,saved)
    return dict(summary=proposal,run=header,markets=selected,books=books,ticks=ticks,files=files,
                clock_pin=report['clock_pin'],measurement=digest(original))


class _Frozen:
    """The small read interface consumed by follow_clocks.inputs. No database fallback."""
    def __init__(self, source):
        rid = source['summary']['id']
        self.objects = {'scout_round':{rid:source['summary']}, 'run':{rid:source['run']},
                        'run_markets':{rid:source['markets']}, 'book':source['books'],
                        'discovery_tick':{f'{rid}/{i}':t for i,t in enumerate(source['ticks'],1)}}

    def get(self, kind, key):
        return self.objects[kind].get(key)


def _scenarios(markets, books, at, cfg):
    # The historical evidence is fixed. These quantities never count as more observations.
    for n in (5,10,25,50,100):
        try:
            require(n <= dec(cfg['max_shares']), 'above_share_limit')
            q = quote(*markets,*books,n,at,cfg)
        except Blocked as exc:
            yield dict(quantity=n,reason=str(exc))
        else:
            yield dict(quantity=n,spend=q['spend'],fees=q['a']['fees']+q['b']['fees'],
                       capital=q['capital'],reserve=q['buffer'])


class AskActivity:
    """Post-frame, same-session changes in intervals with two verified endpoints."""
    def __init__(self, pairs):
        self.pairs = pairs
        self.tracked = {token for tokens in pairs.values() for token in tokens}
        self.previous = {}
        self.updates = defaultdict(list)
        self.changes = defaultdict(list)

    def record(self, key, received, book):
        connection, token = key[0],key[-1]
        if token not in self.tracked:
            return
        leg = connection,token
        asks = sorted((dec(row['price']),dec(row['size'])) for row in book['asks'])
        require(all(0 < p < 1 and size > 0 for p,size in asks)
                and len({p for p,_ in asks})==len(asks), 'invalid_ask_ladder')
        if leg in self.previous:
            self.updates[leg].append(received)
            if asks != self.previous[leg]:
                self.changes[leg].append(received)
        self.previous[leg] = asks

    def summary(self, cid, ticks, checks):
        if not checks:
            return None
        # compare() has verified ordering, both references, clock policy and continuity.
        counts = dict(intervals=len(checks), updates=[0,0], changes=[0,0])
        for right,*_ in checks:
            left,end = ticks[right-2:right]
            conn = left['stream']['connection_session']
            for leg,tid in enumerate(self.pairs[cid]):
                for name,times in (('updates',self.updates),('changes',self.changes)):
                    points = times[conn,tid]
                    counts[name][leg] += bisect_right(points,end['at'])-bisect_right(points,left['at'])
        return counts


def recovery_cost(originals, markets, books, actual, at, cfg):
    """Historical ask arithmetic only. 'actual' is the verified later quote, never a fill."""
    qty = actual['quantity']
    try:
        old = []
        for rec,m,side,b in zip(originals,markets,('no','yes'),books,strict=True):
            require(rec['origin']=='live' and 'tape_ref' not in rec
                    and rec.get('request_latency_measured',True) is True, 'invalid_rest_source')
            raw = public_book(rec)['raw']
            require(isinstance(raw.get('asks'),list) and raw.get('market')==m['conditionId'],
                    'invalid_rest_source')
            prev = Book.parse(rec,m,side)
            require(prev.token_id==b.token_id and prev.tick==b.tick and
                    prev.minimum_shares==b.minimum_shares, 'changed_constraints')
            require(0 < prev.exchange <= prev.received+2 and
                    0 <= prev.received-prev.sent <= cfg['max_request_latency_seconds'],
                    'invalid_book_timestamps')
            require(prev.exchange <= b.exchange, 'exchange_regressed')
            require(prev.exchange < b.exchange or prev.asks==b.asks, 'ambiguous_exchange_time')
            require(prev.asks, 'empty_ask_book')
            old.append(prev)
        received = max(b.received for b in old)
        require(all(received <= b.received <= at for b in books), 'overlapping_receipts')
        fills = []
        for leg,b,m in zip('ab',old,markets,strict=True):
            try:
                fills.append(sweep(b,qty,Fee.market(m),step=dec(cfg['quantity_step'])))
            except Blocked as exc:
                return dict(state='unknown',reason=str(exc),leg=leg)
        before = sum(f['notional']+f['fees'] for f in fills)
        require(before+actual['buffer'] <= dec(cfg['budget_per_trade']), 'over_budget')
    except Blocked as exc:
        return dict(state='unknown',reason=str(exc))
    except (TypeError,ValueError,KeyError,ArithmeticError,AttributeError,OverflowError):
        return dict(state='unknown',reason='invalid_rest_source')
    legs = [actual[k]['notional']+actual[k]['fees']-f['notional']-f['fees']
            for k,f in zip('ab',fills,strict=True)]
    delta = actual['spend']-before
    require(sum(legs)==delta, 'recovery_cost_mismatch')
    return dict(state='changed' if delta else ('offset' if any(legs) else 'same'),
                elapsed=at-received,before=before,after=actual['spend'],
                before_fees=sum(f['fees'] for f in fills),
                after_fees=actual['a']['fees']+actual['b']['fees'],delta=delta,legs=legs,
                old_levels=[f['fills'] for f in fills],new_levels=[actual[k]['fills'] for k in 'ab'],
                advanced=[x.exchange<y.exchange for x,y in zip(old,books)],
                top_changed=[x.asks[0][0]!=y.asks[0][0] for x,y in zip(old,books)],
                depth_changed=[x.asks!=y.asks for x,y in zip(old,books)])


def _prices(source, directory, pairs, comparisons, scenarios=None, activity=None):
    """Recompute each observed timed-pair price at its saved size, including later ticks."""
    candidates = {c['id']:c for c in source['run']['candidates']}
    cfg = source['run']['config']
    depths = {}
    targets = []
    for n, tick in enumerate(source['ticks'], 1):
        conn = tick['stream'].get('connection_session')
        for row in tick['rows']:
            cid = row['id']
            if cid not in pairs or row['status'] not in PRICED:
                continue
            keys = [(conn,r['file'],r['tape_session'],r['seq'],tid)
                    for r,tid in zip(row['refs'],pairs[cid],strict=True)]
            depths.update(dict.fromkeys(keys))
            targets.append((n,tick['at'],row,keys))
    if not targets and activity is None:
        return []
    trace = receipts(directory,depths,on_depth=activity.record if activity else None)
    prices = []
    for n,at,row,keys in targets:
        c = candidates[row['id']]
        state = DepthState(pairs[c['id']])
        state.reset(keys[0][0])
        sources = {}
        markets = []
        for name, key, ref, pointer in zip('ab',keys,row['constraints'],row['refs'],strict=True):
            tid = key[-1]
            m = source['markets'][c[name]]
            tradable(m,at)
            markets.append(m)
            rest = source['books'][ref]
            require(0 <= rest['received_at']-rest['sent_at'] <= cfg['max_request_latency_seconds']
                    and all(0 <= at-t <= cfg['catalog_ttl_seconds'] for t in
                            (rest['received_at'],epoch(m['_fetched_at']))), 'stale_constraints')
            sources[tid] = dict(rest,snapshot_id=ref)
            state.cache[tid] = depths[key]
            state.refs[tid] = pointer
            state.receipts[tid] = trace[key][1]
        records = state.capture(sources)
        books = []
        for key,m,side in zip(keys,markets,('no','yes'),strict=True):
            record = records[key[-1]]
            require(all(record['raw'].get(k)==sources[key[-1]]['raw'].get(k)
                        for k in ('market','asset_id','tick_size','min_order_size','neg_risk')),
                    'changed_constraints')
            books.append(Book.parse(record,m,side))
        best = row['best']
        actual = quote(*markets,*books,best['quantity'],at,cfg)
        require(all(digest(actual[k])==digest(v) for k,v in cost_fields(best).items()),
                'wrong_tick_cost')
        if n==c.get('stream_tick'):
            require([b.snapshot_id for b in books]==c['book_ids'],'wrong_upgrade_books')
        if c['id'] not in comparisons:
            # Never pick a cheaper later point, or skip a first point that lacks evidence.
            require(row['constraints']==c['constraint_ids'], 'wrong_constraint_sources')
            if n==c.get('stream_tick'):
                old = [source['books'][key] for key in c['constraint_ids']]
                result = recovery_cost(old,markets,books,actual,at,cfg)
            else:
                result = dict(state='unknown',reason='different_published_tick')
            comparisons[c['id']] = dict(result,tick=n,quantity=actual['quantity'])
        if scenarios is not None:
            scenarios[c['id'],n] = list(_scenarios(markets,books,at,cfg))
        prices.append(dict(id=c['id'],tick=n,quantity=actual['quantity'],spend=actual['spend'],
                           capital=actual['capital'],fee_a=actual['a']['fees'],fee_b=actual['b']['fees']))
    return prices


def rest_evidence(source):
    """Relate failed requests to shared REST intervals without counting them as independent outages."""
    from .timing import gaps
    view = _Frozen(source)
    cfg = source['run']['config']
    rows = {}
    slow = set()
    counts = Counter()
    for c in source['run']['candidates']:
        info = gaps(view,c,source['markets'],cfg)
        rows[c['id']] = info
        if not info:
            counts['unknown'] += 1
            continue
        counts['linked'] += 1
        old = info['age_stage']=='before_request'
        counts['before_request'] += int(old)
        counts['exchange_only'] += int(info['skew_source']=='exchange_only')
        if info['slow_legs']:
            counts['over_latency'] += 1
            counts['slow_and_old'] += int(old)
            counts['slow_fresh_exchange_skew'] += int(
                info['age_stage']=='within_at_pair' and info['skew_source']=='exchange_only')
            if info['same_response']:
                rec = source['books'][c['constraint_ids'][0]]
                slow.add((rec['sent_at'],rec['received_at']))
                counts['slow_shared_pairs'] += 1
    return dict(counts,slow_shared_windows=len(slow)),rows


def reproduce(source, details=None):
    """No network or live-store access. Missing raw evidence is never a negative quote."""
    summary = source['summary']
    rid = summary['id']
    require(re.fullmatch(RUN,rid) and len(source['ticks'])==30, 'incomplete_round')
    _check_ticks(source['ticks'])
    require(all(type(summary[k]) is int and summary[k]>=0 for k in ('first','repeat'))
            and all(type(c.get('first_quote')) is bool for c in source['run']['candidates'])
            and all(type(row[3]) is bool for row in summary['checks']), 'unknown_visit_type')
    saved = {}
    report,cfg,ticks,pairs = inputs(_Frozen(source),rid,saved=saved)
    require(pairs and report['clock_pin']==source['clock_pin'], 'wrong_clock_pin')
    for c in source['run']['candidates']:
        for ref in c.get('constraint_ids',[]):
            if ref:
                require(digest(public_book(source['books'][ref]))==ref,'constraint_changed')
        for leg in 'ab':
            market = source['markets'][c[leg]]
            require(c['review'][leg]==market['id'] and
                    c['review']['rule_hash_'+leg]==rule_hash(market),'wrong_market_version')
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        _restore(directory,source['files'])
        measured = measure(directory,report,cfg,ticks,pairs,saved)
        require(digest(measured)==source['measurement'],'changed_measurement')
        require(measured['between']['state']=='matched','unverified_intervals')
        require(all(x['state']=='arithmetic_matched' for x in measured['barriers']),
                'unverified_barriers')
        scenarios = {} if details is not None else None
        activity = AskActivity(pairs) if details is not None else None
        comparisons = {}
        prices = _prices(source,directory,pairs,comparisons,scenarios,activity)
    rest, clocks = rest_evidence(source)
    if details is not None:
        moves = {row['id']:activity.summary(row['id'],ticks,row['checks'])
                 for row in measured['between']['rows']}
        details.append(dict(source=source,entries=report['entries'],clocks=clocks,scenarios=scenarios,moves=moves,
                            comparisons=comparisons,prices=prices,barriers=measured['barriers'],pairs=pairs))
    return dict(at=summary['at'],state='replayed',requests=report['requests'],
                rest=rest,initial=dict(Counter(e['initial'] for e in report['entries'])),
                first=summary['first'],repeat=summary['repeat'],recorded_valid=summary['valid'],
                timed=len(pairs),priced=len({x['id'] for x in prices}),price_points=len(prices),
                covered=report['covered'],clock=measured['counts'],without_clock=measured['without_clock'],
                barriers=dict(Counter(x['cause'] for x in measured['barriers'])),
                intervals=measured['between']['intervals'],excluded=measured['between']['excluded'],
                clock_pin=report['clock_pin'],measurement=source['measurement'],
                recovery_cost=dict(Counter(v['state'] for v in comparisons.values())),
                price_pin=digest(prices))
