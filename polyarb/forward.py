"""Frozen-cohort, forward-only public-data study. No wallet or order API."""
from __future__ import annotations
import json
import math
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from .util import Blocked, atomic_json, dec, digest, dumps, epoch, utc
from .markets import MarketClient, GAMMA, rule_hash, token, tradable
from .logic import deterministic_review, parse_event
from .pricing import Book, size_curve
from .paper import make_plan, execute, mark
from .store import Store
from .http import Http
from .health import audit_coverage,coverage_interval,stream_status

SEEDS=[str(n) for n in range(701486,701497)]


def refresh(client, ids):
    """Fetch each clarification page, fail closed on incompleteness or ambiguity."""
    def one(mid):
        m=client.refresh(mid);rows=[];offset=0;seen=set()
        while True:
            page=client.http.get(GAMMA+'/market-clarifications',{'market_id':mid,'limit':100,'offset':offset})
            if not isinstance(page,list):
                raise Blocked('clarification_envelope_unknown')
            if any(str(x.get('marketId'))!=str(mid) for x in page):
                raise Blocked('clarification_filter_mismatch')
            key=digest(page)
            if page and key in seen:
                raise Blocked('clarification_pagination_not_advancing')
            seen.add(key);rows.extend(page)
            if len(page)<100:
                break
            offset+=100
            if offset>=10000:
                raise Blocked('clarification_pagination_limit')
        m['clarifications']=sorted(rows,key=lambda x:str(x.get('id')))
        m['_clarifications_checked_at']=utc()
        return str(mid),m
    with ThreadPoolExecutor(max_workers=client.cfg['workers']) as pool:
        return dict(pool.map(one,ids))


def prepare(store,cfg,count=15):
    if not 10<=count<=20:
        raise Blocked('cohort_size_must_be_10_to_20')
    if (store.directory/'cohort.json').exists():
        raise Blocked('cohort_already_frozen_use_new_data_directory')
    client=MarketClient(Http(cfg,store),store,cfg);markets=refresh(client,SEEDS)
    accepted=[];rejected=[];now=time.time()
    for a in markets.values():
        for b in markets.values():
            if a['id']==b['id']:
                continue
            review=deterministic_review(a,b,now)
            review['assumptions']=['Normal binary resolution follows the frozen rules consistently.',
                'Gamma clarification endpoint complete at fetched time; delayed or unindexed external changes remain a risk.']
            review['reviewer']='exact-template-checker-v1 + forward-cohort-rule-inspection'
            try:
                tradable(a,now);tradable(b,now)
                if a['clarifications'] or b['clarifications']:
                    raise Blocked('clarification_requires_manual_reaudit')
                if review['status']!='proven':
                    raise Blocked(review['reason'])
                sa,sb=parse_event(a),parse_event(b)
                if not sa or not sb:
                    raise Blocked('not_supported_cohort_family')
                accepted.append({'id':digest([a['id'],b['id'],review['rule_hash_a'],review['rule_hash_b']])[:20],
                    'a':str(a['id']),'b':str(b['id']),'review':review,
                    'threshold_a':sa.threshold,'threshold_b':sb.threshold,
                    'family':'BTCUSDT / Binance spot / one-minute final high / 2026 touch',
                    'selection_distance':str(dec(sa.threshold)-dec(sb.threshold))})
            except Blocked as e:
                rejected.append({'a':str(a['id']),'b':str(b['id']),'reason':str(e),'review':review})
    # Adjacent thresholds first; deterministic tie-break, fixed before quote inspection.
    accepted.sort(key=lambda c:(dec(c['selection_distance']),dec(c['threshold_b'])))
    if len(accepted)<count:
        raise Blocked('insufficient_current_proven_cross_market_pairs')
    selected=accepted[:count]
    cohort={'schema':1,'created_at':utc(),'origin':'live_public_rules','pairs':selected,'markets':markets,
        'selection':'Exact supported touch template; adjacent thresholds then increasing lower threshold. Selected before depth/prices.',
        'independent_event_families':1,'independence_note':'15 overlapping implications are not 15 independent alpha samples.',
        'not_selected_proven':accepted[count:],'rejected':rejected,
        'minimum_policy':'both_share_and_cash','model_used':False,
        'model_note':'Deterministic numeric/template proofs; no live model credential needed for this cohort.'}
    cohort['id']=digest(cohort)[:20]
    atomic_json(store.directory/'cohort.json',cohort)
    return {'cohort_id':cohort['id'],'pairs':len(selected),'markets':len(markets),'independent_event_families':1}


def init_tables(store):
    with store.connect() as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS forward_ticks(
        seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, session TEXT, covered REAL, body TEXT);
        CREATE TABLE IF NOT EXISTS forward_observations(
        tick INTEGER, pair TEXT, status TEXT, reason TEXT, net TEXT, body TEXT, PRIMARY KEY(tick,pair));
        CREATE TABLE IF NOT EXISTS forward_pair_stats(pair TEXT PRIMARY KEY, body TEXT);''')


def evaluate(cohort,markets,records,now,cfg,metadata_at):
    rows=[]
    for c in cohort['pairs']:
        row={'pair':c['id'],'a':c['a'],'b':c['b'],'status':'blocked','at':utc(now)}
        try:
            if now-metadata_at>cfg.get('forward_metadata_max_age_seconds',600):
                raise Blocked('stale_market_metadata_or_constraints')
            a,b=markets[c['a']],markets[c['b']]
            if rule_hash(a)!=c['review']['rule_hash_a'] or rule_hash(b)!=c['review']['rule_hash_b']:
                raise Blocked('pinned_rules_or_clarifications_changed_reaudit_required')
            ra,rb=records[token(a,'no')],records[token(b,'yes')]
            ba,bb=Book.parse(ra,a,'no'),Book.parse(rb,b,'yes')
            row['evidence']={'a':ra.get('tape_ref'),'b':rb.get('tape_ref'),
                'constraints_a':ra.get('constraints_source_snapshot'),'constraints_b':rb.get('constraints_source_snapshot'),
                'exchange_a':utc(ba.exchange),'exchange_b':utc(bb.exchange),
                'received_a':utc(ba.received),'received_b':utc(bb.received)}
            # Shadow uses identical timing/depth/fees/risk limits, relaxing ONLY cash minimum.
            try:
                shadow=size_curve(a,b,replace(ba,minimum_cash=dec(0)),replace(bb,minimum_cash=dec(0)),now,cfg)
                shadow['best']['minimum_policy']='shares_only_sensitivity_not_venue_acceptance'
                row['shares_only_sensitivity']={'best':shadow['best'],'decision':shadow['decision'],
                    'eligible_for_paper':False}
            except Blocked as e:
                row['sensitivity_error']=str(e)
            curve=size_curve(a,b,ba,bb,now,cfg)
            row.update(status='valid',best=curve['best'],failed_sizes=curve['failed_sizes'],decision=curve['decision'])
        except (Blocked,KeyError) as e:
            row['reason']=str(e) if isinstance(e,Blocked) else 'waiting_for_full_depth_or_constraints'
        rows.append(row)
    return rows


def save_tick(store,session,at,covered,rows,stream):
    with store.connect() as db:
        cur=db.execute('INSERT INTO forward_ticks(at,session,covered,body) VALUES(?,?,?,?)',
                       (at,session,covered,dumps(stream)))
        seq=cur.lastrowid
        db.executemany('INSERT INTO forward_observations VALUES(?,?,?,?,?,?)',[
            (seq,r['pair'],r['status'],r.get('reason'),str(r['best']['net_floor']) if r.get('best') else None,dumps(r)) for r in rows])
        for r in rows:
            old=db.execute('SELECT body FROM forward_pair_stats WHERE pair=?',(r['pair'],)).fetchone()
            stat=json.loads(old[0]) if old else {'pair':r['pair'],'observations':0,'valid':0,'positive':0,'shadow_positive':0,'episodes':0,'last_positive':False,'best':None}
            positive=r.get('decision')=='positive_conditional_quote'
            stat['observations']+=1;stat['valid']+=r['status']=='valid';stat['positive']+=positive
            stat['shadow_positive']+=r.get('shares_only_sensitivity',{}).get('decision')=='positive_conditional_quote'
            stat['episodes']+=positive and not stat['last_positive'];stat['last_positive']=positive
            if r.get('best') and (stat['best'] is None or dec(r['best']['net_floor'])>dec(stat['best']['net_floor'])):
                stat['best']={'pair':r['pair'],'at':r['at'],'net_floor':str(r['best']['net_floor']),'quantity':str(r['best']['quantity'])}
            db.execute('INSERT OR REPLACE INTO forward_pair_stats VALUES(?,?)',(r['pair'],dumps(stat)))
    return seq


def paper_cycle(store,client,collector,cohort,markets,rows,cfg,session):
    candidates={c['id']:c for c in cohort['pairs']}
    for row in rows:
        if store.get('control','forward_stop',False) or store.get('control','emergency_stop',False):
            break
        if row.get('decision')!='positive_conditional_quote':
            continue
        c=candidates[row['pair']]
        try:
            # Fresh independent metadata reread before planning; no shadow quote enters here.
            current=refresh(client,[c['a'],c['b']]);a,b=current[c['a']],current[c['b']]
            if any(rule_hash(current[k])!=c['review']['rule_hash_'+s] for k,s in [(c['a'],'a'),(c['b'],'b')]):
                raise Blocked('rules_changed_before_paper_plan')
            books=collector.capture(collector.constraints);now=time.time()
            ra,rb=books[token(a,'no')],books[token(b,'yes')]
            for r in (ra,rb):
                r['snapshot_id']=store.evidence('book',r)
            ba,bb=Book.parse(ra,a,'no'),Book.parse(rb,b,'yes')
            curve=size_curve(a,b,ba,bb,now,{**cfg,'max_shares':cfg['max_unhedged_shares']})
            quote=curve['best']
            plan=make_plan(session,c,c['review'],quote['quantity'],a,b,ba,bb,quote,cfg)
            store.put('plan',plan['id'],plan)
            for m in current.values():
                store.evidence('market',m)
            time.sleep(cfg['execution_delay_seconds'])
            first=collector.capture(collector.constraints)[token(a,'no')];t1=time.time()
            first['snapshot_id']=store.evidence('book',first)
            time.sleep(cfg['execution_delay_seconds'])
            second=collector.capture(collector.constraints).get(token(b,'yes'),{});t2=time.time()
            if second:
                second['snapshot_id']=store.evidence('book',second)
            for scenario in ('conservative','lenient'):
                try:
                    execute(store,plan,scenario,a,b,first,second,t1,t2,cfg)
                except Blocked as e:
                    store.event(session,'paper_blocked',{'pair':c['id'],'scenario':scenario,'reason':str(e)})
        except (Blocked,KeyError) as e:
            store.event(session,'paper_plan_blocked',{'pair':c['id'],'reason':str(e)})


def report(store):
    init_tables(store)
    status=store.get('forward','status',{})
    cohort_path=store.directory/'cohort.json'
    cohort=json.loads(cohort_path.read_text()) if cohort_path.exists() else {}
    with store.connect() as db:
        # One WAL read snapshot across sampling statistics and paper balances.
        # A live collector may commit another tick/trade between these queries.
        db.execute('BEGIN')
        ticks=db.execute('SELECT count(*),min(at),max(at),coalesce(sum(covered),0) FROM forward_ticks').fetchone()
        counts=[dict(r) for r in db.execute('SELECT status,reason,count(*) AS count FROM forward_observations GROUP BY status,reason')]
        by_pair=[json.loads(r[0]) for r in db.execute('SELECT body FROM forward_pair_stats')]
        latest=db.execute('SELECT max(tick) FROM forward_observations').fetchone()[0]
        rows=[json.loads(r[0]) for r in db.execute('SELECT body FROM forward_observations WHERE tick=?',(latest,))]
        positives=sum(r['positive'] for r in by_pair)
        shadow_positive=sum(r['shadow_positive'] for r in by_pair)
        bests=[r['best'] for r in by_pair if r['best']]
        best=max(bests,key=lambda x:dec(x['net_floor'])) if bests else None
        coverage=audit_coverage(db.execute('SELECT at,session,covered,body FROM forward_ticks ORDER BY seq'),store.get('forward','schedule',{}).get('interval',10))
        trades=store.trades(db=db);accounts=store.accounts(db=db)
    running=status.get('running',False) and time.time()-epoch(status.get('heartbeat_at',0))<30
    result={'schema':1,'origin':'live_public_forward_paper','as_of':utc(),'status':{**status,'responsive':running},
        'cohort_id':cohort.get('id'),'latest_tick':latest,'market_count':len(cohort.get('markets',{})),
        'relations':[{k:c.get(k) for k in ('id','a','b','threshold_a','threshold_b','family')} for c in cohort.get('pairs',[])],
        'paper_initial_capital':store.get('forward','schedule',{}).get('config',{}).get('paper_capital'),
        'valid_observations':sum(r['valid'] for r in by_pair),'pairs':len(cohort.get('pairs',[])),'independent_event_families':cohort.get('independent_event_families'),
        'ticks':ticks[0],'first_sample_at':utc(ticks[1]) if ticks[1] else None,'latest_sample_at':utc(ticks[2]) if ticks[2] else None,
        'wall_span_seconds':ticks[2]-ticks[1] if ticks[1] else 0,'observed_sampling_seconds':coverage['validated_seconds'],'legacy_connected_sampling_seconds':coverage['legacy_seconds'],
        'coverage_audit':coverage,
        'coverage_note':'Conservative replay of immutable ticks: both endpoints need a recent wall-clock stream message/PONG and the same connection/process session; long gaps excluded. Original credited seconds remain available separately; this is not executable quote coverage.',
        'counts':counts,'per_pair':by_pair,'positive_observations':positives,'sampled_positive_episodes':sum(r['episodes'] for r in by_pair),
        'episode_note':'Consecutive positive sample runs, not independent trades; sub-interval opportunities are unobserved.',
        'best_primary_quote':best,
        'sampling_interval_seconds':store.get('forward','schedule',{}).get('interval'),
        'shares_only_shadow_positive_observations':shadow_positive,'shadow_eligible_for_paper':False,
        'latest_rows':rows,'accounts':accounts,'trades':trades,
        'paper_trades':len(trades),'realized_pnl':str(sum((dec(t['realized_pnl']) for t in trades),dec(0))),
        'realized_pnl_by_scenario':{s:str(sum((dec(t['realized_pnl']) for t in trades if t['scenario']==s),dec(0))) for s in ('conservative','lenient')},
        'scenario_note':'Two independent hypothetical accounts; sums are not a single investable portfolio.',
        'unhedged_shares_by_scenario':{s:str(sum((dec(t['unhedged_shares']) for t in trades if t['scenario']==s),dec(0))) for s in ('conservative','lenient')},
        'last_error':store.get('forward','last_error'),'minimum_policy':'CLOB share minimum AND Gamma cash minimum; shares-only is sensitivity, not venue acceptance.',
        'stream':stream_status(json.loads((store.directory/'stream_status.json').read_text()),time.time()) if (store.directory/'stream_status.json').exists() else None}
    return result


def directory_bytes(directory):
    total=0
    for p in directory.rglob('*'):
        try:
            if p.is_file():
                total+=p.stat().st_size
        except FileNotFoundError:
            # SQLite WAL/SHM files can disappear during a concurrent checkpoint.
            continue
    return total


def run(store,cfg,hours=72,interval=10,paper=True):
    from .continuous import Collector
    from .__main__ import scan_lock
    if not all(math.isfinite(x) for x in (hours,interval)) or hours<=0 or interval<1:
        raise Blocked('positive_hours_and_interval_at_least_one_required')
    cohort_path=store.directory/'cohort.json'
    if not cohort_path.exists():
        raise Blocked('run_forward_prepare_first')
    cohort=json.loads(cohort_path.read_text())
    if digest({k:v for k,v in cohort.items() if k!='id'})[:20]!=cohort.get('id'):
        raise Blocked('cohort_integrity_changed')
    init_tables(store)
    with scan_lock(store):
        start=store.get('forward','schedule')
        if not start:
            start={'started_at':utc(),'end_epoch':time.time()+hours*3600,'hours':hours,'cohort_id':cohort['id'],
                   'interval':interval,'config':cfg,'paper_enabled':paper}
            store.put('forward','schedule',start)
        if start['cohort_id']!=cohort['id']:
            raise Blocked('cohort_changed_during_study')
        # Resume the frozen config and horizon, never move the end date forward silently.
        cfg=start['config'];interval=start['interval'];paper=start['paper_enabled']
        session=digest([os.getpid(),time.time()])[:20];previous=None
        store.put('control','forward_stop',False)
        http=Http(cfg,store);client=MarketClient(http,store,{**cfg,'book_transport':'rest'})
        markets={};constraints={};metadata_at=0;next_refresh=0;collector=None;metadata_id=None;last_refresh_attempt=0
        atomic_json(store.directory/'process.json',{'pid':os.getpid(),'session':session,'started_at':utc()})
        try:
            while time.time()<start['end_epoch'] and not store.get('control','forward_stop',False):
                now=time.time()
                if collector and collector.state.constraints_invalid:
                    next_refresh=min(next_refresh,last_refresh_attempt+30)
                if now>=next_refresh:
                    last_refresh_attempt=now
                    try:
                        updated=refresh(client,list(cohort['markets']))
                        tokens=list(dict.fromkeys(token(updated[c[k]],side) for c in cohort['pairs'] for k,side in [('a','no'),('b','yes')]))
                        if collector and set(tokens)!=set(collector.tokens):
                            raise Blocked('pinned_token_mapping_changed')
                        new_constraints,errors=client.books(tokens)
                        if set(new_constraints)!=set(tokens):
                            raise Blocked('incomplete_trading_constraints:'+dumps(errors))
                        markets=updated;constraints=new_constraints;metadata_at=time.time()
                        metadata_id=store.evidence('forward_metadata',{'at':utc(metadata_at),'markets':markets,'constraints':{k:v['snapshot_id'] for k,v in constraints.items()}})
                        if not collector:
                            collector=Collector(tokens,store.directory,cfg).start()
                        collector.constraints=constraints
                        collector.state.constraints_invalid=False
                        store.put('forward','metadata_error',None)
                    except Exception as e:
                        store.put('forward','metadata_error',{'at':utc(),'error':type(e).__name__+':'+str(e)[:220]})
                    next_refresh=time.time()+(300 if markets else 30)
                if time.time()>=start['end_epoch'] or store.get('control','forward_stop',False):
                    break
                if directory_bytes(store.directory)>cfg.get('forward_total_limit_bytes',1024*1024*1024):
                    raise Blocked('forward_total_storage_limit')
                now=time.time()
                if collector and collector.recover_if_stale(now):
                    store.event(session,'stream_watchdog_reconnect',{'at':utc(now),'last_stream_update':collector.status.get('updated_at')})
                records=collector.capture(constraints,now) if collector else {}
                stream=collector.snapshot_status(now) if collector else {'state':'waiting_metadata','error':store.get('forward','metadata_error')}
                if collector and collector.fatal:
                    raise Blocked(collector.fatal)
                current={'at':now,'session':session,'stream':stream}
                covered,_=coverage_interval(previous,current,interval)
                rows=evaluate(cohort,markets,records,now,cfg,metadata_at)
                if stream.get('state')=='heartbeat_stale':
                    for row in rows:
                        row.update(status='blocked',reason='stream_heartbeat_stale')
                for row in rows:
                    row['market_metadata_snapshot']=metadata_id
                save_tick(store,session,now,covered,rows,stream)
                previous=current
                store.put('forward','status',{'running':True,'heartbeat_at':utc(),'session':session,'pid':os.getpid(),
                    'end_at':utc(start['end_epoch']),'metadata_at':utc(metadata_at) if metadata_at else None,
                    'metadata_error':store.get('forward','metadata_error'),'stream_state':stream['state'],
                    'latest_counts':dict(Counter(r.get('reason',r['status']) for r in rows))})
                if paper and collector and not store.get('control','emergency_stop',False):
                    paper_cycle(store,client,collector,cohort,markets,rows,cfg,session)
                if collector:
                    for trade in store.trades():
                        p=trade['plan']
                        try:
                            a,b=markets[p['a']],markets[p['b']]
                            mark(store,trade,a,b,[records[token(a,'no')],records[token(b,'yes')]],time.time(),cfg)
                        except (Blocked,KeyError):
                            pass  # Existing mark retains its original timestamp; never report as current.
                # Reports aggregate daily-sized tables only on request; heartbeat is O(1).
                elapsed=time.time()-now
                time.sleep(max(.1,interval-elapsed))
        except KeyboardInterrupt:
            store.event(session,'operator_stop',{'at':utc()})
        except BaseException as e:
            store.put('forward','last_error',{'at':utc(),'error':type(e).__name__+':'+str(e)[:240]})
            raise
        finally:
            if collector:
                collector.stop()
            store.put('forward','status',{**store.get('forward','status',{}),'running':False,'stopped_at':utc()})
            atomic_json(store.directory/'report.json',report(store))
    return report(store)


def reconstruct(store,record_ref,tid):
    """Rebuild one immutable observed depth state from its archived full+delta tape."""
    from .stream import apply_event
    cache={};target=record_ref['seq'];session=record_ref['tape_session']
    import gzip
    for path in sorted((store.directory/'tape').glob('*-'+session+'.jsonl.gz')):
        with gzip.open(path,'rt') as f:
            try:
                for line in f:
                    row=json.loads(line)
                    if row['seq']>target:
                        break
                    if row['kind'] in ('subscription','gap'):
                        cache={}
                    elif row['kind']=='events':
                        for event in row['events']:
                            apply_event(cache,event)
                    if row['seq']==target:
                        if tid not in cache:
                            raise Blocked('tape_reference_has_no_full_book')
                        return cache[tid]
            except EOFError:
                # A running gzip writer may not have emitted the final trailer yet.
                pass
    raise Blocked('tape_reference_unavailable_or_truncated')


def inspect(store,pair,tick=None):
    init_tables(store)
    with store.connect() as db:
        row=db.execute('SELECT tick,body FROM forward_observations WHERE pair=? '+('AND tick=? ' if tick is not None else '')+'ORDER BY tick DESC LIMIT 1',
                       (pair,tick) if tick is not None else (pair,)).fetchone()
    if not row:
        raise Blocked('pair_observation_not_found')
    obs=json.loads(row['body']);cohort=json.loads((store.directory/'cohort.json').read_text())
    c=next(c for c in cohort['pairs'] if c['id']==pair);books={}
    for side,mkey,outcome in [('a','a','no'),('b','b','yes')]:
        evidence=obs.get('evidence',{});ref=evidence.get(side)
        if ref:
            tid=token(cohort['markets'][c[mkey]],outcome)
            constraints=store.get('book',evidence['constraints_'+side])
            raw=reconstruct(store,ref,tid)
            books[side]={'raw':{**{k:constraints['raw'][k] for k in ('min_order_size','tick_size','neg_risk') if k in constraints['raw']},**raw},
                        'tape_ref':ref,'constraints':constraints}
    return {'tick':row['tick'],'observation':obs,'relationship':c,'frozen_markets':{k:cohort['markets'][c[k]] for k in ('a','b')},
            'market_metadata_at_observation':store.get('forward_metadata',obs.get('market_metadata_snapshot','')),'books':books}


def replay_capture(path,cfg):
    """Offline recalculation at a saved observation clock, never a fresh quote."""
    capture=json.loads(Path(path).read_text());obs=capture['observation'];c=capture['relationship']
    markets={c[k]:capture['frozen_markets'][k] for k in ('a','b')}
    records={}
    for leg,outcome in [('a','no'),('b','yes')]:
        m=markets[c[leg]];book=capture['books'][leg]
        received=epoch(obs['evidence']['received_'+leg])
        records[token(m,outcome)]={'raw':book['raw'],'origin':'live','sent_at':received,'received_at':received,
                                  'request_latency_measured':False,'tape_ref':book['tape_ref']}
    at=epoch(obs['at'])
    rows=evaluate({'pairs':[c]},markets,records,at,cfg,at)
    row=rows[0]
    return {'label':'FROZEN REAL-DATA REPLAY; not a fresh or multi-day result',
            'saved_at':obs['at'],'status':row['status'],'reason':row.get('reason'),
            'matches_saved_status':row['status']==obs['status'] and row.get('reason')==obs.get('reason'),
            'best':row.get('best'),'shares_only_sensitivity':row.get('shares_only_sensitivity')}
