from __future__ import annotations
import json
import time
import uuid
from collections import Counter
from .util import Blocked,ROOT,dec,digest,utc,epoch,atomic_json
from .markets import MarketClient,token,tradable,rule_hash
from .audit import Reviewer,discover
from .logic import deterministic_review
from .scopes import revalidate
from .certificates import checked_market, recertify, stop_reason, verify_execution_market
from .pricing import Book,Fee,size_curve,quote
from .paper import make_plan,execute,mark,settle_demo,feasible_quote
from .history import verify
from .evidence import export
from . import ledger
from .demo import DemoClient,DEMO_NOW


def scan(store,http,cfg,*,demo=False,paper=False,diagnostic=False,force=False,defer_publication=False):
    run=('demo-v1-'+digest(cfg)[:12]) if demo else 'live-'+uuid.uuid4().hex[:12]
    if hasattr(store,'begin'):
        store.begin(run)
    attempt=ledger.begin(store,run,cfg)
    started=time.time();now=DEMO_NOW if demo else started
    client=DemoClient(store) if demo else MarketClient(http,store,cfg)
    reviewer=Reviewer(http,store,cfg,allow_live=not demo and not cfg.get("measurement_only"))
    store.put('status','scan',{'running':True,'run':run,'stage':'catalog','started_at':utc(),'mode':'demo' if demo else 'live'})
    store.event(run,'started',{'mode':'SYNTHETIC' if demo else 'LIVE','configuration':cfg})
    try:
        catalog=client.catalog(run,force=force)
        ledger.transition(store,attempt,run,'catalog_received',catalog_id=digest(catalog),count=len(catalog['markets']))
        eligible=[];excluded=Counter()
        for m in catalog['markets']:
            try:
                tradable(m,now)
                if dec(m.get('liquidityNum',m.get('liquidity',0)))<dec(cfg['min_liquidity']):
                    raise Blocked('below_liquidity_filter')
                if dec(m.get('volume24hr',0))<dec(cfg['min_volume_24h']):
                    raise Blocked('below_volume_filter')
                text=(m.get('question','')+' '+' '.join(e.get('title','') for e in m.get('events',[]))).lower()
                if cfg['topics'] and not any(t.lower() in text for t in cfg['topics']):
                    raise Blocked('outside_topic_filter')
                eligible.append(m)
            except Blocked as e:
                excluded[str(e)]+=1
        markets={str(m['id']):m for m in catalog['markets']}
        if demo or cfg.get('catalog_mode')!='sweep':
            store.put('run_markets',run,markets)
        broad=not demo and cfg.get('catalog_mode')=='sweep'
        candidates,coverage=discover(eligible,cfg,store if broad else None)
        store.event(run,'discovered',{'catalog_count':len(markets),'eligible':len(eligible),'candidates':len(candidates),**coverage})
        history=None if demo else store.get('history','btc-extra-window')
        if history:
            history={**history,'verified_local_raw':verify(store,history)}
            if history.get('verified_local_raw') and history.get('id'):
                store.put('history_record',history['id'],history)
        reviewed=[]
        for c in candidates:
            a,b=markets[c['a']],markets[c['b']]
            review=reviewer.review(a,b,now,history)
            item={**c,'id':digest([run,c['a'],c['b']])[:16],'question_a':a['question'],'question_b':b['question'],'review':review,
                  'status':review['status'],'origin':'synthetic' if demo else 'live'}
            reviewed.append(item)
            if broad:
                from .discovery import reviewed as save_review
                save_review(store,c,review)
        store.event(run,'reviewed',{'counts':dict(Counter(c['review']['status'] for c in reviewed)),
                     'population':digest([[c['id'],c['a'],c['b'],c['review']['status']] for c in reviewed]),
                     'ai':reviewer.status()})
        store.put('status','scan',{'running':True,'run':run,'stage':'orderbooks','candidates':len(reviewed)})
        proven=[c for c in reviewed if c['review']['status']=='proven']
        # Round-robin baseline coverage across daemon runs; always prioritize the
        # cross-market theorem cases. Persist rotation, including after restart.
        semantic=[c for c in proven if c['a']!=c['b']]
        baseline=[c for c in proven if c['a']==c['b']]
        rotation=store.get('rotation','baseline',0)%max(len(baseline),1)
        baseline=baseline[rotation:]+baseline[:rotation]
        semantic_rotation=store.get('rotation','semantic',0)%max(len(semantic),1)
        if broad:
            from .rotation import history, mark_requested, plan
            past=history(store)
            with store.connect() as db:
                groups={row[0] for row in db.execute('SELECT family FROM quoted_groups')}
            selected=plan(semantic,baseline,markets,cfg,past,time.time(),groups)
        else:
            semantic=semantic[semantic_rotation:]+semantic[:semantic_rotation]
            semantic_count=min(len(semantic),max(1,cfg['max_book_pairs']//2))
            baseline_count=min(len(baseline),cfg['max_book_pairs']-semantic_count)
            selected=semantic[:cfg['max_book_pairs']-baseline_count]+baseline[:baseline_count]
        baseline_count=sum(c['a']==c['b'] for c in selected)
        semantic_count=len(selected)-baseline_count
        store.put('rotation','baseline',rotation+baseline_count)
        store.put('rotation','semantic',semantic_rotation+semantic_count)
        checked={}
        quoted=0;book_errors={};profitable=[];records={}
        # Chunks keep processing time from aging a giant catalog-sized batch.
        for offset in range(0,len(selected),10):
            batch=selected[offset:offset+10]
            if not demo:
                ready=[]
                for c in batch:
                    try:
                        for k in ('a','b'):
                            mid=c[k]
                            if c['a']!=c['b']:
                                if mid not in checked or time.time()-epoch(checked[mid]['_fetched_at'])>cfg['catalog_ttl_seconds']:
                                    checked[mid]=checked_market(client,mid,expected=c['review']['rule_hash_'+k])
                                markets[mid]=checked[mid]
                            elif time.time()-epoch(markets[mid].get('_fetched_at',0))>cfg['catalog_ttl_seconds']:
                                markets[mid]=client.refresh(mid)
                            if rule_hash(markets[mid])!=c['review']['rule_hash_'+k]:
                                raise Blocked('rules_changed_before_quote')
                        a,b=markets[c['a']],markets[c['b']]
                        revalidate(c['review'],a,b)
                        c['review']=recertify(store,c['review'],a,b,time.time(),cfg)
                        ready.append(c)
                    except (Blocked,KeyError,TypeError,OSError) as e:
                        c.update(status='quote_blocked',quote_error='metadata_revalidation:'+str(e))
                        store.event(run,'quoted',{'candidate':c['id'],'status':c['status'],'reason':c['quote_error']})
                batch=ready
                if not batch:continue
            ids=[token(markets[c[k]],side) for c in batch for k,side in [('a','no'),('b','yes')]]
            batch_records,errors=client.books(ids);records.update(batch_records);book_errors.update(errors)
            if broad:
                mark_requested(store,batch,run)
            sample_now=client.clock if demo else time.time()
            for c in batch:
                a,b=markets[c['a']],markets[c['b']]
                try:
                    ra,rb=batch_records.get(token(a,'no')),batch_records.get(token(b,'yes'))
                    if not ra or not rb:
                        raise Blocked('orderbook_unavailable')
                    if broad and c['a']!=c['b']:
                        # Retain the actual REST constraint sources even when
                        # initial depth fails freshness or synchronization.
                        c['constraint_ids']=[r.get('constraints_source_snapshot',r.get('snapshot_id'))
                                             for r in (ra,rb)]
                    ba,bb=Book.parse(ra,a,'no'),Book.parse(rb,b,'yes')
                    c.update(decision_at=sample_now,decision_metadata=[store.evidence('market',m) for m in (a,b)],
                             decision_books=[ba.snapshot_id,bb.snapshot_id])
                    curve=size_curve(a,b,ba,bb,sample_now,cfg)
                    # Freeze the receipt time with the quoted book IDs. Later
                    # batches may replace these tokens in the shared cache.
                    c.update(status=curve['decision'],curve=curve,book_ids=[ba.snapshot_id,bb.snapshot_id],
                             quote_sample_received_at=max(ra['received_at'],rb['received_at']));quoted+=1
                    if curve['decision']=='positive_conditional_quote':
                        profitable.append(c)
                except Blocked as e:
                    c.update(status='quote_blocked',quote_error=str(e))
                store.event(run,'quoted',{'candidate':c['id'],'status':c['status'],'reason':c.get('quote_error'),
                                          'net_floor':c.get('curve',{}).get('best',{}).get('net_floor')})
        selected_ids={c['id'] for c in selected}
        for c in proven:
            if c['id'] not in selected_ids:
                c.update(status='deferred_by_book_budget',quote_error='not_sampled_in_this_round')
        trades=[];execution_errors=[]
        if paper and (not cfg.get('background') or store.get('control','watch',False)):
            choices=sorted(profitable,key=lambda c:dec(c['curve']['best']['net_floor']),reverse=True)
            is_diagnostic=False
            if not choices and diagnostic:
                choices=sorted([c for c in selected if c.get('curve')],key=lambda c:dec(c['curve']['best']['net_floor']),reverse=True)
                is_diagnostic=True
            trades,execution_errors=paper_choices(store,client,cfg,run,markets,choices,demo,is_diagnostic)
        # Revalue pre-existing holdings on every scan, including restarted runs.
        if not demo:
            missing_tokens=[]
            for t in store.trades():
                if t['status'].startswith('settled') or t['status']=='settlement_hold':
                    continue
                for key,side in [('a','no'),('b','yes')]:
                    m=markets.get(t['plan'][key])
                    if m and token(m,side) not in records:
                        missing_tokens.append(token(m,side))
            if missing_tokens:
                extra,errors=client.books(missing_tokens);records.update(extra);book_errors.update(errors)
            for t in store.trades():
                if t['status'].startswith('settled') or t['status']=='settlement_hold':
                    continue
                try:
                    a,b=markets[t['plan']['a']],markets[t['plan']['b']]
                    if rule_hash(a)!=t['plan']['rule_hash_a'] or rule_hash(b)!=t['plan']['rule_hash_b']:
                        raise Blocked('holding_rules_changed')
                    pair=[records[token(a,'no')],records[token(b,'yes')]]
                    mark(store,t,a,b,pair,time.time(),cfg)
                except (KeyError,Blocked) as e:
                    execution_errors.append('holding_mark_unavailable:'+str(e))
                    with store.connect() as db:
                        from .util import dumps
                        unknown={**t,'mark_value':None,'mark_pnl':None,'mark_at':None,'mark_error':str(e)}
                        unknown.pop('mark_input_id',None)
                        unknown.pop('mark_method',None)
                        db.execute('UPDATE trades SET body=? WHERE id=?',(dumps(unknown),t['id']))
        discovery=None
        if not demo and not broad:
            store.put('run_markets',run,markets)
        if broad:
            from .discovery import report as discovery_report
            discovery=discovery_report(store)
            coverage.update(first_quotes=sum(c.get('first_quote') is True for c in selected),
                            repeat_quotes=sum(c.get('first_quote') is False for c in selected),
                            first_groups=sum(bool(c.get('first_group')) for c in selected),
                            quoted_groups=len({c['family'] for c in selected if 'first_quote' in c
                                               and c.get('family','unclassified')!='unclassified'}),
                            control_quotes=baseline_count)
            touched={c[leg] for c in reviewed for leg in 'ab'}
            store.put('run_markets',run,{mid:markets[mid] for mid in touched})
        result={'id':run,'attempt':attempt,'mode':'SYNTHETIC_DEMO' if demo else 'LIVE_PUBLIC_DATA_PAPER_ONLY','started_at':utc(started),'finished_at':utc(),
                'logical_time':utc(client.clock) if demo else None,'duration_seconds':round(time.time()-started,3),
                'catalog_count':len(markets),'eligible_count':len(eligible),'excluded':dict(excluded),'coverage':coverage,
                'scope':catalog['scope'],'catalog_at':catalog['finished_at'],'whole_market_coverage':catalog['whole_market_coverage'],
                'catalog_errors':catalog['errors'],'discovery':discovery,'candidates':reviewed,'review_counts':dict(Counter(c['review']['status'] for c in reviewed)),
                'quote_attempts':len(selected),'valid_quotes':quoted,'positive_snapshot_quotes':len(profitable),
                'quote_reasons':dict(Counter(c.get('quote_error',c['status']) for c in reviewed)),
                'book_errors':book_errors,'last_book_success':store.get('connection','last_book_success'),
                'latest_valid_pair_at':utc(max(c['quote_sample_received_at'] for c in selected if c.get('curve'))) if quoted else None,
                'ai':reviewer.status(),'trades_this_run':[t['id'] for t in trades],'execution_errors':execution_errors,
                'live_orders_enabled':False,'config':cfg,
                'qualification':'Quotes are conditional on correct frozen rules and normal binary settlement. Paper fills are assumptions, never real trades.'}
        result['markets_id']=digest(store.get('run_markets',run))
        ledger.initial(store,result)
        store.event(run,'finished',{'valid_quotes':quoted,'positive_quotes':len(profitable),'paper_trades':len(trades)})
        if not defer_publication:
            ledger.publish(store,result)
        return result
    except Exception as e:
        store.event(run,'failed',{'error':str(e)[:300]})
        store.put('status','last_failure',{'at':utc(),'run':run,'error':str(e)[:300]})
        raise
    finally:
        store.put('status','scan',{'running':False,'run':run,'finished_at':utc()})


def latest(store, *, run_id=None):
    if run_id is None:
        pointer=store.get('latest','run')
        run_id=pointer['id'] if pointer else None
    r=store.get('run',run_id) if run_id is not None else None
    if not r:return r
    # Present withdrawn duplicate certificates without rewriting source evidence.
    markets=store.get('run_markets',r['id'],{})
    corrections=[]
    for c in r['candidates']:
        if c.get('review',{}).get('reason')!='identical_explicit_full_rules_and_resolution_parameters':continue
        a,b=markets.get(c['a']),markets.get(c['b'])
        if a is None or b is None:continue
        checked=deterministic_review(a,b,epoch(r['finished_at']))
        if checked['status']=='proven':continue
        corrections.append({'candidate_id':c['id'],'reason':checked['reason']})
        curve=c.pop('curve',None)
        if curve:
            r['valid_quotes']-=1
            r['positive_snapshot_quotes']-=int(curve['decision']=='positive_conditional_quote')
            reasons=r.get('quote_reasons',{})
            if reasons.get(curve['decision'],0)>0:
                reasons[curve['decision']]-=1
                reasons['saved_relation_proof_withdrawn']=reasons.get('saved_relation_proof_withdrawn',0)+1
        c.update(status='needs_review',review=checked,proof_withdrawn=True)
    if corrections:
        r['proof_corrections']={'withdrawn':corrections,'note':'Current proof recheck; original run and books are unchanged.'}
    return r


def paper_choices(store,client,cfg,run,markets,choices,demo=False,is_diagnostic=False):
    """At most one sequential paper plan. Pin each leg to its exact decision snapshot."""
    trades=[];execution_errors=[]
    for c in choices:
        if cfg.get('background') and not store.get('control','watch',False):
            break
        if store.get('control','emergency_stop',False):
            break
        a,b=markets[c['a']],markets[c['b']]
        try:
            if not demo:
                if c['a']==c['b']:
                    a=b=client.refresh(c['a'])
                else:
                    a,b=(checked_market(client,c[k]) for k in 'ab')
                if rule_hash(a)!=c['review']['rule_hash_a'] or rule_hash(b)!=c['review']['rule_hash_b']:
                    raise Blocked('rules_changed_before_plan')
            q=min(dec(c['curve']['best']['quantity']),dec(cfg['max_unhedged_shares']))
            decision=[]
            for ref,m,side in zip(c['book_ids'],(a,b),('no','yes')):
                raw=store.get('book',ref)
                if not raw or digest(raw)!=ref:
                    raise Blocked('missing_decision_evidence')
                decision.append(Book.parse({**raw,'snapshot_id':ref},m,side))
            ba,bb=decision
            decision_at=client.clock if demo else time.time()
            if demo:
                # Stable replay plan even when one scenario is already posted.
                nq=quote(a,b,ba,bb,q,decision_at,cfg)
                limits={'policy':'fixed_synthetic_plan'}
            else:
                nq,limits=feasible_quote(store,a,b,ba,bb,decision_at,cfg)
                q=nq['quantity']
            proof=recertify(store,c['review'],a,b,client.clock if demo else time.time(),cfg,public=not demo)
            plan=make_plan(run,c,proof,q,a,b,ba,bb,nq,cfg,is_diagnostic)
            plan.update(allocation=limits,decision_at=decision_at,config=cfg,code_id=ledger.code_version(),
                        constraint_ids=c.get('constraint_ids',[]))
            plan['metadata_snapshot_a']=store.evidence('market',a)
            plan['metadata_snapshot_b']=store.evidence('market',b)
            prior=store.get('plan',plan['id'])
            if prior:
                if prior.get('code_id')!=plan['code_id'] or digest(prior['quote'])!=digest(plan['quote']):
                    raise Blocked('incompatible_prior_plan')
                plan=prior
            else:
                ledger.save_plan(store,plan)
            store.event(run,'planned',{'plan_id':plan['id'],'candidate':c['id'],'diagnostic':is_diagnostic})
            # Observe a new first-leg book and then a later second-leg
            # book. Limits stay at the original decision snapshot.
            if not demo:
                verify_execution_market(store,client,a,plan,'a')
            first,_=client.books([token(a,'no')]);t1=client.clock if demo else time.time()
            first_stop=stop_reason(store,cfg)
            second={}
            try:
                if not demo:
                    time.sleep(cfg['execution_delay_seconds'])
                    verify_execution_market(store,client,b,plan,'b')
                second,_=client.books([token(b,'yes')])
                second_stop=stop_reason(store,cfg)
            except (Blocked, OSError, KeyError, TypeError) as exc:
                second_stop=str(exc)
            t2=client.clock if demo else time.time()
            if token(a,'no') not in first:
                raise Blocked('first_execution_book_missing')
            rb=second.get(token(b,'yes'),{})
            for scenario in ('conservative','lenient'):
                trade=execute(store,plan,scenario,a,b,first[token(a,'no')],rb,t1,t2,cfg,leg_errors=(first_stop,second_stop))
                trades.append(trade)
            marks,_=client.books([token(a,'no'),token(b,'yes')]);tm=client.clock if demo else time.time()
            for i,t in enumerate(trades):
                try:
                    trades[i]=mark(store,t,a,b,[marks[token(a,'no')],marks[token(b,'yes')]],tm,cfg)
                except (Blocked,KeyError) as e:
                    execution_errors.append('valuation:'+str(e))
            if demo:
                # Settle lenient only. Conservative remains open to show
                # bid valuation, paired floor and unequal fills separately.
                trades=[settle_demo(store,t,0,0) if t['scenario']=='lenient' else t for t in trades]
            break
        except (Blocked,KeyError) as e:
            execution_errors.append(c['id']+':'+str(e))
            if trades:
                break
    return trades,execution_errors
