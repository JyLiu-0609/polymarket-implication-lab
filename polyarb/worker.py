"""One bounded local measurement. No scheduler, service registration, funding or model calls."""
import json
import math
import threading
import time
from collections import Counter
from pathlib import Path
from .forward import directory_bytes
from .ledger import append, code_version
from .scout import Scout
from .supervision import classify, failure_class, stopped
from .store import Store
from .util import Blocked, digest, epoch, utc


# follow() samples every two seconds. Enforce its limit on read as well,
# independently of a persisted witness's claimed expiry.
SAMPLE_INTERVAL_SECONDS = 2


def schedule(start, seconds, period, window):
    if not (0<window<=180 and max(30,window)<=period<=900 and period<=seconds<=86400 and seconds%period==0):
        raise Blocked('invalid_window_schedule')
    return dict(start=start,end=start+seconds,period=period,window=window,slots=seconds//period,
                scheduled_seconds=seconds,requested_seconds=seconds//period*window,
                minimum_coverage=.90,maximum_gap=900,max_book_age_seconds=30,code_id=code_version())


def clipped(intervals,start,end):
    total=0.
    for a,b in sorted(intervals):
        if not (math.isfinite(a) and math.isfinite(b) and 0<b-a<=4.00001):
            continue
        lo,hi=max(start,a),min(end,b)
        if hi>lo:
            total+=hi-lo
            start=hi
    return total


def timestamp(value):
    return type(value) in (float, int) and math.isfinite(value)


def observation_intervals(stream, launch, publication, slot, issues):
    """Both actual endpoints must be observable. Never fabricate a clipped sample."""
    def checked(name):
        valid = []
        for span in stream.get(name, []):
            if (isinstance(span, (list, tuple)) and len(span) == 2
                    and all(timestamp(t) for t in span)
                    and launch <= span[0] < span[1] <= publication):
                valid.append(tuple(span))
        rejected = len(stream.get(name, [])) - len(valid)
        if rejected:
            issues.append(dict(slot=slot, reason='outside_launch_or_publication',
                               field=name, rejected=rejected))
        return valid

    verified = checked('verified_intervals')
    price = checked('priceable_intervals')
    return verified, [span for span in price if span in verified]


def age_seconds(now, stamp):
    if isinstance(stamp, bool):
        return None
    try:
        age = now - epoch(stamp)
        return age if math.isfinite(age) else None
    except (Blocked, TypeError, OverflowError, OSError):
        return None


def readiness(plan, completed, pulse, now):
    """Availability at query time, separate from past priceable intervals."""
    ttl = plan.get('max_book_age_seconds', 30)

    def recent(stamp):
        age = age_seconds(now, stamp)
        return age is not None and 0 <= age <= ttl

    beat = age_seconds(now, pulse.get('at'))
    alive = pulse.get('state') == 'running' and beat is not None and 0 <= beat <= 12
    published = bool(completed) and 0 <= now-max(completed) <= plan['maximum_gap']
    book = pulse.get('last_book_success')
    book = book if isinstance(book, dict) else {}
    tick = pulse.get('latest_tick')
    tick = tick if isinstance(tick, dict) else {}
    rest = recent(book.get('at')) and ('latest_exchange_at' not in book or recent(book['latest_exchange_at']))
    tick_age = age_seconds(now, tick.get('at'))
    stream = (tick_age is not None and 0 <= tick_age <= ttl and tick_age < 2*SAMPLE_INTERVAL_SECONDS
              and recent(tick.get('receipt_at'))
              and recent(tick.get('latest_exchange_at')))
    ready = (alive and not pulse.get('control_stopped') and published
             and now < plan['end'] and (rest or stream))
    expiry = age_seconds(now, tick.get('priceable_until'))
    count = tick.get('pairs')
    priceable = (ready and type(count) is int and count > 0
                 and expiry is not None and -ttl <= expiry < 0
                 and stream)
    return dict(worker_alive=alive, heartbeat_age_seconds=beat, ready=ready, market_data_ready=ready,
                quote_priceable=priceable, latest_tick=tick or None,
                recent_publication=published, fresh_rest=rest, fresh_stream=stream,
                last_book_receipt_age_seconds=age_seconds(now, book.get('at')),
                latest_exchange_age_seconds=age_seconds(now, book.get('latest_exchange_at')))


def score(plan, rounds, pulse, now):
    start,end=plan['start'],plan['end']
    until=min(end,max(start,now))
    elapsed=until-start
    shown,events,completed=[],[],[]
    freshness=Counter()
    last_valid=None
    missing_coverage=[]
    chronology=[]
    valid=priceable=0.
    failures=Counter()
    late, ontime, unpublished, delays = [], [], [], []
    classified = Counter()
    seen=set()
    totals=Counter()
    last_group=start
    for row in sorted(rounds,key=lambda r:r['slot']):
        i=row['slot']
        if i in seen or i<0 or i>=plan['slots']:
            raise Blocked('duplicate_or_unscheduled_slot')
        seen.add(i)
        left=start+i*plan['period']
        right=min(until,left+plan['period'])
        launch=row.get('at')
        if timestamp(launch) and launch <= until:
            delays.append(max(0,launch-left))
        if row.get('failure'):
            classified[failure_class(row['failure'])] += 1
            failures[row['failure']]+=1
        at=row.get('published')
        if at is None:
            unpublished.append(i)
            continue
        if not timestamp(launch) or not left <= launch < left+plan['period']:
            chronology.append(dict(slot=i,reason='launch_outside_slot'))
            continue
        if not timestamp(at) or at < launch or at > until:
            chronology.append(dict(slot=i,reason='publication_outside_launch_or_cutoff'))
            continue
        if at >= left+plan['period']:
            late.append(i)
        else:
            ontime.append(at)
        stream=row['stream']
        freshness.update(stream.get('observations',{}))
        if row.get('last_valid') is not None:
            age=age_seconds(at, row['last_valid'])
            if age is None or not 0 <= age <= at-launch+1e-6:
                chronology.append(dict(slot=i,reason='last_valid_outside_launch_or_publication'))
            elif last_valid is None or age < age_seconds(at,last_valid):
                last_valid=row['last_valid']
        completed.append(at)
        if row.get('first_groups'):
            last_group=max(last_group,at)
        for name in ('first_groups','first','repeat','valid','positive','trades','rate_limits','model_calls'):
            totals[name]+=row.get(name,0)
        totals['unnumbered_updates']+=stream.get('unnumbered_updates',0)
        totals['reconnects']+=stream.get('reconnects',0)
        verified,price=observation_intervals(stream,launch,at,i,chronology)
        count=min(plan['window'],clipped(verified,left,right))
        if count<plan['window']:
            missing_coverage.append(dict(slot=i,missing_seconds=plan['window']-count,
                                         state=stream.get('state','unknown')))
        valid+=count
        priceable+=min(count,clipped(price,left,right))
        if stream.get('state')!='completed':
            failures[stream.get('state','unknown')]+=1
    bounds=[start,*sorted(completed),until]
    for a,b in zip(bounds,bounds[1:]):
        if b-a>plan['maximum_gap']:
            reasons={row['failure'] for row in rounds if row.get('failure')
                     and timestamp(row.get('at')) and a<=row['at']<=b}
            events.append(dict(start=utc(a),end=utc(b),seconds=b-a,observations=sorted(reasons),
                               cause='unknown' if not reasons else 'observed_errors_causality_unconfirmed'))
    for i in range(plan['slots']):
        if i not in seen and start+i*plan['period']<until:
            shown.append(i)
    requested=plan['requested_seconds']
    due=min(plan['slots'],int(elapsed//plan['period']))
    # Completed slots are never reopened or replaced by later samples.
    remaining=plan['slots']-len(seen.union(range(due)))
    maximum=(valid+remaining*plan['window'])/requested
    runtime=min(pulse.get('runtime',0),elapsed)
    blockers=[]
    if chronology:
        blockers.append('invalid_chronology')
    if pulse.get('anomalies'):
        blockers.append('clock_anomaly')
    if maximum < plan['minimum_coverage']:
        blockers.append('coverage_unreachable')
    if events:
        blockers.append('publication_gap')
    health = readiness(plan,ontime,pulse,now)
    if not health['worker_alive'] and pulse.get('state') == 'running':
        evidence = 'heartbeat_stale_cause_unknown'
    else:
        evidence = 'heartbeat_present' if health['worker_alive'] else 'not_running'
    return dict(unpublished_slots=unpublished,late_publications=late,
                failure_classes=dict(classified),collector_evidence=evidence,
                launch_delay_max_seconds=max(delays, default=None),
                scheduled_wall_seconds=end-start,elapsed_wall_seconds=elapsed,
                actual_runtime_seconds=runtime,runtime_method='monotonic heartbeat lower bound excluding gaps over 12s',
                requested_observation_seconds=requested,verified_observation_seconds=valid,
                priceable_seconds=priceable,coverage_of_request=valid/requested,
                coverage_of_full_wall=valid/(end-start),coverage_of_elapsed=valid/elapsed if elapsed else 0,
                complete_rounds=len(completed),missing_slots=shown,gaps_over_15_minutes=events,
                seconds_since_new_group=until-last_group,diagnostics=dict(failures),counts=dict(totals),
                observations=dict(freshness),last_valid_pair_at=last_valid,
                uncredited_by_completed_slot=missing_coverage,
                max_remaining_coverage=min(1.,maximum),
                **health,state=pulse.get('state','unknown'),
                permanent_blockers=blockers,chronology_issues=chronology,
                last_book_success=pulse.get('last_book_success'),clock_anomalies=pulse.get('anomalies',0),
                data_bytes=pulse.get('bytes'),last_run=pulse.get('last_run'),
                meets_duration_and_coverage=(end-start>=86400 and until==end and not events
                  and valid/requested>=plan['minimum_coverage'] and pulse.get('state')=='finished'
                  and not pulse.get('anomalies') and not chronology),
                accepted=False,review_required=True)


def report(directory):
    with Store.readonly(directory).snapshot() as store:
        plan=store.get('worker','plan')
        if not plan:
            raise Blocked('unknown_measurement')
        pulse=store.get('worker','pulse',{})
        pulse['control_stopped']=stopped(store)
        pulse['latest_tick']=store.get('connection','measurement_tick')
        result=score(plan,store.all('measurement_slot',plan['slots']+1),pulse,time.time())
        clocks=store.all('clock_anomaly',plan['scheduled_seconds'])
        result['clock_evidence']=dict(Counter(classify(c['wall_delta'],c['monotonic_delta'],[]) for c in clocks))
        result['clock_without_deltas']=max(0,result['clock_anomalies']-len(clocks))
        return dict(plan=plan,result=result,clock_events=clocks,last_phase=store.get('worker','phase'))


def elapsed_credit(wall,mono):
    if not (0<=wall<=12 and 0<=mono<=12 and abs(wall-mono)<2):
        return 0.,1
    return min(wall,mono),0


def heartbeat_sample(store, pulse, wall, mono, t, m):
    credit, anomaly = elapsed_credit(t-wall, m-mono)
    pulse.update(at=t, runtime=pulse['runtime']+credit, anomalies=pulse['anomalies']+anomaly,
                 bytes=directory_bytes(store.directory), last_book_success=store.get('connection','last_book_success'))
    # Preserve the measured deltas, never infer a cause or credit the missing interval.
    with store.connect() as db:
        if anomaly:
            append(db, 'clock_anomaly', str(pulse['anomalies']),
                   dict(start=wall, end=t, wall_delta=t-wall, monotonic_delta=m-mono, credit=0))
        db.execute('INSERT OR REPLACE INTO objects VALUES(?,?,?,?)',
                   ('worker','pulse',json.dumps(pulse),t))


def run(directory,cfg,seconds,period,window,*,driver=None):
    schedule(0,seconds,period,window)
    directory=Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise Blocked('new_empty_measurement_directory_required')
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/'measurement.lock').open('x'):
        pass
    cfg=dict(cfg,measurement_only=True,model_call_limit=0,discovery_stream_seconds=window,
             catalog_mode='sweep',book_transport='rest')
    store=Store(directory)
    plan=schedule(time.time(),seconds,period,window)
    scout=Scout(store,cfg,default=True)
    plan['bounded_slots'] = driver is not None
    plan.update(config_id=digest(scout.cfg),max_book_age_seconds=scout.cfg['max_book_age_seconds'],
                storage_limit=cfg['discovery_storage_limit_bytes'])
    store.put('worker','plan',plan)
    store.put('worker','config',scout.cfg)
    done=threading.Event()
    pulse=dict(state='running',runtime=0.,anomalies=0,at=plan['start'])
    def heartbeat():
        wall,mono=time.time(),time.monotonic()
        while True:
            done.wait(3)
            t,m=time.time(),time.monotonic()
            heartbeat_sample(store,pulse,wall,mono,t,m)
            if done.is_set():
                return
            if t<wall or pulse['bytes']>=plan['storage_limit'] or t>=plan['end']:
                pulse['stop_reason']='clock_reversal' if t<wall else 'storage_limit' if pulse['bytes']>=plan['storage_limit'] else 'finished'
                store.put('control','watch',False)
            wall,mono=t,m
    thread=threading.Thread(target=heartbeat,daemon=True)
    thread.start()
    state='interrupted'
    seen=set()
    try:
        while time.time()<plan['end']:
            if not thread.is_alive():
                raise Blocked('heartbeat_lost')
            if store.get('control','emergency_stop',False) or not store.get('control','watch',False):
                state=pulse.get('stop_reason','stopped')
                break
            if directory_bytes(directory)>=plan['storage_limit']:
                state='storage_limit'
                break
            index=int((time.time()-plan['start'])//period)
            if index>=plan['slots']:
                state='finished'
                break
            if index<0:
                state='clock_reversal'
                break
            if index in seen:
                time.sleep(min(1, max(0,plan['start']+(index+1)*period-time.time())))
                continue
            seen.add(index)
            row=dict(slot=index,at=time.time())
            try:
                if driver is None:
                    try:
                        summary=scout.cycle()
                    finally:
                        store.put('connection','measurement_tick',None)
                else:
                    deadline=plan['start']+(index+1)*period
                    summary=driver(store,scout.cfg,deadline,row,heartbeat=thread)
                    if not summary:
                        row.setdefault('failure','empty_publication')
                    if 'storage_limit' in row.get('failure',''):
                        pulse['stop_reason']='storage_limit'
                        store.put('control','watch',False)
                    if row.get('failure') in ('clock_reversal','heartbeat_lost'):
                        pulse['stop_reason']=row['failure']
                        store.put('control','watch',False)
            except (Blocked, OSError,ValueError) as exc:
                if driver is not None:
                    raise  # A supervisor failure may leave writer ownership unknown.
                row['failure']=str(exc)[:160]
                if 'storage_limit' in str(exc):
                    store.put('control','watch',False)
                    pulse['stop_reason']='storage_limit'
                summary=store.get('scout_round',getattr(scout.store,'run',''))
            if summary and summary['id']!=pulse.get('last_run'):
                rid=summary['id']
                pulse['last_run']=rid
                row.update({k:summary[k] for k in ('first','first_groups','repeat','valid','positive','trades','stream')})
                info=store.get('run',rid)
                row.update(run=rid,published=epoch(summary['published_at']),
                           last_valid=info.get('latest_valid_pair_at'),
                           model_calls=info['ai']['calls_this_scan'],
                           rate_limits=sum(e['stage']=='http_error' and 'HTTP 429' in e['body'].get('error','')
                                           for e in store.timeline(rid)))
            with store.connect() as db:
                append(db,'measurement_slot',str(index),row)
            print(json.dumps(dict(slot=index,run=row.get('run'),stream=row.get('stream',{}).get('state'),
                                  error=row.get('failure'),valid=row.get('valid'))),flush=True)
        else:
            state=pulse.get('stop_reason','finished')
    finally:
        scout.close()
        done.set()
        thread.join()
        store.put('worker','pulse',dict(pulse,state=state,at=time.time()))
        store.put('control','watch',False)
    return report(directory)
