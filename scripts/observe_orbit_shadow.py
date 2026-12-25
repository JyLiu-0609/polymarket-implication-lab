"""Prospective paired public-book comparison using one warm, isolated stream.

Each pair/window gets one scheduled check and one check at the first observable
synchronized new receipt or the same scheduled endpoint. No orders or account writes.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.certificates import checked_market, check_binding, require_checked
from polyarb.continuous import Collector
from polyarb.follow import observe
from polyarb.http import Http
from polyarb.logic import deterministic_review
from polyarb.markets import MarketClient, token, tradable
from polyarb.pricing import Book
from polyarb.store import Store
from polyarb.stream import available
from polyarb.util import Blocked, atomic_json, digest, dumps, epoch, load_config, utc

POLL_SECONDS = .1
MAX_ENDPOINT_LAG = .5
PRICED = {'no_positive_size','positive_conditional_quote'}


def load_plan(path):
    plan=json.loads(path.read_text())
    n,interval=plan['seconds'],plan['interval']
    if (type(n) is not int or type(interval) is not int or not 60<=n<=240
            or not 10<=interval<=60 or n%interval):
        raise ValueError('invalid fixed comparison window')
    cases=plan['cases']
    if not 1<=len(cases)<=4:
        raise ValueError('expected one to four cases')
    anchors=set()
    markets=set()
    for c in cases:
        a,b=c['pair']
        if (a==b or any(not re.fullmatch(r'[1-9][0-9]{0,15}',i) or i in markets for i in (a,b))
                or not c['anchor'].strip() or c['anchor'] in anchors
                or not re.fullmatch(r'[1-9][0-9]{0,15}',c['event'])
                or len(c['rules'])!=2
                or any(not re.fullmatch(r'[a-f0-9]{64}',s) for s in c['rules'])):
            raise ValueError('each case needs a distinct economic anchor and frozen rule hashes')
        anchors.add(c['anchor'])
        markets.update((a,b))
    if len({c['event'] for c in cases})!=len(cases):
        raise ValueError('duplicate event')
    return plan


def eligible_signal(records, tokens, opened, now, cfg):
    """Cheap scheduling gate. A fired check still validates full source and economics."""
    try:
        a,b=(records[t] for t in tokens)
        if not a['connection_session'] or a['connection_session']!=b['connection_session']:
            return False
        exchanges=[epoch(r['raw']['timestamp']) for r in (a,b)]
        receipts=[r['received_at'] for r in (a,b)]
        return (opened<=max(receipts)<=now
                and all(math.isfinite(v) for v in receipts)
                and all(0<=now-r<=cfg['max_book_age_seconds'] for r in receipts)
                and all(now-x<=cfg['max_book_age_seconds'] and x-r<=2
                        for x,r in zip(exchanges,receipts))
                and max(exchanges)-min(exchanges)<=cfg['max_book_skew_seconds']
                and max(receipts)-min(receipts)<=cfg['max_book_skew_seconds'])
    except (KeyError, ValueError, TypeError):
        return False


def decisions(scheduled, fired):
    # A failed early check spent its slot. Fallback exists only if no check ran.
    return dict(scheduled=scheduled, policy=fired if fired is not None else scheduled)


def check(pair, runtime, frame, now, cfg, store, source):
    records=frame['records']
    a,b=runtime['markets']
    sources=runtime['constraints']
    result=dict(source=source,status='waiting_for_depth',checked_at=now,attempted=True)
    try:
        for market in (a,b):
            require_checked(market,now,cfg)
            tradable(market,now)
        check_binding(runtime['proof'],a,b)
        if not all(t in records for t in sources):
            return result
        ordered=[records[t] for t in sources]
        if any(r['origin']!='live' or not r.get('tape_ref') or r['received_at']>now
               for r in ordered):
            raise Blocked('shadow_book_not_causal')
        result['book_snapshots']=[store.evidence('book',r) for r in ordered]
        priced=observe((pair,a,b,runtime['oldest']),records,now,cfg,sources=sources)
        result.update(priced)
        best=result.pop('best',None)
        if best:
            result['economics']={k:best[k] for k in ('quantity','gross_floor','spend','buffer','net_floor')}
    except Blocked as error:
        result['status']=str(error)
    return result


def blocked(status, source='scheduled'):
    return dict(source=source,status=status,attempted=False)


def summarize(plan, rows):
    totals=Counter()
    markets={}
    for case in plan['cases']:
        key=':'.join(case['pair'])
        result=dict(periodic_priced=0,policy_priced=0,gained=0,lost=0,scheduled_fallbacks=0,
                    triggered=0,scheduled_attempts=0,policy_attempts=0,qualified=0,
                    intervals=0,both_arms={},distinct_triggered_economics=0)
        outcome={arm:Counter() for arm in ('scheduled','policy')}
        economics=set()
        for row in rows:
            if row['pair']!=case['pair']:
                continue
            result['intervals']+=1
            baseline,policy=(row['decisions'][arm] for arm in ('scheduled','policy'))
            p,q=(item['status'] in PRICED for item in (baseline,policy))
            result['periodic_priced']+=p
            result['policy_priced']+=q
            result['gained']+=q and not p
            result['lost']+=p and not q
            result['scheduled_attempts']+=baseline['attempted']
            result['policy_attempts']+=policy['attempted']
            result['qualified']+=policy['status']=='positive_conditional_quote'
            result['triggered']+=policy['source']=='trigger'
            result['scheduled_fallbacks']+=policy['source']=='scheduled'
            for arm,decision in zip(outcome,(baseline,policy)):
                outcome[arm][decision['status']]+=1
            if q and policy['source']=='trigger':
                value=policy['economics']
                economics.add(tuple(value[k] for k in ('quantity','gross_floor','net_floor')))
        result['distinct_triggered_economics']=len(economics)
        result['both_arms']=outcome
        markets[key]=result
        totals.update({k:v for k,v in result.items() if isinstance(v,int)})
    return {'planned_pair_intervals':len(markets)*plan['seconds']//plan['interval'],
            'totals':totals,'pairs':markets}


def setup(plan, cfg, client, store):
    admission={}
    def refresh(pair):
        try:
            return checked_market(client,pair[0],expected=pair[1])
        except Blocked as error:
            return str(error)
    keys={mid:pin for c in plan['cases'] for mid,pin in zip(c['pair'],c['rules'])}
    with ThreadPoolExecutor(max_workers=4) as pool:
        markets=dict(zip(keys,pool.map(refresh,keys.items())))
    candidates={}
    for case in plan['cases']:
        ids=case['pair']
        key=':'.join(ids)
        try:
            a,b=(markets[mid] for mid in ids)
            if not all(isinstance(x,dict) for x in (a,b)):
                raise Blocked('market_metadata_unavailable')
            now=time.time()
            for m in (a,b):
                require_checked(m,now,cfg)
                tradable(m,now)
                if {str(e['id']) for e in (m.get('events') or [])}!={case['event']}:
                    raise Blocked('frozen_event_mismatch')
            proof=deterministic_review(a,b,now)
            if proof['status']!='proven':
                raise Blocked('no_current_independent_proof')
            tids=(token(a,'no'),token(b,'yes'))
            if len(set(tids))!=2:
                raise Blocked('shadow_tokens_not_distinct')
            candidates[key]=dict(markets=(a,b),proof=proof,tokens=tids)
        except Blocked as error:
            admission[key]=str(error)
    tokens=list(dict.fromkeys(t for c in candidates.values() for t in c['tokens']))
    constraints,errors=client.books(tokens,fallback=False) if tokens else ({},{})
    live={}
    for key,c in candidates.items():
        now=time.time()
        try:
            bound={t:constraints[t] for t in c['tokens'] if t in constraints}
            if len(bound)!=2:
                raise Blocked('missing_rest_constraints')
            for t,market,side in zip(c['tokens'],c['markets'],('no','yes')):
                r=bound[t]
                if (r['origin']!='live' or r['raw'].get('market')!=market['conditionId']
                        or r['raw'].get('neg_risk') is not False):
                    raise Blocked('invalid_rest_constraints_identity')
                book=Book.parse(r,market,side)
                if not 0<=book.received-book.sent<=cfg['max_request_latency_seconds'] or book.received>now:
                    raise Blocked('constraint_request_latency_or_clock')
            c.update(constraints=bound,oldest=min(
                *(epoch(m['_fetched_at']) for m in c['markets']),
                *(r['received_at'] for r in bound.values())))
            admission[key]='admitted'
            live[key]=c
        except Blocked as error:
            admission[key]=str(error)
    store.put('shadow','setup',dict(markets=markets,admission=admission,http_errors=errors,
              cases={k:dict(proof=c['proof'],constraints=[r['snapshot_id'] for r in c['constraints'].values()])
                     for k,c in live.items()}))
    return live,admission


def run(plan, directory, stop, cfg):
    directory.mkdir(exist_ok=False)
    atomic_json(directory/'plan.json',plan)
    atomic_json(directory/'config.json',cfg)
    store=Store(directory)
    collector=None
    rows=[]
    outcome='interrupted'
    started=None
    warm_duration=None
    stream_before_stop={}
    capture_calls=0
    began=time.monotonic()
    try:
        if stop():
            outcome='emergency_stop'
            return
        live,admission=setup(plan,cfg,MarketClient(Http(cfg,store),store,cfg),store)
        if not live:
            outcome='no_admitted_pairs'
            return
        all_constraints={t:r for c in live.values() for t,r in c['constraints'].items()}
        collector=Collector(all_constraints,directory/'websocket',cfg,check_sequences=True).start()
        warming=time.monotonic()
        while time.monotonic()-warming<8:
            if stop():
                outcome='emergency_stop'
                return
            if collector.capture(all_constraints):
                break
            time.sleep(.2)
        warm_duration=time.monotonic()-warming
        started,wall=time.monotonic(),time.time()
        atomic_json(directory/'window.json',dict(started_at=utc(wall),planned_seconds=plan['seconds'],
                    interval_seconds=plan['interval'],poll_seconds=POLL_SECONDS))
        next_stop=0.
        with (directory/'decisions.ndjson').open('x') as log:
            for slot in range(plan['seconds']//plan['interval']):
                opening=slot*plan['interval']
                limit=opening+plan['interval']
                fired={}
                end=wall+limit
                latest=None
                while time.monotonic()-started<limit:
                    before=time.monotonic()
                    if before>=next_stop:
                        if stop():
                            outcome='emergency_stop'
                            return
                        next_stop=before+1
                        collector.recover_if_stale()
                    wall_now=time.time()
                    records=collector.capture(all_constraints,wall_now)
                    capture_calls+=1
                    elapsed=time.monotonic()-started
                    now=time.time()
                    if abs(now-wall-elapsed)>MAX_ENDPOINT_LAG:
                        outcome='clock_discontinuity'
                        return
                    if elapsed>=limit or now>=end:
                        break
                    latest=dict(records=records,at=now,elapsed=elapsed)
                    for key,c in live.items():
                        if key in fired or elapsed<opening:
                            continue
                        if eligible_signal(records,c['tokens'],wall+opening,now,cfg):
                            if stop():
                                outcome='emergency_stop'
                                return
                            actual=time.monotonic()-started
                            if actual>=limit or time.time()>=end:
                                break
                            fired[key]=check(key,c,latest,now,cfg,store,'trigger')
                    time.sleep(max(0,min(POLL_SECONDS-(time.monotonic()-before),limit+started-time.monotonic())))
                if stop():
                    outcome='emergency_stop'
                    return
                elapsed=time.monotonic()-started
                if abs(time.time()-end-(elapsed-limit))>MAX_ENDPOINT_LAG:
                    outcome='clock_discontinuity'
                    return
                for case in plan['cases']:
                    key=':'.join(case['pair'])
                    if key not in live:
                        scheduled=blocked(admission[key])
                    elif (latest is None or limit-latest['elapsed']>MAX_ENDPOINT_LAG
                          or elapsed-limit>MAX_ENDPOINT_LAG):
                        scheduled=blocked('scheduled_capture_gap')
                    else:
                        scheduled=check(key,live[key],latest,end,cfg,store,'scheduled')
                    row=dict(slot=slot,pair=case['pair'],close_at=utc(end),
                             decisions=decisions(scheduled,fired.get(key)))
                    log.write(dumps(row)+'\n')
                    rows.append(row)
                log.flush()
        outcome='closed'
    finally:
        if collector:
            stream_before_stop={k:collector.status.get(k) for k in ('state','frames','connections','reconnects','last_error')}
            collector.stop()
        with store.connect() as db:
            calls=db.execute("SELECT stage,body FROM events WHERE run='connection'").fetchall()
        http=Counter((stage,json.loads(body)['url'].split('?')[0]) for stage,body in calls)
        summary=summarize(plan,rows)
        summary.update(outcome=outcome,analysis='prospective_live_shadow_no_orders',
            elapsed_seconds=round(time.monotonic()-began,3),
            observation_elapsed_seconds=round(time.monotonic()-started,3) if started is not None else None,
            warm_seconds=round(warm_duration,3) if warm_duration is not None else None,
            ended_at=utc(),capture_calls=capture_calls,stream_status=stream_before_stop,
            http_attempts=[{'type':stage,'endpoint':url,'count':n} for (stage,url),n in sorted(http.items())])
        atomic_json(directory/'summary.json',summary)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--stop-source',type=Path,required=True)
    args=parser.parse_args()
    if not (args.stop_source/'lab.sqlite3').is_file() or not available():
        parser.error('requires an existing STOP store and optional stream dependency')
    source=args.stop_source.resolve()
    if args.directory.resolve().is_relative_to(source):
        parser.error('study output must be outside the original collector store')
    plan=load_plan(args.plan)
    control=Store.readonly(source)
    cfg={**load_config(),'book_transport':'rest','forward_tape_limit_bytes':32*1024*1024}
    run(plan,args.directory,lambda:control.get('control','emergency_stop',False),cfg)
    print((args.directory/'summary.json').read_text())


if __name__=='__main__':
    main()
