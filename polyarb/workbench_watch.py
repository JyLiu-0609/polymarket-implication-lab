"""Bounded public synchronization signal for the manual Workbench.

The stream can also preserve evidence for an opt-in parallel quote study.
"""
import json
import math
import ssl
import time
import uuid

from .certificates import require_checked
from .continuous import DepthState
from .depth_observation import DepthObservation
from .follow import bind
from .markets import token
from .pricing import Book, fresh, quote, size_curve
from .stream import URL
from .util import Blocked, dec, digest, dumps, epoch, utc

WAIT_SECONDS = 8
MAX_FRAMES = 512
MAX_STUDY_BYTES = 48*1024


def watch_public_pair(sides, constraints, cfg, *, stopped, retain_trace=False):
    try:
        import websocket
    except ImportError:
        return {'status':'stream_dependency_unavailable'}
    context = ssl.create_default_context()
    try:
        import truststore
        context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        pass
    def connect(timeout):
        return websocket.create_connection(URL, timeout=timeout, sslopt={'context':context})
    return watch_pair(sides,constraints,cfg,connect=connect,timeout_error=websocket.WebSocketTimeoutException,
                      stopped=stopped,retain_trace=retain_trace)


def watch_pair(sides, constraints, cfg, *, connect, timeout_error, stopped,
               wall=time.time, monotonic=time.monotonic, retain_trace=False):
    tokens = [token(m, side) for m, side in sides]
    depth=DepthState(tokens, check_sequences=True)
    trace={'connection':uuid.uuid4().hex,'frames':[]} if retain_trace else None
    if trace is not None:
        depth.reset(trace['connection'])
    trace_bytes=2
    deadline=monotonic()+WAIT_SECONDS
    ws=None
    status='waiting_for_synchronized_depth'
    frames=0
    observation=DepthObservation(tokens,cfg['max_book_age_seconds'])

    def finish(status, **details):
        return dict(status=status,frames=frames,depth_observation=observation.report(),**details)

    try:
        if stopped():
            return finish('emergency_stop')
        ws=connect(min(4,WAIT_SECONDS))
        remaining=deadline-monotonic()
        if remaining<=0:
            return finish('retake_watch_timeout', subscription_sent=False)
        ws.settimeout(remaining)
        ws.send(json.dumps({'assets_ids':tokens,'type':'market','initial_dump':True}))
        if retain_trace:
            began, start = monotonic(), wall()
        while frames<MAX_FRAMES:
            remaining=deadline-monotonic()
            if remaining<=0:
                break
            ws.settimeout(remaining)
            try:
                raw=ws.recv()
            except timeout_error:
                break
            if monotonic()>deadline:
                break
            if not raw:
                return finish('retake_stream_disconnected')
            frames+=1
            if raw=='PONG' and trace is None:
                continue
            if len(raw)>512*1024:
                raise Blocked('retake_stream_frame_too_large')
            events=[] if raw=='PONG' else json.loads(raw)
            if isinstance(events,dict):
                events=[events]
            receive=wall()
            entry=dict(frame=frames,received_at=receive,events=events)
            if trace is not None:
                if raw=='PONG':
                    entry['heartbeat']=True
                trace_bytes+=len(dumps(entry).encode())+(2 if trace['frames'] else 0)
                if trace_bytes<=MAX_STUDY_BYTES:
                    trace['frames'].append(entry)
                else:
                    trace=None
            if raw=='PONG':
                continue
            error,books=_advance(depth,observation,tokens,sides,constraints,cfg,entry)
            if books is None:
                status=error or status
                continue
            result=finish('synchronized_signal',observed_at=utc(receive),
                          exchange_at=[utc(book.exchange) for book in books],
                          received_at=[utc(book.received) for book in books])
            if retain_trace:
                if trace is None:
                    result['push_study_gate']='push_study_trace_limit'
                else:
                    result['push_trace']=trace
            return result
        result=finish('retake_frame_limit' if frames>=MAX_FRAMES else 'retake_watch_timeout',
                      last_gate=status)
        if retain_trace:
            if trace is None:
                result['push_study_gate']='push_study_trace_limit'
            else:
                result['wait_trace']=dict(trace,start=start,end=wall(),elapsed=monotonic()-began,
                                          remaining=max(0,deadline-began))
        return result
    except Blocked as error:
        return finish(str(error))
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:
        return finish('retake_stream_unavailable',error_type=type(error).__name__)
    except Exception as error:
        # Optional stream clients may raise their own transport exceptions.
        from websocket import WebSocketException
        if not isinstance(error,WebSocketException):
            raise
        return finish('retake_stream_unavailable',error_type=type(error).__name__)
    finally:
        if ws is not None:
            ws.close(timeout=.2)


WAIT_ENDS = ('retake_watch_timeout', 'retake_frame_limit')


def _advance(depth, observation, tokens, sides, constraints, cfg, frame):
    """Process a complete message, as the watcher does. No price on a single leg."""
    ref = {'frame': frame['frame']}
    receive = frame['received_at']
    depth.ingest(frame['events'], receive, ref)
    if not observation.observe(depth, ref):
        return None, None
    records = depth.capture(constraints)
    if not all(t in records for t in tokens):
        observation.states['waiting_for_depth'] += 1
        return None, None
    records = bind(records, constraints)
    books = [Book.parse(records[t], m, side) for t, (m, side) in zip(tokens, sides)]
    try:
        fresh(books, receive, cfg)
    except Blocked as error:
        observation.states[str(error)] += 1
        return str(error), None
    observation.states['synchronized_signal'] += 1
    return None, books


def _context(row):
    return digest([row['id'], row['a'], row['b'], row['quantity'], row['config'],
                   row['initial_quote'], row['code_id']])


def _valid_clock(x):
    return type(x) in (int, float) and math.isfinite(x)


def _replay_wait(row):
    """Reproduce received depth, not transport completeness or venue inactivity."""
    data = row['wait_evidence']
    retake = row['retake']
    frames = data['frames']
    start, end, elapsed = data['start'], data['end'], data['elapsed']
    connection = data['connection']
    if (data['version'] != 'wait-v1' or data['context'] != _context(row)
            or row.get('push_comparison_requested') is not True
            or row['status'] != 'blocked' or row.get('reason') not in ('stale_book','asynchronous_books')
            or 'push_study' in row or 'push_study_gate' in retake
            or not isinstance(connection, str) or uuid.UUID(hex=connection).hex != connection
            or not isinstance(frames, list) or len(frames) > MAX_FRAMES
            or type(retake['frames']) is not int or retake['frames'] != len(frames)
            or retake['status'] != ('retake_frame_limit' if len(frames) == MAX_FRAMES else 'retake_watch_timeout')
            or retake.get('subscription_sent', True) is not True
            or len(dumps(data).encode()) > MAX_STUDY_BYTES
            or not all(_valid_clock(t) for t in (start, end, elapsed, data['remaining']))
            or not 0 <= data['remaining'] <= WAIT_SECONDS
            or not row['initial_quote']['decision_epoch'] <= start <= end
            or epoch(utc(end)) > epoch(row['finished_at']) or not 0 <= elapsed <= WAIT_SECONDS + 1
            or abs(end - start - elapsed) > 0.05):
        raise ValueError('invalid wait interval or origin')
    sides = ((row['markets'][row['a']], 'no'), (row['markets'][row['b']], 'yes'))
    tokens = [token(m, side) for m, side in sides]
    constraints = dict(zip(tokens, row['initial_quote']['records'], strict=True))
    cfg = row['config']
    depth = DepthState(tokens, check_sequences=True)
    depth.reset(connection)
    observation = DepthObservation(tokens, cfg['max_book_age_seconds'])
    previous, heartbeats = start, 0
    gate = 'waiting_for_synchronized_depth'
    for i, frame in enumerate(frames, 1):
        when = frame['received_at']
        if (type(frame['frame']) is not int or frame['frame'] != i or not _valid_clock(when)
                or not previous <= when <= end or when - start > data['remaining']
                or not isinstance(frame['events'], list)):
            raise ValueError('missing or reordered frame')
        previous = when
        if 'heartbeat' in frame:
            if frame['heartbeat'] is not True or frame['events']:
                raise ValueError('invalid heartbeat')
            heartbeats += 1
            continue
        for event in frame['events']:
            kind = event.get('event_type')
            if kind not in ('book', 'price_change'):
                continue
            for entry in ([event] if kind == 'book' else event['price_changes']):
                raw = constraints[str(entry['asset_id'])]['raw']
                if (event.get('market', raw['market']) != raw['market']
                        or (kind == 'book' and 'market' not in event)):
                    raise ValueError('wrong instrument')
        error, books = _advance(depth, observation, tokens, sides, constraints, cfg, frame)
        if books is not None:
            raise ValueError('wait already saw a synchronized pair')
        gate = error or gate
    report = observation.report()
    if digest(report) != digest(retake['depth_observation']) or retake['last_gate'] != gate:
        raise ValueError('observation does not reproduce')
    return dict(state='replayed', frames=len(frames), heartbeats=heartbeats, elapsed=elapsed,
                depth_frames=sum(report['states'].values()), **report)


def verify_wait(row):
    try:
        return _replay_wait(row)
    except (KeyError, ValueError, TypeError, ArithmeticError, IndexError, AttributeError, OSError) as exc:
        raise Blocked('workbench_wait_history_mismatch') from exc


def retain_wait(row, trace):
    # A failed diagnostic must never erase the original REST rejection.
    data = dict(trace, version='wait-v1', context=_context(row))
    if len(dumps(data).encode()) > MAX_STUDY_BYTES:
        row['retake']['push_study_gate'] = 'push_study_trace_limit'
        return
    try:
        verify_wait(dict(row, wait_evidence=data))
    except Blocked:
        row['retake']['push_study_gate'] = 'push_study_evidence_invalid'
    else:
        row['wait_evidence'] = data


def _plausible_summary(legs, states, frames):
    if (not isinstance(legs, list) or len(legs) != 2 or not isinstance(states, dict)
            or frames is None or not all(type(n) is int and 0 <= n <= frames for n in states.values())):
        return False
    count = sum(states.values())
    if count > frames or states.get('synchronized_signal'):
        return False
    for leg in legs:
        if not isinstance(leg, dict):
            return False
        updates, old, advances = (leg.get(k) for k in ('updates','stale_on_receipt','exchange_advances'))
        if not all(type(n) is int and 0 <= n <= count for n in (updates, old, advances)):
            return False
        if old > updates or advances > max(0, updates - 1):
            return False
    return sum(leg['updates'] for leg in legs) >= count


def _last_clocks(row, leg, index):
    """Signed differences at stored UTC precision. An equal stamp does not prove equal depth."""
    if not leg['updates']:
        return None
    try:
        from datetime import datetime
        def instant(t):
            parsed = datetime.fromisoformat(t)
            if parsed.tzinfo is None:
                raise ValueError('missing timezone')
            return parsed
        initial = row['initial_quote']
        received = instant(leg['last_received_at'])
        exchange = instant(leg['last_exchange_at'])
        first = instant(initial['timing'][index]['exchange'])
        if not instant(initial['decided_at']) <= received <= instant(row['finished_at']):
            return None
        return dict(received_age=(received-exchange).total_seconds(), from_first=(exchange-first).total_seconds())
    except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
        return None


def wait_detail(row):
    view = _wait_summary(row)
    view['last_clocks'] = [_last_clocks(row, leg, i) for i, leg in enumerate(view['legs'] or [])]
    return view


def _wait_summary(row):
    if 'wait_evidence' in row:
        return verify_wait(row)
    retake = row['retake']
    report = retake.get('depth_observation')
    legs = report.get('legs') if isinstance(report, dict) else None
    states = report.get('states') if isinstance(report, dict) else None
    frames = retake.get('frames')
    if type(frames) is not int or not 0 <= frames <= MAX_FRAMES:
        frames = None
    if retake.get('subscription_sent') is False or not _plausible_summary(legs, states, frames):
        legs = None
    return dict(state='summary_only' if legs else 'unknown', frames=frames,
                heartbeats=None, elapsed=None, depth_frames=None, legs=legs,
                states=report.get('states', {}) if legs else {})


def replay_push(sides, constraints, signal, trace, cfg, quantity):
    """Price as of a captured receipt. Require numbered lineage for relevant deltas."""
    study={'trace':trace,'execution_ready':False,'decision':'push_study_evidence_invalid'}
    try:
        tokens=[token(m,side) for m,side in sides]
        depth=DepthState(tokens,check_sequences=True)
        if (not trace['connection'] or not 1<=len(trace['frames'])<=MAX_FRAMES
                or len(dumps(trace['frames']).encode())>MAX_STUDY_BYTES):
            raise Blocked('push_study_evidence_invalid')
        depth.reset(trace['connection'])
        numbered=set()
        unverified=set()
        previous=(0,float('-inf'))
        for frame in trace['frames']:
            n,when=frame['frame'],frame['received_at']
            if (type(n) is not int or not previous[0]<n<=MAX_FRAMES
                    or not math.isfinite(when) or when<previous[1]):
                raise Blocked('push_study_evidence_invalid')
            previous=(n,when)
            for pos,event in enumerate(frame['events']):
                ref={'frame':n,'position':pos}
                depth.ingest([event],when,ref)
                if event.get('event_type')=='book':
                    tid=str(event['asset_id'])
                    if tid in tokens and depth.refs.get(tid)==ref:
                        numbered.discard(tid)
                        unverified.discard(tid)
                        if tid in depth.sequences:
                            numbered.add(tid)
                elif event.get('event_type')=='price_change':
                    for change in event['price_changes']:
                        tid=str(change['asset_id'])
                        if tid in tokens and (tid not in numbered or tid not in depth.sequences):
                            unverified.add(tid)
        if unverified:
            raise Blocked('push_study_sequence_unknown')
        records=bind(depth.capture(constraints),constraints)
        when=previous[1]
        if signal['frames']!=previous[0] or signal['observed_at']!=utc(when):
            raise Blocked('push_study_evidence_invalid')
        for t,(market,_) in zip(tokens,sides):
            raw=records[t]['raw']
            if raw.get('market')!=market['conditionId'] or raw.get('neg_risk') is not False:
                raise Blocked('push_study_evidence_invalid')
        books=[Book.parse(records[t],m,side) for t,(m,side) in zip(tokens,sides)]
        if (signal['exchange_at']!=[utc(book.exchange) for book in books]
                or signal['received_at']!=[utc(book.received) for book in books]):
            raise Blocked('push_study_evidence_invalid')
        a,b=(market for market,_ in sides)
        for market in (a,b):
            require_checked(market,when,cfg)
        curve=size_curve(a,b,*books,when,cfg)
        study['decision']=curve['decision']
        study['snapshots']=[digest(records[t]) for t in tokens]
        study['best']=summary(curve.get('best'))
        try:
            study['requested']=summary(quote(a,b,*books,dec(quantity),when,cfg))
        except Blocked as error:
            study['quantity_error']=str(error)
    except Blocked as error:
        study['decision']=str(error)
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        study['decision']='push_study_evidence_invalid'
    return study


def summary(point):
    if point is None:
        return None
    return {k:point[k] for k in ('quantity','spend','conditional_payout_floor','net_floor')}


def verify_saved_push(row):
    try:
        study=row['push_study']
        a,b=(row['markets'][row[key]] for key in ('a','b'))
        sources={record['raw']['asset_id']:record for record in row['initial_quote']['records']}
        replay=replay_push(((a,'no'),(b,'yes')),sources,row['retake'],study['trace'],row['config'],row['quantity'])
        if digest(study)!=digest(replay):
            raise ValueError('recorded comparison differs from replay')
    except (KeyError,TypeError,ValueError,AttributeError) as exc:
        raise Blocked('push_study_history_mismatch') from exc
