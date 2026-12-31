"""Binance Spot 1m-high proof, contiguous coverage with local raw hash validation."""
from __future__ import annotations
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from .util import Blocked, atomic_json, digest, dec, epoch, utc
from .logic import parse_event

BASES = ('https://api.binance.com','https://data-api.binance.vision')

def verify(store, certificate):
    try:
        return _verify(store, certificate)
    except (OSError, ValueError, TypeError, IndexError, KeyError, OverflowError):
        return False


def _verify(store, certificate):
    if 'id' in certificate:
        original = dict(certificate, verified_local_raw=False)
        original_id = original.pop('id')
        if not original_id or digest(original) != original_id:
            return False
    if not certificate.get('complete'):
        return False
    expected=int(certificate['start']*1000)
    count=0
    maximum=dec(0)
    for part in sorted(certificate.get('parts',[]),key=lambda p:p['start']):
        p=store.directory/'history'/part['file']
        if p.resolve().parent != (store.directory/'history').resolve() or not p.is_file():
            return False
        rows=json.loads(p.read_text())
        if digest(rows)!=part['sha256']:
            return False
        for row in rows:
            if row[0]!=expected or row[6]!=expected+59999:
                return False
            maximum=max(maximum,dec(row[2]));count+=1;expected+=60000
    return (bool(certificate.get('parts')) and count==certificate['candle_count']
            and expected==int(certificate['end']*1000) and maximum==dec(certificate['max_high']))


def collect(http,store,a,b):
    sa,sb=parse_event(a),parse_event(b)
    if not sa or not sb:
        raise Blocked('unsupported_history_rules')
    # Cover all potentially intersecting candles, including a subminute
    # creation boundary. Overcoverage can refuse a proof; it cannot invent one.
    start=math.floor(sa.start/60)*60000
    end=math.ceil(sb.start/60)*60000
    if end <= start or end/1000 > time.time():
        raise Blocked('history_interval_not_in_past')
    folder=store.directory/'history'; folder.mkdir(exist_ok=True)
    parts=[]; highs=[]; total=0; daily={}
    chunks=list(range(start,end,1000*60000))
    def part(t):
        stop=min(t+1000*60000,end)
        name=f'BTCUSDT-1m-{t}-{stop}.json'
        p=folder/name
        if p.exists():
            rows=json.loads(p.read_text()); source='local cached original response'
        else:
            error=None
            for base in BASES:
                try:
                    rows=http.get(base+'/api/v3/klines',{'symbol':'BTCUSDT','interval':'1m','startTime':t,'endTime':stop-1,'limit':1000})
                    source=base+'/api/v3/klines'; break
                except Blocked as e:
                    error=e
            else:
                raise error
            atomic_json(p,rows)
        expected=list(range(t,stop,60000))
        if not isinstance(rows,list) or [r[0] for r in rows]!=expected or any(r[6]!=r[0]+59999 for r in rows):
            raise Blocked('historical_candle_gap_or_duplicate:'+name)
        return {'file':name,'sha256':digest(rows),'start':t/1000,'end':stop/1000,'count':len(rows),'source':source},rows
    with ThreadPoolExecutor(max_workers=http.cfg['workers']) as pool:
        fs=[pool.submit(part,t) for t in chunks]
        for f in as_completed(fs):
            meta,rows=f.result();parts.append(meta);total+=len(rows)
            for r in rows:
                price=dec(r[2]);highs.append((price,r[0]))
                day=utc(r[0]/1000)[:10]
                old=daily.get(day,{'count':0,'max_high':'0'})
                daily[day]={'count':old['count']+1,'max_high':str(max(dec(old['max_high']),price))}
            store.put('status','history',{'completed_chunks':len(parts),'total_chunks':len(chunks),'candles':total})
    if total!=(end-start)//60000:
        raise Blocked('incomplete_history')
    peak=max(highs)
    cert={'source':'Binance Spot','asset':'BTCUSDT','metric':'1m high','start':start/1000,'end':end/1000,
          'start_iso':utc(start/1000),'end_exclusive_iso':utc(end/1000),'known_at':time.time(),
          'retrieved_at':utc(),'candle_count':total,'max_high':str(peak[0]),'max_high_at':utc(peak[1]/1000),
          'complete':True,'parts':sorted(parts,key=lambda p:p['start']),'daily':dict(sorted(daily.items())),
          'rule_hash_a':sa.rule_version,'rule_hash_b':sb.rule_version,
          'boundary_policy':'floor A start; ceil B creation to cover every intersecting 1m candle',
          'verified_local_raw':False}
    cert['id']=digest(cert)
    cert['verified_local_raw']=verify(store,cert)
    store.put('history','btc-extra-window',cert)
    atomic_json(folder/'certificate.json',cert)
    return cert
