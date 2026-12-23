"""Historical event-time shadow evaluation. Never opens an HTTP or WebSocket client."""
import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.continuous import DepthState
from polyarb.follow import observe, admit
from polyarb.markets import token
from polyarb.pricing import Book, size_curve
from polyarb.util import Blocked, digest, epoch
from scripts.replay_diversity import read


def triggers(events, end):
    """Frame-only trigger, 100 ms coalescing. Yield the last visible prefix at each decision."""
    i, previous = 0, -math.inf
    while i < len(events):
        when = max(events[i][0]+.1, previous+2)
        if when >= end:
            break
        while i+1 < len(events) and events[i+1][0] <= when:
            i += 1
        yield when, i
        previous = when
        i += 1


def classify_pair(now, exchange, received, ttl, skew):
    if any(t is None or not math.isfinite(t) for t in [now,*exchange,*received]):
        return 'unknown'
    if max(*exchange,*received) > now+2:
        return 'future'
    old = now-min(exchange)>ttl
    delayed = now-min(received)>ttl
    if old and delayed:
        return 'old_receipt_and_exchange'
    if old:
        return 'old_exchange_recent_receipts'
    if delayed:
        return 'old_receipt_only'
    x, y = (max(stamps)-min(stamps)>skew for stamps in (exchange,received))
    return ('both_skew' if x and y else 'exchange_skew_only' if x
            else 'receipt_skew_only' if y else 'within_time_limits')


def verified_frames(tape):
    """Restrict this study to one uninterrupted, ordered recording per follow window."""
    if not tape or tape[0]['kind']!='subscription':
        raise Blocked('missing_subscription')
    session = tape[0]['connection_session']
    previous = epoch(tape[0]['at'])
    if not session:
        raise Blocked('missing_session')
    for i,r in enumerate(tape,1):
        if (r['seq']!=i or r['tape_session']!=tape[0]['tape_session']
                or r.get('connection_session')!=session):
            raise Blocked('tape_gap_or_mixed_session')
        if i > 1:
            if r['kind']!='events' or not previous <= r['received_at'] < math.inf:
                raise Blocked('invalid_event_order')
            previous = r['received_at']
    return tape[1:]


class Evidence:
    def __init__(self, block):
        self.block = block

    def get(self,kind,ref):
        if kind != 'book':
            raise Blocked('unavailable_offline_dependency')
        return self.block['books'].get(ref)


def classify_books(books, at, cfg):
    return classify_pair(at,[b.exchange for b in books],[b.received for b in books],
                         cfg['max_book_age_seconds'],cfg['max_book_skew_seconds'])


def rest(block, c):
    cfg, at = block['config'], c.get('decision_at')
    r = dict(status=c.get('quote_error',c['status']),priced=False,positive=False)
    if not c.get('decision_books'):
        if c.get('curve'):
            raise Blocked('missing_rest_inputs')
        return r, None
    source = [block['books'][ref] for ref in c['decision_books']]
    markets = [block['markets'][c[k]] for k in 'ab']
    if [digest(m) for m in markets] != c['decision_metadata']:
        raise Blocked('changed_decision_metadata')
    books = [Book.parse(x,m,k) for x,m,k in zip(source,markets,('no','yes'),strict=True)]
    try:
        curve = size_curve(*markets,*books,at,cfg)
    except Blocked as exc:
        if str(exc)!=r['status'] or c.get('curve'):
            raise Blocked('unreproduced_rest_block') from exc
    else:
        if digest(curve) != digest(c.get('curve')) or curve['decision']!=r['status']:
            raise Blocked('unreproduced_rest_curve')
        r.update(priced=True,positive=curve['decision']=='positive_conditional_quote')
    a,b = books
    r.update(clock=classify_books(books,at,cfg),
             age=round(at-min(a.exchange,b.exchange),3),
             exchange_skew=round(abs(a.exchange-b.exchange),3),
             arrival_skew=round(abs(a.received-b.received),3),
             latency=round(max(b.received-b.sent for b in books),3),
             same_batch=(source[0]['method']==source[1]['method']=='POST /books'
                         and (a.sent,a.received)==(b.sent,b.received)))
    return r, books


def at_capture(refs, relevant, limit, sources, session):
    """The capture precedes tick.at. A just-received frame may still be in the ingest queue."""
    stop = max(ref['seq'] for ref in refs)
    state = DepthState(list(sources),check_sequences=True)
    state.reset(session)
    for received, (events,ref) in relevant[:limit]:
        if ref['seq'] > stop:
            break
        state.ingest(events,received,ref)
    return state.capture(sources)


def monitor(block,c,frames,books,start,end):
    """Replay the original ticks and a parallel time schedule on identical input prefixes."""
    cfg = block['config']
    try:
        pair, sources = admit(c, block['markets'], Evidence(block), start, cfg)
    except Blocked as exc:
        return dict(excluded=str(exc))
    tokens = list(sources)
    state = DepthState(tokens,check_sequences=True)
    session = frames[0]['connection_session'] if frames else None
    state.reset(session)
    relevant = []
    for f in frames:
        events = []
        for e in f['events']:
            kind = e.get('event_type')
            if kind == 'book' and str(e['asset_id']) in sources:
                events.append(e)
            elif kind == 'price_change':
                changes = [v for v in e['price_changes'] if str(v['asset_id']) in sources]
                if changes:
                    events.append(dict(e,price_changes=changes))
            elif kind in ('tick_size_change','market_resolved'):
                raise Blocked('constraint_change_during_replay')
        if events:
            relevant.append((f['received_at'], (events, {k:f[k] for k in ('seq','file','tape_session')})))
    agenda = [(at,'trigger',None) for at,_ in triggers(relevant,end) if at>=start]
    for t in block['ticks']:
        row = next((x for x in t['rows'] if x['id']==c['id']), None)
        if row and start <= t['at'] < end:
            agenda.append((t['at'],'periodic',(row,t['stream'])))
    i = 0
    compared = None
    seen = dict(periodic=[],trigger=[])
    divergence = 0
    differences = Counter()
    for at,kind,expected in sorted(agenda,key=lambda e:e[0]):
        while i<len(relevant) and relevant[i][0]<=at:
            rx,(ev,ref) = relevant[i]
            state.ingest(ev,rx,ref)
            i+=1
        records = state.capture(sources)
        if expected:
            row, stream = expected
            if not stream.get('connection_healthy') or stream.get('connection_session')!=session:
                records = {}
        check = observe(pair,records,at,cfg,sources=sources)
        if (expected and records and row.get('refs') and check.get('refs') != row['refs']):
            trial = at_capture(row['refs'], relevant, i, sources, session)
            rebuilt = observe(pair,trial,at,cfg,sources=sources)
            if (rebuilt.get('refs') == row['refs'] and rebuilt['status']==row['status']
                    and digest(rebuilt.get('best'))==digest(row.get('best'))):
                check,records=rebuilt,trial
                differences['reproduced_at_saved_prefix']+=1
        result = dict(status=check['status'],at=round(at-start,4),curve_attempt=check['synchronized'],
                      priced='best' in check,positive=check['status']=='positive_conditional_quote')
        if expected and (check['status']!=row['status'] or check.get('refs')!=row.get('refs')
                         or digest(check.get('best'))!=digest(row.get('best'))):
            # Receipt can precede completed ingestion. No synthetic credit for a mismatch.
            divergence += 1
            differences['refs' if check.get('refs')!=row.get('refs') else
                        'status' if check['status']!=row['status'] else 'best'] += 1
            result.update(status='unverified_tick',priced=False,positive=False)
        if len(records)==2:
            ws = [Book.parse(records[token(m,side)],m,side)
                  for m,side in zip(pair[1:3],('no','yes'))]
            result['clock'] = classify_books(ws,at,cfg)
            if compared is None and books and result['status'] != 'unverified_tick':
                compared = dict(nonempty=all(bool(v.asks) for v in (*books,*ws)),
                                same_asks=all(a.asks==b.asks for a,b in zip(books,ws)),
                                same_top=all(a.asks[:1]==b.asks[:1] for a,b in zip(books,ws)),
                                same_prices=all(a.asks and b.asks and a.asks[0][0]==b.asks[0][0]
                                                for a,b in zip(books,ws)),
                                same_exchange=all(a.exchange==b.exchange for a,b in zip(books,ws)))
        seen[kind].append(result)
    if state.unnumbered:
        raise Blocked('sequence_continuity_unknown')
    return dict(**seen, compared=compared, divergence=divergence, differences=differences, unnumbered=state.unnumbered)


def extract(root):
    records = []
    idx = read(root,'index')
    for slot,_,sha in idx['slots']:
        block = read(root,slot)
        if digest(block)!=sha:
            raise Blocked('changed_input')
        s = block['stream']
        frames = verified_frames(read(root,str(slot)+'-tape')) if s['ticks'] else []
        start = epoch(s['started_at']) if s.get('started_at') else 0
        end = min(start+s['requested_seconds'],epoch(s['finished_at'])) if start else 0
        if frames and any(v['received_at'] < start for v in frames):
            raise Blocked('frame_before_admission')
        for c in block['candidates']:
            r,books = rest(block,c)
            sample = dict(slot=slot, rest=r)
            if not s['ticks']:
                sample['excluded'] = s['state']
            else:
                sample.update(monitor(block,c,frames,books,start,end))
            records.append(sample)
    return records


def summarize(records):
    out = dict(requests=len(records), rest_status=Counter(r['rest']['status'] for r in records),
               unavailable=Counter(r['excluded'] for r in records if 'excluded' in r),
               diverging_ticks=sum(r.get('divergence',0) for r in records),
               unnumbered_pair_events=sum(r.get('unnumbered',0) for r in records))
    diffs = Counter()
    for r in records:
        diffs.update(r.get('differences',{}))
    out['capture_diagnostics'] = diffs
    for cause in ('stale_book','asynchronous_books'):
        rs = [r['rest'] for r in records if r['rest']['status']==cause]
        clock = Counter(x['clock'] for x in rs)
        matches = [r['compared'] for r in records if r['rest']['status']==cause and r.get('compared')]
        empty = sum(not v['nonempty'] for v in matches)
        matches = [v for v in matches if v['nonempty']]
        out[cause] = dict(empty_at_first_comparison=empty,n=len(rs),clock=clock,same_batch=sum(x['same_batch'] for x in rs),
                          median={k:median(x[k] for x in rs) if rs else None
                                  for k in ('age','latency','arrival_skew','exchange_skew')},
                          comparable=len(matches),
                          first_push_matches={k:sum(bool(v[k]) for v in matches)
                                              for k in ('same_prices','same_top','same_asks','same_exchange')})
    for arm in ('rest','periodic','trigger'):
        tests = [r.get(arm,[]) for r in records] if arm!='rest' else [[] for _ in records]
        success = {i for i,(r,seq) in enumerate(zip(records,tests))
                   if r['rest']['priced'] or any(j['priced'] for j in seq)}
        checks = [j for seq in tests for j in seq]
        if arm=='rest':
            initial = success
        if arm=='periodic':
            regular = success
        delays = [next(x['at'] for x in tests[i] if x['priced']) for i in success-initial]
        out[arm] = dict(full_curve_attempts=sum(x['curve_attempt'] for x in checks),
                        median_first_recovery_seconds=median(delays) if delays else None,
                        covered_requests=len(success),coverage=len(success)/len(records),
                        extra_vs_rest=len(success-initial), push_checks=len(checks),
                        push_priced=sum(x['priced'] for x in checks),
                        priced_rate=sum(x['priced'] for x in checks)/len(checks) if checks else None,
                        push_clock=dict(Counter(x['clock'] for x in checks if 'clock' in x)),
                        positive_requests=sum(r['rest']['positive'] or any(j['positive'] for j in seq)
                                              for r,seq in zip(records,tests)))
        if arm=='trigger':
            out[arm].update(gained_vs_periodic=len(success-regular),lost_vs_periodic=len(regular-success))
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('private',type=Path)
    p.add_argument('--compact',type=Path)
    args = p.parse_args()
    rows = extract(args.private)
    if args.compact:
        with args.compact.open('x') as f:
            json.dump(rows,f,separators=(',',':'))
            f.write('\n')
    print(json.dumps(summarize(rows),indent=2,sort_keys=True))
