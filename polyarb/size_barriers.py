"""Explain the first synchronized block, without changing the trading gates."""
from decimal import ROUND_CEILING

from .markets import rule_hash, tradable
from .observation_window import require
from .pricing import Book, Fee, ZERO, available_depth, fresh, size_curve, sweep
from .util import Blocked, dec, digest, epoch


def explain(books,fees,cfg):
    """Minimum legal common order under both recorded cash and share constraints."""
    step,limit,budget,reserve,fixed=(dec(cfg[k]) for k in
        ('quantity_step','max_shares','budget_per_trade','buffer_per_pair','fixed_cost'))
    require(len(books)==len(fees)==2 and min(step,limit,budget)>0 and min(reserve,fixed)>=0,
            'unknown_size_policy')
    depth=[available_depth(b,step) for b in books]
    cap=min(*depth,(limit//step)*step)
    minimum=max(b.minimum_shares for b in books)
    cash=[b.minimum_cash for b in books]
    top=[b.asks[0][0] if b.asks else None for b in books]
    info=dict(depth=depth,quantity_cap=cap,max_shares=limit,budget=budget,minimum_shares=minimum,
              minimum_cash=cash,ask_sum=sum(top) if None not in top else None,
              min_order=None,capital=None)
    if None in top:
        return dict(info,cause='empty')
    if not cap:
        return dict(info,cause='dust')
    if cap<minimum:
        return dict(info,cause='shares')

    def costs(q):
        # Pure notional read. This permits measuring a shortfall, never a fill.
        values=[]
        for b in books:
            total=ZERO
            remaining=q
            for p,qty in b.asks:
                take=min(remaining,(qty//step)*step)
                total+=p*take
                remaining-=take
                if not remaining:
                    break
            require(not remaining,'unverified_depth')
            values.append(total)
        return values

    at_cap=costs(cap)
    info.update(cash_at_cap=at_cap,shortfall=[max(ZERO,m-n) for m,n in zip(cash,at_cap)])
    if any(info['shortfall']):
        return dict(info,cause='cash')
    lo=(minimum/step).to_integral_value(rounding=ROUND_CEILING)
    hi=cap//step
    while lo<hi:
        mid=(lo+hi)//2
        if any(v<m for v,m in zip(costs(mid*step),cash)):
            lo=mid+1
        else:
            hi=mid
    q=lo*step
    legs=[sweep(b,q,fee,step=step) for b,fee in zip(books,fees)]
    capital=sum(x['notional']+x['fees'] for x in legs)+q*reserve+fixed
    info.update(min_order=q,capital=capital)
    return dict(info,cause='budget' if capital>budget else 'feasible')


def diagnose(legs,review,sources,states,row,at,cfg):
    """Bound only the stored rejection arithmetic, never a proof or current price."""
    require(row['synchronized'] is True and len(legs)==len(states)==len(sources)==2,'missing_size_receipt')
    books=[]
    for leg,side,m,rec,(depth,(ex,rx)),ref in zip('ab',('no','yes'),legs,sources,states,row['constraints'],strict=True):
        require(rule_hash(m)==review['rule_hash_'+leg] and review[leg]==m['id'],'wrong_market_version')
        require(digest(rec)==ref and rec['origin']=='live' and rec['raw']['market']==m['conditionId']
                and depth['market']==m['conditionId'],'changed_book_source')
        require(0<=rec['received_at']-rec['sent_at']<=cfg['max_request_latency_seconds']
                and all(0<=at-t<=cfg['catalog_ttl_seconds'] for t in
                        (epoch(m['_fetched_at']),rec['received_at'])),'missing_fresh_metadata')
        tradable(m,at)
        rest=Book.parse(rec,m,side)
        raw={**{k:rec['raw'][k] for k in ('min_order_size','neg_risk','tick_size') if k in rec['raw']},**depth}
        require(all(raw.get(k)==rec['raw'].get(k) for k in ('min_order_size','neg_risk','tick_size')),
                'changed_book_constraints')
        b=Book.parse(dict(raw=raw,origin='live',request_latency_measured=False,sent_at=rx,received_at=rx),m,side)
        require(b.token_id==rest.token_id and b.exchange==ex,'wrong_depth_clock')
        books.append(b)
    fresh(books,at,cfg)
    # Older rows store only the two frame references. Rebuild both clocks above.
    if {'age_a','age_b','skew'}.intersection(row):
        require(row['age_a']==at-books[0].exchange and row['age_b']==at-books[1].exchange
                and row['skew']==abs(books[0].exchange-books[1].exchange),'changed_depth_clock')
    require(row['status']=='empty_ask_book' or row['status'].startswith('no_feasible_size:'),
            'other_blocker')
    info=explain(books,[Fee.market(m) for m in legs],cfg)
    require(info['cause']!='feasible','size_now_feasible')
    try:
        size_curve(*legs,*books,at,cfg)
    except Blocked as exc:
        require(str(exc)==row['status'],'wrong_size_block')
        return dict(info,clock='recorded' if 'age_a' in row else 'from_frames',state='arithmetic_matched',policy='both_share_and_cash',original=row['status'])
    raise Blocked('unreproduced_size_block')


def breakdown(report,ticks,pairs,saved,trace,depths,cfg):
    results=[]
    for e in report.get('entries',[]):
        cid=e['id']
        if cid not in pairs or (e.get('diagnosis') or {}).get('stage')!='synchronized_unpriced':
            continue
        n=e['diagnosis']['synchronized_ticks'][0]
        tick=ticks[n-1]
        row=next(x for x in tick['rows'] if x['id']==cid)
        try:
            keys=[(tick['stream']['connection_session'],x['file'],x['tape_session'],x['seq'],tid)
                  for tid,x in zip(pairs[cid],row['refs'],strict=True)]
            info=diagnose(*saved[cid],[(depths[k],trace[k]) for k in keys],row,tick['at'],cfg)
        except (KeyError,TypeError,ValueError,ArithmeticError,IndexError,AttributeError):
            info=dict(state='unknown')
        results.append(dict(id=cid,tick=n,**info))
    return results
