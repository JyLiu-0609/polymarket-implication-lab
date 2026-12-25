"""Prospective paired public-book comparison using one warm, isolated stream.

Each pair/window gets one scheduled check and one check at the first observable
synchronized new receipt or the same scheduled endpoint. No orders or account writes.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from statistics import median
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.certificates import checked_market, check_binding, require_checked
from polyarb.continuous import Collector
from polyarb.follow import observe
from polyarb.http import Http
from polyarb.ledger import code_version
from polyarb.logic import deterministic_review
from polyarb.markets import MarketClient, token, tradable
from polyarb.pricing import Book
from polyarb.store import Store
from polyarb.stream import available
from polyarb.rule_documents import PDF_URL, fetch_document
from polyarb.trial_rule_approval import approve_trial_proof, assess, curated_reviews, trial_approvals
from polyarb.util import Blocked, atomic_json, dec, digest, dumps, epoch, load_config, utc

POLL_SECONDS = .1
MAX_ENDPOINT_LAG = .5
PRICED = {'no_positive_size','positive_conditional_quote'}


def load_plan(path):
    plan=json.loads(path.read_text())
    use_recapture(plan)
    n,interval=plan['seconds'],plan['interval']
    if type(n) is not int or type(interval) is not int or not 10<=interval<=60 or n%interval:
        raise ValueError('invalid fixed comparison window')
    if 'renew_every_slots' in plan:
        cadence=plan['renew_every_slots']
        if not (1800<=n<=3600 and type(cadence) is int and cadence>=2 and 60<=cadence*interval<=180):
            raise ValueError('invalid bounded rule renewal schedule')
    elif not 60<=n<=240:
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


def use_recapture(plan):
    if 'trigger_capture' not in plan:
        return False
    if plan['trigger_capture']!='latest_after_gate':
        raise ValueError('invalid trigger capture policy')
    return True


def capture_frame(collector, constraints, started):
    began=time.monotonic()
    wall_now=time.time()
    records=collector.capture(constraints,wall_now)
    done=time.monotonic()
    return dict(records=records,at=time.time(),elapsed=done-started,capture_started_at=wall_now,
                capture_ms=round(1000*(done-began),3))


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


def check(pair, runtime, frame, now, cfg, store, source, *, signal=None):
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
        if signal is not None:
            for tid,record in zip(sources,ordered):
                origin=signal[tid]
                if record['connection_session']!=origin['connection_session']:
                    raise Blocked('trigger_session_changed')
                if record['received_at']<origin['received_at']:
                    raise Blocked('trigger_book_older_than_signal')
        priced=observe((pair,a,b,runtime['oldest']),records,now,cfg,sources=sources)
        result.update(priced)
        best=result.pop('best',None)
        if best:
            result['economics']={k:best[k] for k in ('quantity','gross_floor','spend','buffer','net_floor')}
    except Blocked as error:
        result['status']=str(error)
    return result


def measured_check(pair, runtime, frame, when, cfg, store, source, endpoint, cue=None):
    inputs=None
    measurement=dict(capture_started_at=frame['capture_started_at'],captured_at=frame['at'],
                     capture_ms=frame['capture_ms'])
    if cue is not None:
        inputs={tid:cue['records'][tid] for tid in runtime['constraints']}
        measurement['signal']=dict(captured_at=cue['at'],
            to_recapture_ms=round(1000*(frame['elapsed']-cue['elapsed']),3),
            books=[store.evidence('book',rec) for rec in inputs.values()])
    started=time.monotonic()
    begin=time.time()
    if begin<frame['at']:
        raise Blocked('clock_discontinuity')
    if source=='trigger':
        if begin>=endpoint:
            return None
        when=begin
    elif begin<endpoint:
        return blocked('scheduled_capture_gap')
    result=check(pair,runtime,frame,when,cfg,store,source,signal=inputs)
    if inputs is not None:
        replaced=sum(frame['records'][tid]['tape_ref']!=inputs[tid]['tape_ref']
                     for tid in inputs) if result.get('book_snapshots') else None
        measurement['signal']['replaced_legs']=replaced
    finished=time.time()
    if finished<begin:
        raise Blocked('clock_discontinuity')
    measurement.update(pricing_started_at=begin,pricing_finished_at=finished,
                       pricing_ms=round(1000*(time.monotonic()-started),3))
    return {**result,'observation':measurement}


def timing_summary(rows):
    result={}
    for arm in ('scheduled','policy'):
        samples=[r['decisions'][arm]['observation'] for r in rows if 'observation' in r['decisions'][arm]]
        triggers=[v['signal'] for v in samples if 'signal' in v]
        result[arm]=dict(measured=len(samples),trigger_measured=len(triggers),
            replaced_legs=sum(t['replaced_legs'] or 0 for t in triggers),
            recaptures_without_two_books=sum(t['replaced_legs'] is None for t in triggers),
            median_capture_ms=median(v['capture_ms'] for v in samples) if samples else None,
            median_pricing_ms=median(v['pricing_ms'] for v in samples) if samples else None,
            median_signal_to_recapture_ms=median(t['to_recapture_ms'] for t in triggers) if triggers else None)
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
            'totals':totals,'pairs':markets,
            **({'timing':timing_summary(rows)} if use_recapture(plan) else {})}


def setup(plan, cfg, client, store, *, receipt_key='setup', approvals=None, stopped=lambda:False):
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
                failures=[x for x in (a,b) if isinstance(x,str)]
                if receipt_key!='setup' and 'rules_changed_before_quote' in failures:
                    raise Blocked('rules_changed_before_quote')
                raise Blocked('market_metadata_unavailable')
            now=time.time()
            for m in (a,b):
                require_checked(m,now,cfg)
                tradable(m,now)
                if {str(e['id']) for e in (m.get('events') or [])}!={case['event']}:
                    raise Blocked('frozen_event_mismatch')
            proof=deterministic_review(a,b,now)
            document=None
            if approvals is not None:
                def attachment():
                    client.http.reserve()
                    try:
                        body=fetch_document()
                    except Blocked as error:
                        store.event('connection','rule_document_error',dict(url=PDF_URL,error=str(error)))
                        raise
                    store.event('connection','rule_document',dict(url=PDF_URL))
                    return body
                proposed,document=assess(a,b,now,cfg,proof,clock=time.time,
                                         load_document=attachment,stopped=stopped)
                proof=approve_trial_proof(proposed,a,b,proposed['certificate']['as_of'],approvals[key])
            if proof['status']!='proven':
                raise Blocked('no_current_independent_proof')
            tids=(token(a,'no'),token(b,'yes'))
            if len(set(tids))!=2:
                raise Blocked('shadow_tokens_not_distinct')
            candidates[key]=dict(markets=(a,b),proof=proof,tokens=tids)
            if document is not None:
                candidates[key]['rule_document']=document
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
    store.put('shadow',receipt_key,dict(markets=markets,admission=admission,http_errors=errors,
              cases={k:dict(proof=c['proof'],constraints=[r['snapshot_id'] for r in c['constraints'].values()],
                            **({'rule_document':c['rule_document']} if 'rule_document' in c else {}))
                     for k,c in live.items()}))
    return live,admission



class ResearchHttp(Http):
    """Bound externally initiated reads and observe STOP before each request."""
    def __init__(self,cfg,store,stop,limit):
        from threading import Lock
        super().__init__(cfg,store)
        self.stop,self.remaining,self.lock=stop,limit,Lock()

    def reserve(self):
        with self.lock:
            if self.stop():
                raise Blocked('emergency_stop')
            if self.remaining<=0:
                raise Blocked('renewal_request_budget_exhausted')
            self.remaining-=1

    def request(self,*args,**kwargs):
        self.reserve()
        return super().request(*args,**kwargs)


def book_terms(runtime):
    return {tid:(row['raw'].get('market'),dec(row['raw']['min_order_size']),
                 dec(row['raw']['tick_size']),row['raw']['neg_risk'])
            for tid,row in runtime['constraints'].items()}


def renewed_inputs(initial, refreshed, admission, retired, deadline, finished):
    """Select one on-time version of each pair's full inputs for both arms."""
    live,reasons={},{}
    incompatible={'rules_changed_before_quote','clarification_requires_manual_reaudit',
                  'frozen_event_mismatch','shadow_tokens_not_distinct','invalid_rest_constraints_identity',
                  'independent_rule_proposal_changed','rule_document_changed'}
    for key,original in initial.items():
        candidate=refreshed.get(key)
        reason=admission.get(key,'market_metadata_unavailable')
        if (reason in incompatible or candidate is not None and book_terms(candidate)!=book_terms(original)):
            retired.add(key)
        if key in retired:
            reasons[key]='renewal_terms_changed'
        elif finished>deadline:
            reasons[key]='renewal_missed_deadline'
        elif candidate is None:
            reasons[key]=reason
        else:
            live[key]=candidate
            reasons[key]='admitted'
    return live,reasons



def stream_failure(collector,cadence):
    if cadence:
        if collector.state.constraints_invalid:
            return 'stream_constraints_changed'
        if collector.fatal:
            return 'stream_terminal_failure'
    return None



def renewal_config(cfg):
    return dict(cfg,request_timeout_seconds=min(4,cfg.get('request_timeout_seconds',4)),retries=0)


def run(plan, directory, stop, cfg, *, require_live_review=False):
    cadence=plan.get('renew_every_slots')
    recapture=use_recapture(plan)
    approvals=trial_approvals(plan,curated_reviews()) if cadence or recapture or require_live_review else None
    if recapture and plan.get('pricing_code_id')!=code_version():
        raise ValueError('pricing code differs from the registered candidate')
    if cadence and cadence*plan['interval']+15>cfg['catalog_ttl_seconds']:
        raise ValueError('renewal cadence leaves insufficient metadata freshness margin')
    if approvals is not None:
        cfg=renewal_config(cfg)
        if plan.get('config_digest')!=digest(cfg):
            raise ValueError('the preregistered study configuration differs')
    def stopping():
        state=stop()
        return state if isinstance(state,str) else 'emergency_stop' if state else None
    directory.mkdir(exist_ok=False)
    atomic_json(directory/'plan.json',plan)
    atomic_json(directory/'config.json',cfg)
    store=Store(directory)
    if approvals is not None:
        store.put('shadow','trial_approvals',approvals)
    collector=None
    rows=[]
    outcome='interrupted'
    started=None
    warm_duration=None
    stream_before_stop={}
    capture_calls=0
    began=time.monotonic()
    renewal_waves=0
    renewal_gaps=0
    try:
        if reason:=stopping():
            outcome=reason
            return
        http=(ResearchHttp(cfg,store,stop,5*len(plan['cases'])+1) if approvals is not None else Http(cfg,store))
        live,admission=setup(plan,cfg,MarketClient(http,store,cfg),store,approvals=approvals,stopped=stop)
        if reason:=stopping():
            outcome=reason
            return
        if not live:
            outcome='no_admitted_pairs'
            return
        initial=live
        initial_admission=admission
        retired=set()
        context='setup'
        all_constraints={t:r for c in live.values() for t,r in c['constraints'].items()}
        collector=Collector(all_constraints,directory/'websocket',cfg,check_sequences=True).start()
        warming=time.monotonic()
        while time.monotonic()-warming<8:
            if reason:=stopping():
                outcome=reason
                return
            if not cadence and collector.capture(all_constraints):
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
                renewal_gap=bool(cadence and slot and slot%cadence==0)
                if renewal_gap:
                    renewal_gaps+=1
                    if reason:=stopping():
                        outcome=reason
                        return
                    case_group=[c for c in plan['cases'] if ':'.join(c['pair']) in initial.keys()-retired]
                    context=f'renewal:{slot}'
                    attempted=bool(case_group and time.time()<end and time.monotonic()-started<limit)
                    refreshed,reasons={},{}
                    if attempted:
                        renewal_waves+=1
                        http=ResearchHttp(cfg,store,stop,5*len(case_group)+1)
                        refreshed,reasons=setup(dict(plan,cases=case_group),cfg,MarketClient(http,store,cfg),
                                                store,receipt_key=context,approvals=approvals,stopped=stop)
                    if reason:=stopping():
                        outcome=reason
                        return
                    finished=time.time()
                    if abs(finished-wall-(time.monotonic()-started))>MAX_ENDPOINT_LAG:
                        outcome='clock_discontinuity'
                        return
                    accepted,reasons=renewed_inputs(initial,refreshed,reasons,retired,end,
                                                    finished if attempted else max(finished,end+1))
                    live=accepted
                    admission={**initial_admission,**reasons}
                    all_constraints={t:r for c in live.values() for t,r in c['constraints'].items()}
                    store.put('shadow',f'activation:{slot}',dict(attempted=attempted,
                              finished_at=finished,admission=admission))
                while time.monotonic()-started<limit:
                    before=time.monotonic()
                    if before>=next_stop:
                        if reason:=stopping():
                            outcome=reason
                            return
                        next_stop=before+1
                        collector.recover_if_stale()
                        if reason:=stream_failure(collector,cadence):
                            outcome=reason
                            return
                    if renewal_gap:
                        time.sleep(max(0,min(.2,limit+started-time.monotonic())))
                        continue
                    previous=latest
                    latest=capture_frame(collector,all_constraints,started)
                    capture_calls+=1
                    records,elapsed,now=(latest[k] for k in ('records','elapsed','at'))
                    if abs(now-wall-elapsed)>MAX_ENDPOINT_LAG:
                        outcome='clock_discontinuity'
                        return
                    if elapsed>=limit or now>=end:
                        latest=previous
                        break
                    for key,c in live.items():
                        if key in fired or elapsed<opening:
                            continue
                        if eligible_signal(records,c['tokens'],wall+opening,now,cfg):
                            if reason:=stopping() or stream_failure(collector,cadence):
                                outcome=reason
                                return
                            actual=time.monotonic()-started
                            if actual>=limit or time.time()>=end:
                                break
                            if not recapture:
                                fired[key]=check(key,c,latest,now,cfg,store,'trigger')
                                continue
                            repricing=capture_frame(collector,c['constraints'],started)
                            capture_calls+=1
                            if abs(repricing['at']-wall-repricing['elapsed'])>MAX_ENDPOINT_LAG:
                                outcome='clock_discontinuity'
                                return
                            if repricing['elapsed']>=limit or repricing['at']>=end:
                                break
                            if reason:=stopping() or stream_failure(collector,cadence):
                                outcome=reason
                                return
                            outcome_at_signal=measured_check(key,c,repricing,repricing['at'],cfg,store,
                                                            'trigger',end,cue=latest)
                            if outcome_at_signal is not None:
                                fired[key]=outcome_at_signal
                    time.sleep(max(0,min(POLL_SECONDS-(time.monotonic()-before),limit+started-time.monotonic())))
                if reason:=stopping() or stream_failure(collector,cadence):
                    outcome=reason
                    return
                elapsed=time.monotonic()-started
                if abs(time.time()-end-(elapsed-limit))>MAX_ENDPOINT_LAG:
                    outcome='clock_discontinuity'
                    return
                for case in plan['cases']:
                    key=':'.join(case['pair'])
                    if renewal_gap:
                        scheduled=blocked('scheduled_renewal_gap')
                    elif key not in live:
                        scheduled=blocked(admission[key])
                    elif (latest is None or limit-latest['elapsed']>MAX_ENDPOINT_LAG
                          or elapsed-limit>MAX_ENDPOINT_LAG):
                        scheduled=blocked('scheduled_capture_gap')
                    elif recapture:
                        scheduled=measured_check(key,live[key],latest,end,cfg,store,'scheduled',end)
                    else:
                        scheduled=check(key,live[key],latest,end,cfg,store,'scheduled')
                    row=dict(slot=slot,pair=case['pair'],close_at=utc(end),
                             decisions=decisions(scheduled,fired.get(key)))
                    if cadence:
                        row['rule_context']=context
                    log.write(dumps(row)+'\n')
                    rows.append(row)
                log.flush()
        outcome='closed'
    except Blocked as error:
        if str(error)!='clock_discontinuity':
            raise
        outcome='clock_discontinuity'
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
        if cadence:
            summary.update(renewal_waves=renewal_waves,renewal_gap_slots=renewal_gaps)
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
    if plan.get('implementation_sha256')!=sha256(Path(__file__).read_bytes()).hexdigest():
        parser.error('the live plan must pin the exact runner implementation')
    try:
        registered=epoch(plan.get('registered_at'))
    except Blocked:
        parser.error('the live plan must include a preregistration time')
    if registered>time.time():
        parser.error('the live plan must be registered before the observation')
    control=Store.readonly(source)
    cfg={**load_config(),'book_transport':'rest','forward_tape_limit_bytes':32*1024*1024}
    def stop():
        if control.get('control','emergency_stop',False):
            return 'emergency_stop'
        if not control.get('control','watch',False):
            return 'watch_paused'
        return None
    try:
        run(plan,args.directory,stop,cfg,require_live_review=True)
    except Blocked as error:
        parser.error(str(error))
    print((args.directory/'summary.json').read_text())


if __name__=='__main__':
    main()
