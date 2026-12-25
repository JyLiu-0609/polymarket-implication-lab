"""Fixed public REST / market-channel comparison, isolated from the collector DB."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from polyarb.certificates import checked_market, require_checked
from polyarb.continuous import Collector
from polyarb.http import Http
from polyarb.ledger import code_version
from polyarb.logic import deterministic_review
from polyarb.markets import MarketClient, rule_hash, token, tradable
from polyarb.pricing import Book, size_curve
from polyarb.store import Store
from polyarb.stream import available
from polyarb.util import Blocked, atomic_json, dumps, epoch, load_config, utc



def load_control_plan(path):
    plan = json.loads(path.read_text())
    seconds, interval = plan['seconds'], plan['interval']
    if (type(seconds) is not int or type(interval) is not int
            or not 60 <= seconds <= 3600 or not 20 <= interval <= 60 or seconds % interval
            or not 1 <= len(plan['cases']) <= 2 or epoch(plan['registered_at']) > time.time()):
        raise ValueError('invalid fixed control plan')
    warmup = plan.get('warmup_seconds',0)
    if type(warmup) is not int or not 0 <= warmup <= 15:
        raise ValueError('invalid fixed warmup')
    unique = set()
    for case in plan['cases']:
        mid, event, rule = case['market'], case['event'], case['rule']
        if (not re.fullmatch(r'[1-9][0-9]{0,15}',mid) or not re.fullmatch(r'[1-9][0-9]{0,15}',event)
                or not re.fullmatch(r'[a-f0-9]{64}',rule) or not case['anchor'].strip()
                or mid in unique):
            raise ValueError('control plan needs distinct markets with exact current rule and event pins')
        unique.add(mid)
    if len({case['event'] for case in plan['cases']})!=len(unique):
        raise ValueError('control plan repeats one event')
    return plan


def sample_guard(stopped,started_monotonic,started_wall,now_monotonic,now_wall,seconds):
    elapsed=now_monotonic-started_monotonic
    if stopped:
        return 'emergency_stop'
    if abs(now_wall-started_wall-elapsed)>2:
        return 'clock_discontinuity'
    if elapsed>=seconds:
        return 'window_closed'
    return None

def wait_for_warmup(seconds, status, guard, clock=time.monotonic, sleep=time.sleep):
    """Complete the fixed startup allowance even if depth arrives immediately."""
    start=clock()
    first_depth=None
    connection={}
    while True:
        elapsed=clock()-start
        failure=guard()
        if failure:
            return dict(outcome=failure,elapsed_seconds=round(elapsed,3),
                        first_depth_seconds=first_depth,final_state=connection.get('state'))
        connection=status()
        if first_depth is None and connection.get('frames',0):
            first_depth=round(elapsed,3)
        if elapsed>=seconds:
            return dict(outcome='complete',elapsed_seconds=round(elapsed,3),
                        first_depth_seconds=first_depth,final_state=connection.get('state'))
        sleep(min(.25,seconds-elapsed))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--pair', nargs=2, action='append', metavar=('A','B'))
    group.add_argument('--control-plan', type=Path, help='preregister a pinned single-market transport study')
    parser.add_argument('--stop-source',type=Path,help='read emergency stop from this existing collector')
    parser.add_argument('--seconds', type=int, default=1800)
    parser.add_argument('--interval', type=int, default=20)
    args = parser.parse_args()
    plan=load_control_plan(args.control_plan) if args.control_plan else None
    planned={}
    if plan:
        if not args.stop_source or not (args.stop_source/'lab.sqlite3').is_file():
            parser.error('the fixed transport control needs an existing read-only STOP source')
        args.seconds,args.interval=plan['seconds'],plan['interval']
        planned={case['market']:case for case in plan['cases']}
        pairs=[(mid,mid) for mid in planned]
    else:
        pairs=[tuple(pair) for pair in args.pair]
    control=None
    if args.stop_source:
        source=args.stop_source.resolve()
        if not (source/'lab.sqlite3').is_file() or args.directory.resolve().is_relative_to(source):
            parser.error('the STOP source must exist and remain separate from the stage directory')
        control=Store.readonly(source)
    if (not 1 <= len(set(pairs)) == len(pairs) <= 4
            or not all(re.fullmatch(r'[1-9][0-9]{0,15}', mid) for pair in pairs for mid in pair)
            or not 20 <= args.interval <= 60 or not 60 <= args.seconds <= 3600):
        parser.error('Use 1–4 distinct numeric pairs, 20–60s interval and 60–3,600s duration.')
    if not available():
        parser.error("Install the optional stream dependency first.")
    # Refuse an existing directory before opening any database.
    args.directory.mkdir(exist_ok=False)
    cfg = {**load_config(), 'book_transport': 'rest', 'forward_tape_limit_bytes': 32*1024*1024}
    store = Store(args.directory)
    if plan:
        cfg.update(retries=0,request_timeout_seconds=5)
    http = Http(cfg, store)
    client = MarketClient(http, store, cfg)
    ids = sorted({mid for pair in pairs for mid in pair})
    launched_wall, launched = time.time(), time.monotonic()
    started_wall, started = launched_wall, launched
    warmup=plan.get('warmup_seconds',0) if plan else 0
    data = {'mode': 'LIVE_PUBLIC_DATA', 'started': utc(started_wall), 'planned_seconds': args.seconds,
            'interval_seconds': args.interval, 'pairs': pairs, 'rounds': 0, 'config': cfg}
    if plan:
        atomic_json(args.directory/'plan.json',plan)
        data.update(study='same_condition_transport_control', planned_rounds=args.seconds//args.interval,
                    outcome='interrupted',code_id=code_version())
        if warmup:
            data.update(launched=utc(launched_wall),started=None,driver_sha256=sha256(Path(__file__).read_bytes()).hexdigest())
    atomic_json(args.directory/'summary.json', data)

    def stopped():
        return control is not None and control.get('control','emergency_stop',False)

    def guard():
        if plan:
            return sample_guard(stopped(),started,started_wall,time.monotonic(),time.time(),args.seconds)
        return 'emergency_stop' if stopped() else None

    counts = {key: Counter() for key in ('rest', 'websocket')}
    accessible = Counter()
    markets, tokens, collector = {}, [], None
    pinned = {}
    transitions = 0
    def current(mid):
        try:
            if guard():
                raise Blocked('control_window_stopped')
            market=checked_market(client,mid,expected=planned[mid]['rule'] if plan else None)
            now=time.time()
            require_checked(market,now,cfg)
            tradable(market,now)
            if plan and (set(str(e['id']) for e in market.get('events',[]))!={planned[mid]['event']}
                         or deterministic_review(market,market,now)['reason']!='same_condition_complement'):
                raise Blocked('control_market_identity_mismatch')
            return market
        except Blocked as error:
            return str(error)
    def refresh(pool, meta):
        nonlocal markets,tokens,collector,transitions
        markets = dict(zip(ids, pool.map(current, ids)))
        for mid,m in markets.items():
            if isinstance(m,dict):
                pinned.setdefault(mid, rule_hash(m))
        meta.write(dumps({'received_at':utc(), 'markets':markets})+'\n')
        meta.flush()
        if failure:=guard():
            return failure
        eligible_tokens = list(dict.fromkeys(token(markets[mid],side)
            for pair in pairs for mid,side in zip(pair,('no','yes'))
            if isinstance(markets[mid],dict)))
        # Preserve the subscription across a Gamma outage. Pricing still
        # rejects any leg that failed the current metadata refresh.
        new_tokens = list(dict.fromkeys(tokens+eligible_tokens))
        if new_tokens != tokens:
            if collector:
                collector.stop()
            tokens = new_tokens
            transitions += 1
            collector = Collector(tokens,args.directory/'websocket', cfg, check_sequences=True).start() if tokens else None
        return None

    next_metadata = 0
    try:
        with (ThreadPoolExecutor(max_workers=4) as pool,
              (args.directory/'rounds.ndjson').open('x') as tape,
              (args.directory/'metadata.ndjson').open('x') as meta):
            if warmup:
                stop_reason=guard() or refresh(pool,meta)
                if stop_reason:
                    data['outcome']=stop_reason
                    return
                data['warmup']=wait_for_warmup(warmup,lambda:collector.snapshot_status() if collector else {},guard)
                if data['warmup']['outcome']!='complete':
                    data['outcome']=data['warmup']['outcome']
                    return
                started_wall,started=time.time(),time.monotonic()
                next_metadata=started+180
                data.update(started=utc(started_wall),startup_seconds=round(started-launched,3))
                atomic_json(args.directory/'summary.json',data)
            while time.monotonic()-started < args.seconds:
                stop_reason=guard()
                if stop_reason:
                    data['outcome']=stop_reason
                    break
                round_start = time.monotonic()
                slot=int((round_start-started)//args.interval)
                if round_start >= next_metadata:
                    stop_reason=refresh(pool,meta)
                    if stop_reason:
                        data['outcome']=stop_reason
                        break
                    next_metadata = time.monotonic() + 180
                if plan:
                    admitted={token(markets[mid],side) for mid in ids if isinstance(markets[mid],dict)
                              for side in ('no','yes')}
                    selected=[tid for tid in tokens if tid in admitted]
                    rest,errors=client.books(selected,fallback=False) if selected else ({},{})
                else:
                    rest, errors = client.books(tokens) if tokens else ({}, {})
                stop_reason=guard()
                if stop_reason:
                    data['outcome']=stop_reason
                    break
                if plan and int((time.monotonic()-started)//args.interval)!=slot:
                    continue
                now=time.time()
                if collector:
                    collector.recover_if_stale(now)
                stream = collector.capture(rest,now) if collector else {}
                status = collector.snapshot_status(now) if collector else {}
                accessible.update(['rest_all' if tokens and len(rest)==len(tokens) else 'rest_incomplete',
                                   'ws_connected' if status.get('state')=='connected' else 'ws_not_connected'])
                for pair in pairs:
                    row = {'at':utc(now), 'elapsed_seconds':time.monotonic()-started,
                           'pair':pair, 'connection_healthy':status.get('connection_healthy',False),
                           'connection_session':status.get('connection_session'), 'results':{}}
                    if plan:
                        row['slot']=slot
                    for name,records in [('rest',rest),('websocket',stream)]:
                        record = {}
                        try:
                            a,b = [markets[m] for m in pair]
                            if not all(isinstance(m,dict) for m in (a,b)):
                                raise Blocked('market_metadata_unavailable')
                            if any(rule_hash(m)!=pinned[str(m['id'])] for m in (a,b)):
                                raise Blocked('rules_changed_since_enrollment')
                            for market in (a,b):
                                require_checked(market, now, cfg)
                                tradable(market, now)
                            proof = deterministic_review(a,b,now)
                            if proof['status']!='proven':
                                raise Blocked('no_current_independent_proof')
                            ra,rb = [records.get(token(m,side)) for m,side in ((a,'no'),(b,'yes'))]
                            if not ra or not rb:
                                raise Blocked('waiting_for_depth' if name=='websocket' else 'book_unavailable')
                            if name=='websocket' and (not ra['connection_session'] or ra['connection_session']!=rb['connection_session']):
                                raise Blocked('connection_mismatch')
                            ba,bb = Book.parse(ra,a,'no'), Book.parse(rb,b,'yes')
                            record.update(exchange_gap=abs(ba.exchange-bb.exchange),
                                          receipt_gap=abs(ba.received-bb.received),
                                          ages=[now-ba.exchange,now-bb.exchange],
                                          methods=[ra['method'],rb['method']],
                                          refs=[r.get('snapshot_id') or r.get('tape_ref') for r in (ra,rb)])
                            result = size_curve(a,b,ba,bb,now,cfg)
                            record['status'] = result['decision']
                            record['conditional_net'] = result['best']['net_floor']
                        except Blocked as error:
                            record['status']=str(error)
                        counts[name][record['status']]+=1
                        row['results'][name]=record
                    tape.write(dumps(row)+'\n')
                tape.flush()
                data.update(rounds=data['rounds']+1, sampled_at=utc(now), elapsed_seconds=round(time.monotonic()-started,3),
                            accessibility=dict(accessible), outcomes=counts, recent_http_errors=errors,
                            metadata_errors={mid:m for mid,m in markets.items() if isinstance(m,str)},
                            subscription_generations=transitions,
                            stream_status={k:status.get(k) for k in ('state','connections','reconnects','frames','last_error','last_depth_at')})
                atomic_json(args.directory/'summary.json',data)
                wake=started+(slot+1)*args.interval if plan else round_start+args.interval
                wake=min(wake,started+args.seconds)
                while (remaining:=wake-time.monotonic())>0:
                    stop_reason=guard()
                    if stop_reason:
                        data['outcome']=stop_reason
                        break
                    time.sleep(min(1.,remaining) if control else remaining)
                if stop_reason:
                    break
            else:
                if plan:
                    data['outcome']='window_closed'
    finally:
        if collector:
            collector.stop()
        with store.connect() as db:
            calls = db.execute("SELECT stage,body FROM events WHERE run='connection'").fetchall()
        classified = Counter((stage, json.loads(body)['url'].split('?')[0]) for stage,body in calls)
        data.update(elapsed_seconds=round(time.monotonic()-started,3) if data['started'] else 0, ended=utc(),
                    wall_seconds=round(time.time()-started_wall,3) if data['started'] else 0,
                    http_attempts=[{'event':event,'endpoint':url,'count':n} for (event,url),n in sorted(classified.items())])
        if warmup:
            data['total_wall_seconds']=round(time.time()-launched_wall,3)
        atomic_json(args.directory/'summary.json',data)


if __name__=='__main__':
    main()
