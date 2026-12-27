"""Attribute retained WebSocket clock failures. No quote generation or live access."""
from collections import Counter
import gzip
import json
import math
from pathlib import Path
import re
import zlib

from .continuous import DepthState
from .markets import token
from .observation_window import audit, require, TIMING
from .store import Store
from .util import Blocked, digest

AGE=('old_on_receipt','aged_after_receipt')
SKEW=('arrival_only','exchange_only','both')


def classify(times,now,age,skew):
    require(len(times)==2 and all(type(t) in (float,int) and math.isfinite(t)
            for t in (now,age,skew,*times[0],*times[1])) and age>0 and skew>=0,'invalid_clock')
    require(all(rx<=now and ex-rx<=2 for ex,rx in times),'invalid_arrival')
    if any(rx-ex>age for ex,rx in times):
        return AGE[0]
    if any(now-min(ex,rx)>age for ex,rx in times):
        return AGE[1]
    exchange,arrival=[abs(a-b)>skew for a,b in zip(*times)]
    return ('within_limits',*SKEW)[2*exchange+arrival]


def receipts(directory, depth=None, *, on_depth=None):
    """Replay only local, completed tapes. No paths are taken from the row references."""
    require(directory.is_dir() and not directory.is_symlink(),'no_saved_tape')
    files=sorted(directory.glob('*.jsonl.gz'))
    require(1<=len(files)<=2,'incomplete_tape')
    trace={}
    used=seq=0
    state=session=None
    subscriptions=set()
    for path in files:
        match=re.fullmatch(r'[0-9]{8}T[0-9]{2}-([0-9a-f]{32})\.jsonl\.gz',path.name)
        require(match and not path.is_symlink() and path.is_file(),'invalid_tape')
        with gzip.open(path,'rb') as f:
            while line:=f.readline(2**20+1):
                used+=len(line)
                require(len(line)<=2**20 and used<=32*2**20,'tape_read_limit')
                entry=json.loads(line)
                seq+=1
                conn=entry['connection_session']
                if session is None:
                    session=match[1]
                require(conn and type(entry['seq']) is int and entry['seq']==seq and
                        entry['tape_session']==match[1]==session,'tape_discontinuity')
                if entry['kind']=='subscription':
                    require(conn not in subscriptions,'reused_connection_identity')
                    subscriptions.add(conn)
                    state=DepthState(entry['tokens'],check_sequences=True)
                    state.reset(conn)
                elif entry['kind']=='gap':
                    state=None
                else:
                    require(entry['kind']=='events' and state and state.connection==conn,'wrong_session')
                    state.ingest(entry['events'],entry['received_at'],seq)
                    for tid,ref in state.refs.items():
                        if ref==seq:
                            key=(conn,path.name,session,seq,tid)
                            trace[key]=(state.last_exchange[tid],state.receipts[tid])
                            if on_depth is not None:
                                on_depth(key,state.receipts[tid],state.cache[tid])
                            if depth is not None and key in depth:
                                from copy import deepcopy
                                depth[key]=deepcopy(state.cache[tid])
    return trace


def inputs(view,rid,*, saved=None):
    summary=view.get('scout_round',rid)
    require(summary,'round_not_retained')
    run=view.get('run',rid)
    ticks=[view.get('discovery_tick',f'{rid}/{k}') for k in range(1,31)]
    report=audit(summary,run,ticks)
    require(report['state']=='recorded' and report['id']==rid,'missing_verified_round')
    markets=view.get('run_markets',rid)
    selected={x['id'] for x in report['entries'] if x['initial'] in TIMING and x['observations']}
    pairs={}
    blocked={e['id'] for e in report['entries']
             if (e.get('diagnosis') or {}).get('stage')=='synchronized_unpriced'}
    for c in run['candidates']:
        if c['id'] not in selected:
            continue
        legs=[]
        sources=[]
        for key,side,ref in zip('ab',('no','yes'),c['constraint_ids'],strict=True):
            m=markets[c[key]]
            tid=token(m,side)
            rec=view.get('book',ref)
            require(m['id']==c[key] and rec and rec['origin']=='live' and digest(rec)==ref and
                    str(rec['raw']['asset_id'])==tid and rec['raw']['market']==m['conditionId'],'bad_leg')
            legs.append(tid)
            sources.append(rec)
        if saved is not None and c['id'] in blocked:
            saved[c['id']]=([markets[c[x]] for x in 'ab'],c['review'],sources)
        require(len(set(legs))==2,'duplicate_token')
        pairs[c['id']]=legs
    require(set(pairs)==selected,'missing_pair')
    return report,run['config'],ticks,pairs


def measure(directory,report,cfg,ticks,pairs,saved=None):
    from .size_barriers import breakdown
    depth={}
    for e in report.get('entries',[]):
        if e['id'] not in (saved or {}):
            continue
        tick=ticks[e['diagnosis']['synchronized_ticks'][0]-1]
        row=next(r for r in tick['rows'] if r['id']==e['id'])
        for ref,tid in zip(row['refs'],pairs[e['id']],strict=True):
            depth[tick['stream']['connection_session'],ref['file'],ref['tape_session'],ref['seq'],tid]=None
    trace=receipts(directory,depth) if depth else receipts(directory)
    totals=Counter()
    first=Counter()
    seen=set()
    legs={}
    skipped=0
    for tick in ticks:
        for row in tick['rows']:
            if row['id'] not in pairs:
                continue
            if not row['synchronized'] and row['status'] not in TIMING:
                skipped+=1
                continue
            refs=row['refs']
            conn=tick['stream']['connection_session']
            keys=tuple((conn,ref['file'],ref['tape_session'],ref['seq'],tid)
                       for tid,ref in zip(pairs[row['id']],refs,strict=True))
            times=[trace[item] for item in keys]
            key=classify(times,tick['at'],cfg['max_book_age_seconds'],cfg['max_book_skew_seconds'])
            require((key in AGE)==(row['status']==TIMING[0]) and (key in SKEW)==(row['status']==TIMING[1])
                    and (key=='within_limits')==row['synchronized'],'clock_disagreement')
            totals[key]+=1
            # Repeated polling of one immutable depth state must not give it
            # multiple votes in the first-observation or single-leg counts.
            if keys not in seen:
                first[key]+=1
                seen.add(keys)
                for leg,(ex,rx) in zip(keys,times):
                    legs[leg]=rx-ex>cfg['max_book_age_seconds']
    require(sum(totals.values())+skipped==30*len(pairs),'missing_observations')
    from .between_ticks import compare
    try:
        timing = compare(trace,ticks,pairs,cfg['max_book_age_seconds'],cfg['max_book_skew_seconds'])
    except (Blocked,KeyError,TypeError,ValueError,ArithmeticError,IndexError):
        timing = dict(state='unknown',reason='unverified_interval')
    return dict(barriers=breakdown(report,ticks,pairs,saved or {},trace,depth,cfg),between=timing,state='matched',at=report['at'],requests=len(pairs),without_clock=skipped,counts=dict(totals),
                first_pair_reference=dict(first),distinct_leg_refs=len(legs),leg_old=sum(legs.values()),
                max_age=cfg['max_book_age_seconds'],max_skew=cfg['max_book_skew_seconds'])


def replay(store,rid,pin=None):
    try:
        require(re.fullmatch(r'live-[a-f0-9]{12}',rid),'invalid_round')
        directory=store.directory/'discovery_stream'/'rolling'/rid/'tape'
        require(directory.resolve().is_relative_to(store.directory.resolve()) and
                not any(p.is_symlink() for p in directory.parents[:3]),'invalid_tape_directory')
        with store.snapshot() as view:
            saved={}
            data=inputs(view,rid,saved=saved)
            require(pin is None or pin==data[0]['clock_pin'],'round_changed')
        return measure(directory,*data,saved=saved)
    except Blocked as exc:
        return dict(state='unknown',reason=str(exc))
    except (KeyError,IndexError,TypeError,AttributeError,ValueError,ArithmeticError,EOFError,OSError,zlib.error,RecursionError):
        return dict(state='unknown',reason='missing_or_invalid_source')
