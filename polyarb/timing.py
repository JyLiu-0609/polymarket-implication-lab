"""Read-only timing and reserve sensitivity. Results never feed the paper engine."""
from __future__ import annotations

from collections import Counter
import time
import math

from .breadth import refresh_population
from .http import Http
from .logic import deterministic_review
from .markets import MarketClient, rule_hash, token, tradable
from .pricing import Book, size_curve
from .store import Store
from .util import Blocked, dec, digest, epoch, utc


def cash_requirement(markets,books,common,required,step,cfg):
    """Necessary size conditions on archived REST asks only. Never establish a price."""
    from decimal import ROUND_CEILING
    from .pricing import Fee, sweep
    legs=[]
    limits=[]
    first=required
    for key,book in zip('ab',books):
        size=cash=dec(0)
        crossed=None
        for price,visible in book.asks:
            if size==common:
                break
            take=min(common-size,(visible//step)*step)
            if crossed is None and cash+take*price>=book.minimum_cash:
                units=((book.minimum_cash-cash)/(price*step)).to_integral_value(rounding=ROUND_CEILING)
                crossed=size+units*step
                first=max(first,crossed)
            size+=take
            cash+=take*price
        if size!=common:
            raise Blocked('invalid_common_depth')
        if crossed is None:
            limits.append(key)
        legs.append(dict(available=str(cash),minimum=str(book.minimum_cash)))
    report=dict(common=str(common),legs=legs,limits=limits,first=None,minimum_capital=None,budget_fit=None)
    if limits or first>common:
        return report
    report['first']=str(first)
    # No assumptions about missing historical policy. Fees and reserve count
    # against capital but cannot raise the order notional above its cash minimum.
    try:
        budget,fixed,buffer=[dec(cfg[k]) for k in ('budget_per_trade','fixed_cost','buffer_per_pair')]
        if min(budget,fixed,buffer)<0:
            return report
        capital=fixed+buffer*first
        for m,book in zip(markets,books):
            fill=sweep(book,first,Fee.market(m),step=step)
            capital+=fill['notional']+fill['fees']
        report.update(minimum_capital=str(capital),budget_fit=capital<=budget)
    except (Blocked,KeyError,TypeError,ArithmeticError,AttributeError):
        pass
    return report


def rest_capacity(store,candidate,markets,cfg):
    """Check the original REST asks only. These are not necessarily decision books."""
    from .pricing import available_depth
    from decimal import ROUND_CEILING
    try:
        refs=candidate['constraint_ids']
        if not isinstance(refs,list) or len(refs)!=2 or not all(isinstance(k,str) for k in refs):
            return None
        step,cap=dec(cfg['quantity_step']),dec(cfg['max_shares'])
        if min(step,cap)<=0:
            return None
        books=[]
        for name,side,key in zip('ab',('no','yes'),refs):
            m=markets[candidate[name]]
            r=store.get('book',key)
            if (str(m['id'])!=candidate[name] or rule_hash(m)!=candidate['rule_hash_'+name]
                    or not r or digest(r)!=key or r['origin']!='live'
                    or r['method'] not in ('POST /books','GET /book')
                    or not isinstance(r['raw']['asks'],list)):
                return None
            books.append(Book.parse(r,m,side))
        depth=[available_depth(b,step) for b in books]
        mins=[b.minimum_shares for b in books]
        needed=(max(mins)/step).to_integral_value(rounding=ROUND_CEILING)*step
        limits=[k for k,x in zip(('a','b','share_cap'),[*depth,cap]) if x<needed]
        common=min(*depth,(cap//step)*step)
        cash=cash_requirement([markets[candidate[k]] for k in 'ab'],books,common,needed,step,cfg)
        return dict(depth=list(map(str,depth)),minimum=list(map(str,mins)),required=str(needed),cash=cash,
                    cap=str(cap),step=str(step),limits=limits)
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError):
        return None


def gaps(store,candidate,markets=None,cfg=None):
    """Describe the original REST pair. Never infer later decision or trade times."""
    refs=candidate.get('constraint_ids') or []
    if not isinstance(refs,list) or len(refs)!=2 or not all(isinstance(x,str) for x in refs):
        return None
    records=[store.get('book',ref) for ref in refs]
    if not all(isinstance(r,dict) for r in records) or [digest(r) for r in records]!=refs:
        return None
    try:
        sent=[r['sent_at'] for r in records]
        received=[r['received_at'] for r in records]
        exchange=[epoch(r['raw']['timestamp']) for r in records]
        if (not all(type(x) in (float,int) and math.isfinite(x) for x in sent+received)
                or any(isinstance(r['raw']['timestamp'],bool) for r in records)
                or any(t<s or e-t>2 for s,t,e in zip(sent,received,exchange))):
            return None
        exchange_gap=abs(exchange[0]-exchange[1])
        arrival_gap=abs(received[0]-received[1])
        measured=all(r.get('request_latency_measured',True) is True for r in records)
        durations=[t-s for t,s in zip(received,sent)]
        result=dict(exchange=round(exchange_gap,6),arrival=round(arrival_gap,6),
                    request=round(max(durations),6) if measured else None)
        if markets is None or cfg is None:
            return result
        versions=[]
        for r,key,side in zip(records,'ab',('no','yes')):
            if r.get('origin')!='live' or r.get('method') not in ('POST /books','GET /book'):
                return None
            m=markets[candidate[key]]
            actual=rule_hash(m)
            if str(m.get('id'))!=candidate[key]:
                return None
            field='rule_hash_'+key
            review=candidate.get('review',{})
            if (not isinstance(review,dict) or key in review and review[key]!=candidate[key]
                    or field in candidate and candidate[field]!=actual
                    or field in review and review[field]!=actual
                    or candidate.get('quote_error') and field not in candidate and field not in review):
                return None
            versions.append(actual)
            Book.parse(r,m,side)
        if 'queue_key' in candidate and digest([candidate['a'],candidate['b'],*versions])!=candidate['queue_key']:
            return None
        ttl,skew=cfg['max_book_age_seconds'],cfg['max_book_skew_seconds']
        if not all(type(x) in (int,float) and math.isfinite(x) and x>=0 for x in (ttl,skew)):
            return None
        limit=cfg.get('max_request_latency_seconds')
        if type(limit) not in (int,float) or not math.isfinite(limit) or limit<0:
            limit=None
        # Compare raw clocks. Never infer two independent slow requests from a shared batch.
        slow=[leg for leg,d in zip('ab',durations) if d>limit] if measured and limit is not None else None
        old=[leg for leg,s,e in zip('ab',sent,exchange) if s-e>ttl]
        at_send=max(t-e for t,e in zip(sent,exchange))
        at_receipt=max(t-min(s,e) for s,t,e in zip(sent,received,exchange))
        at_pair=max(received)-min(exchange+sent)
        if at_send>ttl:
            stage='before_request'
        elif at_receipt>ttl:
            stage='during_request'
        elif at_pair>ttl:
            stage='waiting_for_pair'
        else:
            stage='within_at_pair'
        skew_sources={(True,True):'both',(True,False):'exchange_only',
                      (False,True):'receipt_only',(False,False):'neither'}
        return dict(**result,age_stage=stage,stale_before_send=old,slow_legs=slow,latency_limit=limit,
                    request_durations=durations if measured else None,
                    skew_source=skew_sources[exchange_gap>skew,arrival_gap>skew],
                    same_response=all(r['method']=='POST /books' for r in records)
                        and sent[0]==sent[1] and received[0]==received[1],
                    max_exchange_age_at_send=at_send,max_age_at_receipt=at_receipt,max_age_at_pair=at_pair,
                    age_limit=ttl,skew_limit=skew)
    except (Blocked,KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return None


def evaluate(a,b,ra,rb,cfg,at=None):
    """Keep original exchange, arrival and request times under every hypothesis."""
    ba,bb=Book.parse(ra,a,'no'),Book.parse(rb,b,'yes')
    now=at if at is not None else max(ba.received,bb.received)
    same=(ra.get('method')==rb.get('method')=='POST /books' and
          ba.sent==bb.sent and ba.received==bb.received)
    row=dict(a=str(a['id']),b=str(b['id']),at=utc(now),same_response=same,
             exchange_gap=round(abs(ba.exchange-bb.exchange),6),
             arrival_gap=round(abs(ba.received-bb.received),6),
             max_request=round(max(ba.received-ba.sent,bb.received-bb.sent),6),
             oldest=round(now-min(ba.exchange,bb.exchange),6),
             asks=digest([ba.asks,bb.asks]),refs=[digest(ra),digest(rb)])
    for label,limit in [('strict',cfg['max_book_skew_seconds']),('s5',5),('s10',10)]:
        # Do not widen the RECEIPT gap, freshness, latency or trading tests.
        skew=cfg['max_book_skew_seconds'] if abs(ba.received-bb.received)>cfg['max_book_skew_seconds'] else limit
        try:
            curve=size_curve(a,b,ba,bb,now,{**cfg,'max_book_skew_seconds':skew})
            row[label]=curve['decision']
            if label=='strict':
                q=curve['best']
                row.update(quantity=q['quantity'],spend=q['spend'],reserve=q['buffer'],net=q['net_floor'])
                # Fix the evaluated sizes so varying the reserve alone is interpretable.
                for name,factor in [('without',0),('half','0.5')]:
                    row[name]=max(r['quantity']-r['spend']-dec(factor)*r['buffer']
                                  for r in curve['rows'])>=dec(cfg['min_net_profit'])
        except Blocked as e:
            row[label]=str(e)
    return row


def priced(row,k='strict'):
    return row[k] in ('no_positive_size','positive_conditional_quote')


def compare_recovery(store,c,markets,cfg):
    """Compare the original REST asks with a later, independently priceable capture."""
    from .follow import admit, observe
    now=epoch(c['stream_checked_at'])
    pair,sources=admit(c,markets,store,now,cfg)
    refs=c['book_ids']
    if len(refs)!=2:
        raise Blocked('missing_stream_pair')
    books=[store.get('book',ref) for ref in refs]
    if any(not r or digest(r)!=ref or r.get('origin')!='live' or not r.get('tape_ref')
           for r,ref in zip(books,refs)):
        raise Blocked('missing_or_invalid_stream_record')
    if [r['constraints_source_snapshot'] for r in books]!=c['constraint_ids']:
        raise Blocked('different_constraint_sources')
    records={r['raw']['asset_id']:r for r in books}
    check=observe(pair,records,now,cfg,sources=sources)
    if not check.get('best'):
        raise Blocked(check['status'])
    before=[];after=[]
    for m,side in zip(pair[1:3],('no','yes')):
        tid=token(m,side)
        before.append(Book.parse(sources[tid],m,side))
        after.append(Book.parse(records[tid],m,side))
    received=max(b.received for b in before)
    if min(b.received for b in after)<received or now<received or not all(b.asks for b in before):
        raise Blocked('no_comparable_earlier_asks')
    def top(books):
        return [list(b.asks[0]) for b in books]
    return dict(a=c['a'],b=c['b'],delay=round(now-received,3),
                gap_after=round(abs(after[0].exchange-after[1].exchange),3),
                before=top(before),after=top(after),
                same_prices=all(x.asks[0][0]==y.asks[0][0] for x,y in zip(before,after)),
                same_top=top(before)==top(after),
                same_depth=all(x.asks==y.asks for x,y in zip(before,after)))


def totals(rows):
    result=dict(pairs=len(rows),strict_reasons=dict(Counter(r['strict'] for r in rows)),
                same_response=sum(r['same_response'] for r in rows),
                async_same_response=sum(r['strict']=='asynchronous_books' and r['same_response'] for r in rows),
                without_reserve=sum(bool(r.get('without')) for r in rows),
                half_reserve=sum(bool(r.get('half')) for r in rows))
    for k in ('strict','s5','s10'):
        result[k]=dict(priced=sum(priced(r,k) for r in rows),
                       positive=sum(r[k]=='positive_conditional_quote' for r in rows))
    return result


def saved(store,limit=8):
    if not 1<=limit<=50:
        raise Blocked('timing_rounds_1_to_50')
    data=[];skipped=Counter()
    matched=[];unmatched=Counter()
    for entry in store.all('scout_round',limit):
        run=store.get('run',entry['id'])
        markets=store.get('run_markets',entry['id'])
        if not run or not markets:
            skipped['expired_run']+=1
            continue
        for c in run['candidates']:
            if c['a']==c['b'] or 'first_quote' not in c or c['review']['status']!='proven':
                continue
            try:
                refs=c.get('constraint_ids') or []
                if len(refs)!=2:
                    raise Blocked('no_original_rest_pair')
                a,b=[markets[c[k]] for k in 'ab']
                ra,rb=[store.get('book',ref) for ref in refs]
                if (not ra or not rb or [digest(ra),digest(rb)]!=refs
                        or any(r['origin']!='live' for r in (ra,rb))):
                    raise Blocked('missing_or_invalid_book_record')
                if any(rule_hash(m)!=c['review']['rule_hash_'+k] for k,m in zip('ab',(a,b))):
                    raise Blocked('different_rule_version')
                row=evaluate(a,b,ra,rb,run['config'])
                original=c.get('initial_quote',c)
                row.update(run=entry['id'],recorded=original.get('quote_error') or original['status'],
                           recovered='initial_quote' in c and bool(c.get('curve')))
                data.append(row)
                if row['recovered'] and row['recorded'] in ('stale_book','asynchronous_books'):
                    try:
                        match=compare_recovery(store,c,markets,run['config'])
                        matched.append(dict(match,reason=row['recorded'],gap_before=row['exchange_gap']))
                    except (Blocked,KeyError,ValueError,TypeError) as exc:
                        unmatched[str(exc)]+=1
            except (KeyError,ValueError) as exc:
                skipped[str(exc)]+=1
    changes={}
    for reason in ('stale_book','asynchronous_books'):
        sample=[r for r in matched if r['reason']==reason]
        changes[reason]=dict(compared=len(sample),**{
            k:sum(r[k] for r in sample) for k in ('same_prices','same_top','same_depth')})
    return dict(rows=data,skipped=dict(skipped),totals=totals(data),
                recovered_asks=dict(groups=changes,skipped=dict(unmatched),
                    examples=[r for r in matched if r['reason']=='asynchronous_books'][:3]),
                rounds=len({r['run'] for r in data}),
                started=min((r['at'] for r in data),default=None),
                ended=max((r['at'] for r in data),default=None),
                at_receipt_differs=sum(r['strict']!=r['recorded'] for r in data),
                recovered=dict(Counter(r['recorded'] for r in data if r['recovered'])))


def resample(store,cfg,sample):
    """Two batch reads, separated by a delay. Unchanged depth can also reflect a cached response."""
    if store.get('control','emergency_stop') or store.get('control','watch'):
        raise Blocked('timing_requires_idle_worker_and_no_emergency_stop')
    started=time.time()
    chosen={};seen=Counter()
    for r in sample['rows']:
        k=(r['a'],r['b'])
        label=r['strict']
        if k in chosen or seen[label]>=40 or (not priced(r) and label not in ('asynchronous_books','stale_book')):
            continue
        chosen[k]=r
        seen[label]+=1
    if not chosen:
        raise Blocked('no_timing_sample')
    fresh,stats=refresh_population([dict(id=i) for i in sorted({x for pair in chosen for x in pair})],cfg)
    markets={str(m['id']):m for m in fresh}
    ready=[];skips=Counter()
    now=time.time()
    for i,j in chosen:
        try:
            a,b=markets[i],markets[j]
            tradable(a,now);tradable(b,now)
            if deterministic_review(a,b,now)['status']!='proven':
                raise Blocked('no_current_proof')
            ready.append((i,j))
        except (KeyError,ValueError) as e:
            skips['missing_market' if isinstance(e,KeyError) else str(e)]+=1
    evidence=Store(store.directory/'timing')
    client=MarketClient(Http(cfg),evidence,dict(cfg,book_transport='rest'))
    rules=evidence.evidence('timing_rules',markets)
    first=[];second=[];matches=[];errors=Counter()
    for start in range(0,len(ready),10):
        group=ready[start:start+10]
        ids={k:[token(markets[k[0]],'no'),token(markets[k[1]],'yes')] for k in group}
        snapshots=[]
        for _ in range(2):
            if store.get('control','emergency_stop') or store.get('control','watch'):
                raise Blocked('timing_probe_stopped')
            books,issues=client.books([t for pair in ids.values() for t in pair])
            errors.update(issues.values())
            snapshots.append((books,time.time()))
            if len(snapshots)==1:
                time.sleep(1)
        for k in group:
            try:
                rows=[]
                for books,at in snapshots:
                    a,b=(markets[i] for i in k)
                    ra,rb=(books[t] for t in ids[k])
                    row=evaluate(a,b,ra,rb,cfg,at)
                    row['refs']=[ra['snapshot_id'],rb['snapshot_id']]
                    rows.append(row)
                first.append(rows[0]);second.append(rows[1])
                matches.append(dict(a=k[0],b=k[1],previous=chosen[k]['strict'],first=rows[0],second=rows[1]))
            except (KeyError,ValueError) as e:
                skips['missing_book' if isinstance(e,KeyError) else str(e)]+=1
    result=dict(started=utc(started),ended=utc(),scope='diagnostic_only',selected=len(chosen),
                refresh=stats,rules=rules,skipped=dict(skips),errors=dict(errors),
                first=totals(first),second=totals(second),matches=matches)
    return analyze(evidence,result)


def analyze(evidence,result):
    matches=result['matches']
    for match in matches:
        times=[]
        for capture in (match['first'],match['second']):
            a,b=[evidence.get('book',ref) for ref in capture['refs']]
            if not a or not b or [digest(a),digest(b)]!=capture['refs']:
                raise Blocked('timing_evidence_mismatch')
            times.append([epoch(r['raw']['timestamp']) for r in (a,b)])
        match['unchanged_timestamps']=times[0]==times[1]
        match['both_advanced']=all(x<y for x,y in zip(*times))
    for reason in ('asynchronous_books','stale_book'):
        blocked=[r for r in matches if r['first']['strict']==reason]
        result[reason]=dict(first_blocked=len(blocked),
                            same_depth=sum(r['first']['asks']==r['second']['asks'] for r in blocked),
                            same_depth_and_timestamps=sum(r['first']['asks']==r['second']['asks']
                                                          and r['unchanged_timestamps'] for r in blocked),
                            both_advanced=sum(r['both_advanced'] for r in blocked),
                            strict_recovery=sum(priced(r['second']) for r in blocked))
    return result


def diagnostic(store,cfg,limit,probe=False):
    data=saved(store,limit)
    summary={k:v for k,v in data.items() if k!='rows'}
    if probe:
        capture=resample(store,cfg,data)
        summary['probe']={k:v for k,v in capture.items() if k!='matches'}
        summary['evidence']=store.evidence('timing_probe',dict(history=data,capture=capture,config=cfg))
        store.put('timing','latest',summary)
    return summary
