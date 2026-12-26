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
from .util import Blocked, dec, digest, dumps, utc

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
            return finish('retake_watch_timeout')
        ws.settimeout(remaining)
        ws.send(json.dumps({'assets_ids':tokens,'type':'market','initial_dump':True}))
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
            if raw=='PONG':
                continue
            if len(raw)>512*1024:
                raise Blocked('retake_stream_frame_too_large')
            events=json.loads(raw)
            if isinstance(events,dict):
                events=[events]
            receive=wall()
            if trace is not None:
                entry=dict(frame=frames,received_at=receive,events=events)
                trace_bytes+=len(dumps(entry).encode())+(2 if trace['frames'] else 0)
                if trace_bytes<=MAX_STUDY_BYTES:
                    trace['frames'].append(entry)
                else:
                    trace=None
            ref={'frame':frames}
            depth.ingest(events,receive,ref)
            if not observation.observe(depth,ref):
                continue
            records=depth.capture(constraints)
            if not all(t in records for t in tokens):
                observation.states['waiting_for_depth']+=1
                continue
            records=bind(records,constraints)
            books=[Book.parse(records[t],m,side) for t,(m,side) in zip(tokens,sides)]
            try:
                fresh(books,receive,cfg)
            except Blocked as error:
                status=str(error)
                observation.states[status]+=1
                continue
            observation.states['synchronized_signal']+=1
            result=finish('synchronized_signal',observed_at=utc(receive),
                          exchange_at=[utc(book.exchange) for book in books],
                          received_at=[utc(book.received) for book in books])
            if retain_trace:
                if trace is None:
                    result['push_study_gate']='push_study_trace_limit'
                else:
                    result['push_trace']=trace
            return result
        return finish('retake_frame_limit' if frames>=MAX_FRAMES else 'retake_watch_timeout',
                      last_gate=status)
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
