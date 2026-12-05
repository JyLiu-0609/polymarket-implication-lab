"""Optional official CLOB market stream. Full resnapshot after every reconnect.
Never refresh an exchange timestamp merely because a local heartbeat arrives.
"""
from __future__ import annotations
import json
import ssl
import time
from .util import Blocked,dec,utc

URL='wss://ws-subscriptions-clob.polymarket.com/ws/market'

def available():
    try:
        import websocket
        return True
    except ImportError:
        return False


def apply_event(cache,event):
    kind=event.get('event_type')
    if kind=='book':
        tid=str(event['asset_id'])
        cache[tid]={**event,'asks':list(event.get('asks',[])),'bids':list(event.get('bids',[]))}
        return [tid]
    if kind=='price_change':
        changed=[]
        for c in event.get('price_changes',[]):
            tid=str(c['asset_id'])
            if tid not in cache:
                continue  # A delta is not a full order book.
            key='asks' if c['side']=='SELL' else 'bids' if c['side']=='BUY' else None
            if key is None:
                raise Blocked('unknown_stream_side')
            levels={dec(r['price']):r for r in cache[tid][key]}
            p=dec(c['price'])
            if dec(c['size'])==0:
                levels.pop(p,None)
            else:
                levels[p]={'price':c['price'],'size':c['size']}
            cache[tid][key]=list(levels.values())
            cache[tid]['timestamp']=event['timestamp'];cache[tid]['hash']=c.get('hash')
            changed.append(tid)
        return changed
    if kind=='tick_size_change':
        tid=str(event['asset_id'])
        if tid in cache:
            cache[tid]['tick_size']=event['new_tick_size']
        return []
    return []  # trades, heartbeat, best bid/ask are not depth evidence


def snapshots(tokens,rest_records,cfg,store):
    import websocket
    context=ssl.create_default_context()
    try:
        import truststore
        context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        pass
    errors=[]
    for attempt in range(cfg['retries']+1):
        ws=None;cache={};received={}
        try:
            ws=websocket.create_connection(URL,timeout=cfg['request_timeout_seconds'],sslopt={'context':context})
            sent=time.time();ws.send(json.dumps({'assets_ids':tokens,'type':'market','initial_dump':True}))
            last_ping=sent
            while time.time()-sent<cfg['request_timeout_seconds']:
                if time.time()-last_ping>=10:
                    ws.send('PING');last_ping=time.time()
                raw=ws.recv()
                if not raw:
                    raise Blocked('stream_disconnected_before_full_snapshot')
                if raw=='PONG':
                    continue
                events=json.loads(raw);events=events if isinstance(events,list) else [events]
                for event in events:
                    for tid in apply_event(cache,event):
                        received[tid]=time.time()
                if all(t in cache for t in tokens):
                    break
            if not all(t in cache for t in tokens):
                raise Blocked('stream_snapshot_incomplete')
            result={}
            for t in tokens:
                constraints=rest_records.get(t,{}).get('raw',{})
                book={**{k:constraints[k] for k in ('min_order_size','tick_size','neg_risk') if k in constraints},**cache[t]}
                record={'raw':book,'sent_at':sent,'received_at':received[t],'origin':'live','method':'WebSocket initial full snapshot',
                        'source':URL,'constraints_source_snapshot':rest_records.get(t,{}).get('snapshot_id')}
                record['snapshot_id']=store.evidence('book',record);result[t]=record
            store.put('connection','stream',{'status':'connected_full_snapshot','at':utc(),'tokens':len(result),'reconnect_attempt':attempt})
            return result
        except Exception as e:
            errors.append(type(e).__name__+':'+str(e)[:160])
            store.put('connection','stream',{'status':'blocked','at':utc(),'attempt':attempt,'errors':errors})
            if attempt<cfg['retries']:
                time.sleep(min(3,.5*2**attempt))
        finally:
            if ws:
                ws.close()
    raise Blocked('stream_unavailable:'+str(errors))
