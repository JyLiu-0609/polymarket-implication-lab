"""Bounded public synchronization signal for the manual Workbench.

The stream decides *when* to ask for another REST book, never what to price.
"""
import json
import ssl
import time

from .continuous import DepthState
from .follow import bind
from .markets import token
from .pricing import Book, fresh
from .stream import URL
from .util import Blocked, utc

WAIT_SECONDS = 8
MAX_FRAMES = 512


def watch_public_pair(sides, constraints, cfg, *, stopped):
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
                      stopped=stopped)


def watch_pair(sides, constraints, cfg, *, connect, timeout_error, stopped,
               wall=time.time, monotonic=time.monotonic):
    tokens = [token(m, side) for m, side in sides]
    depth=DepthState(tokens, check_sequences=True)
    deadline=monotonic()+WAIT_SECONDS
    ws=None
    status='waiting_for_synchronized_depth'
    frames=0
    try:
        if stopped():
            return {'status':'emergency_stop','frames':0}
        ws=connect(min(4,WAIT_SECONDS))
        remaining=deadline-monotonic()
        if remaining<=0:
            return {'status':'retake_watch_timeout','frames':0}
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
                return {'status':'retake_stream_disconnected','frames':frames}
            frames+=1
            if raw=='PONG':
                continue
            if len(raw)>512*1024:
                raise Blocked('retake_stream_frame_too_large')
            events=json.loads(raw)
            if isinstance(events,dict):
                events=[events]
            receive=wall()
            depth.ingest(events,receive,{'frame':frames})
            records=depth.capture(constraints)
            if not all(t in records for t in tokens):
                continue
            records=bind(records,constraints)
            if not any(records[t]['received_at']==receive for t in tokens):
                continue
            books=[Book.parse(records[t],m,side) for t,(m,side) in zip(tokens,sides)]
            try:
                fresh(books,receive,cfg)
            except Blocked as error:
                status=str(error)
                continue
            return {'status':'synchronized_signal','frames':frames,'observed_at':utc(receive),
                    'exchange_at':[utc(book.exchange) for book in books],
                    'received_at':[utc(book.received) for book in books]}
        return {'status':'retake_frame_limit' if frames>=MAX_FRAMES else 'retake_watch_timeout',
                'frames':frames,'last_gate':status}
    except Blocked as error:
        return {'status':str(error),'frames':frames}
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:
        return {'status':'retake_stream_unavailable','error_type':type(error).__name__,'frames':frames}
    except Exception as error:
        # Optional stream clients may raise their own transport exceptions.
        from websocket import WebSocketException
        if not isinstance(error,WebSocketException):
            raise
        return {'status':'retake_stream_unavailable','error_type':type(error).__name__,'frames':frames}
    finally:
        if ws is not None:
            ws.close(timeout=.2)
