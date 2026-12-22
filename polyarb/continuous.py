"""Persistent public depth stream. Append raw evidence before exposing state."""
from __future__ import annotations
import copy
import gzip
import json
import os
import ssl
import threading
import time
import uuid
from pathlib import Path
from .stream import URL, apply_event
from .health import stream_live,stream_status
from .util import Blocked, atomic_json, dumps, epoch, utc


class Tape:
    """Hourly gzip JSONL, flushed to disk before an observation can refer to it."""
    def __init__(self, directory, limit_bytes=512*1024*1024):
        self.directory=Path(directory); self.directory.mkdir(parents=True,exist_ok=True)
        self.limit=limit_bytes; self.file=None; self.hour=None; self.seq=0
        self.session=uuid.uuid4().hex
        self.total=sum(p.stat().st_size for p in self.directory.glob('*.jsonl.gz'))

    def append(self, value):
        hour=time.strftime('%Y%m%dT%H',time.gmtime())
        if hour!=self.hour:
            self.close();self.hour=hour
            self.name=f'{hour}-{self.session}.jsonl.gz'
            self.file=gzip.open(self.directory/self.name,'ab')
        if self.total>=self.limit:
            raise Blocked('raw_tape_storage_limit')
        self.seq+=1
        value={**value,'tape_session':self.session,'seq':self.seq}
        before=(self.directory/self.name).stat().st_size
        self.file.write((dumps(value)+'\n').encode());self.file.flush()
        os.fsync(self.file.fileno())
        self.total+=(self.directory/self.name).stat().st_size-before
        return {'file':self.name,'seq':self.seq,'tape_session':self.session}

    def close(self):
        if self.file:
            self.file.close();self.file=None


class DepthState:
    """Single reader, locked publication; any sequence uncertainty resets all books."""
    def __init__(self, tokens, *, check_sequences=False):
        self.tokens=set(tokens);self.cache={};self.receipts={};self.refs={}
        self.unnumbered=0
        self.check_sequences=check_sequences
        self.sequences={}
        self.last_exchange={};self.lock=threading.RLock();self.connection=None;self.constraints_invalid=False

    def reset(self, connection=None):
        with self.lock:
            self.cache.clear();self.receipts.clear();self.refs.clear();self.last_exchange.clear()
            self.sequences.clear()
            self.connection=connection

    def _sequence(self,tid,entry,snapshot):
        # During rollout some feeds have no sequence fields. Never silently
        # drop back to timestamp-only checks after a numbered update.
        epoch_id,seq=entry.get('epoch'),entry.get('seq')
        prev=self.sequences.get(tid)
        if epoch_id is None and seq is None and (snapshot or prev is None):
            self.unnumbered+=1
            self.sequences.pop(tid,None)
            return True
        if not isinstance(epoch_id,str) or not epoch_id or type(seq) is not int or seq<0:
            raise Blocked('invalid_or_missing_depth_sequence')
        if prev and epoch_id==prev[0] and (seq<prev[1] or (not snapshot and seq==prev[1])):
            return False
        # An unnumbered initial book is valid. Its first numbered change
        # establishes the baseline. No earlier sequence gap is detectable.
        if not snapshot and prev and prev!=(epoch_id,seq-1):
            raise Blocked('depth_sequence_gap_or_restart')
        self.sequences[tid]=(epoch_id,seq)
        return True

    def ingest(self, events, received, ref):
        with self.lock:
            try:
                self._ingest(events,received,ref)
            except Exception:
                self.reset()
                raise

    def _ingest(self, events, received, ref):
        with self.lock:
            for event in events:
                kind=event.get('event_type')
                if kind in ('tick_size_change','market_resolved'):
                    raise Blocked('stream_constraint_or_resolution_change_resnapshot')
                if kind not in ('book','price_change'):
                    continue
                entries=[event] if kind=='book' else event.get('price_changes',[])
                stamp=epoch(event.get('timestamp'))
                accepted=[]
                for entry in entries:
                    tid=str(entry['asset_id'])
                    if tid not in self.tokens:
                        continue
                    if self.check_sequences and not self._sequence(tid,entry,kind=='book'):
                        continue
                    if stamp<self.last_exchange.get(tid,float('-inf')):
                        raise Blocked('out_of_order_depth_event')
                    if kind=='price_change' and tid not in self.cache:
                        raise Blocked('delta_before_full_snapshot')
                    accepted.append(entry)
                if self.check_sequences:
                    if not accepted:
                        continue
                    if kind=='price_change':
                        event={**event,'price_changes':accepted}
                for tid in apply_event(self.cache,event):
                    if tid in self.tokens:
                        self.receipts[tid]=received;self.refs[tid]=ref
                        self.last_exchange[tid]=stamp

    def capture(self, constraints):
        with self.lock:
            result={}
            if self.constraints_invalid:
                return result
            for tid in self.tokens:
                if tid not in self.cache or tid not in constraints:
                    continue
                rest=constraints[tid];raw=rest['raw']
                book={**{k:raw[k] for k in ('min_order_size','tick_size','neg_risk') if k in raw},**self.cache[tid]}
                received=self.receipts[tid]
                result[tid]={'raw':copy.deepcopy(book),'sent_at':received,'received_at':received,'origin':'live',
                    'request_latency_measured':False,'method':'persistent WebSocket depth push; RTT unknown',
                    'source':URL,'connection_session':self.connection,'tape_ref':copy.deepcopy(self.refs[tid]),
                    'constraints_source_snapshot':rest.get('snapshot_id')}
            return result


class Collector:
    def __init__(self,tokens,directory,cfg,*,check_sequences=False):
        self.state=DepthState(tokens,check_sequences=check_sequences);self.tokens=list(tokens);self.cfg=cfg
        self.directory=Path(directory);self.tape=Tape(self.directory/'tape',cfg.get('forward_tape_limit_bytes',512*1024*1024))
        self.halt=threading.Event();self.thread=None
        self.status={'state':'starting','connections':0,'reconnects':0,'frames':0,'last_depth_at':None}
        self.ws=None;self.fatal=None;self._watchdog_socket=None

    def start(self):
        self.thread=threading.Thread(target=self.run,name='public-depth-collector',daemon=True);self.thread.start()
        return self

    def snapshot_status(self,now=None):
        return stream_status(self.status,time.time() if now is None else now)

    def capture(self,constraints,now=None):
        if not stream_live(self.status,time.time() if now is None else now):
            return {}
        return self.state.capture(constraints)

    def recover_if_stale(self,now=None):
        # WebSocket.abort is a nonblocking shutdown that wakes recv in its reader.
        status=self.status;now=time.time() if now is None else now
        if status.get('state')!='connected' or stream_live(status,now):
            return False
        ws=self.ws
        if ws is None or ws is self._watchdog_socket or status is not self.status:
            return False
        self._watchdog_socket=ws
        ws.abort()
        return True

    def publish(self,**kw):
        if kw.get('state') in ('connecting','connected_waiting_full','connected'):
            kw.setdefault('error',None)
        if kw.get('error'):
            kw.update(last_error=kw['error'],last_error_at=utc())
        self.status={**self.status,**kw,'updated_at':utc()}
        atomic_json(self.directory/'stream_status.json',self.status)

    def run(self):
        import websocket
        context=ssl.create_default_context()
        try:
            import truststore
            context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except ImportError:
            pass
        attempt=0
        try:
            while not self.halt.is_set():
                conn=uuid.uuid4().hex;self.state.reset(conn)
                try:
                    self.publish(state='connecting',connection_session=conn)
                    self.ws=websocket.create_connection(URL,timeout=self.cfg['request_timeout_seconds'],sslopt={'context':context})
                    self.ws.settimeout(1)
                    self.ws.send(json.dumps({'assets_ids':self.tokens,'type':'market','initial_dump':True}))
                    self.tape.append({'kind':'subscription','at':utc(),'connection_session':conn,'tokens':self.tokens})
                    self.publish(state='connected_waiting_full',connections=self.status['connections']+1)
                    last_ping=time.monotonic();last_frame=last_ping;attempt=0
                    while not self.halt.is_set():
                        now=time.monotonic()
                        if now-last_ping>=10:
                            self.ws.send('PING');last_ping=now
                        if now-last_frame>35:
                            raise Blocked('stream_heartbeat_timeout')
                        try:
                            raw=self.ws.recv()
                        except websocket.WebSocketTimeoutException:
                            continue
                        received=time.time();last_frame=time.monotonic()
                        if not raw:
                            raise Blocked('stream_disconnected')
                        if raw=='PONG':
                            self.publish(last_pong_at=utc(received));continue
                        events=json.loads(raw);events=events if isinstance(events,list) else [events]
                        ref=self.tape.append({'kind':'events','received_at':received,'connection_session':conn,'events':events})
                        self.state.ingest(events,received,ref)
                        has_depth=any(e.get('event_type') in ('book','price_change') for e in events)
                        self.publish(state='connected',frames=self.status['frames']+1,
                                     last_depth_at=utc(received) if has_depth else self.status['last_depth_at'])
                except Exception as exc:
                    if isinstance(exc,Blocked) and 'constraint_or_resolution_change' in str(exc):
                        self.state.constraints_invalid=True
                    self.state.reset()
                    self.publish(state='disconnected',error=type(exc).__name__+':'+str(exc)[:180],
                                 reconnects=self.status['reconnects']+1)
                    if isinstance(exc,Blocked) and 'storage_limit' in str(exc):
                        self.fatal=str(exc);break
                    self.tape.append({'kind':'gap','at':utc(),'connection_session':conn,'error':str(exc)[:180]})
                    attempt+=1
                    self.halt.wait(min(30,2**min(attempt,5)))
                finally:
                    if self.ws:
                        self.ws.close();self.ws=None
        except Exception as exc:
            self.fatal=type(exc).__name__+':'+str(exc)[:180]
            self.publish(state='failed',error=self.fatal)
        finally:
            self.state.reset();self.tape.close()
            if not self.fatal:
                self.publish(state='stopped')

    def stop(self):
        self.halt.set()
        if self.thread:
            self.thread.join(timeout=4)
