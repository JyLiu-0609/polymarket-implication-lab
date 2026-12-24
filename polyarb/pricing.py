from __future__ import annotations
from dataclasses import dataclass
import math
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from .util import Blocked, dec, epoch, digest
from .markets import token, tradable
from .logic import payoff

ZERO=Decimal(0)
STEP=Decimal('.01')

@dataclass(frozen=True)
class Fee:
    rate: Decimal
    source: str
    @classmethod
    def market(cls,m):
        if m.get('feesEnabled') is False:
            return cls(ZERO,'Gamma feesEnabled=false')
        f=m.get('feeSchedule') or {}
        if m.get('feesEnabled') is not True or f.get('exponent')!=1 or f.get('takerOnly') is not True or 'rate' not in f:
            raise Blocked('unknown_or_unsupported_fee_schedule')
        rate=dec(f['rate'])
        if not 0<=rate<=1:
            raise Blocked('invalid_fee_rate')
        return cls(rate,'Gamma feeSchedule; exponent=1; takerOnly=true')
    def amount(self,q,p):
        # Conservative level-level ceiling, not a promise of exchange fill-level
        # fee rounding. No maker rebates or token-denominated fee assumptions.
        return (q*self.rate*p*(1-p)).quantize(Decimal('.0001'),rounding=ROUND_CEILING)

@dataclass(frozen=True)
class Book:
    token_id: str
    asks: tuple
    bids: tuple
    sent: float
    received: float
    exchange: float
    minimum_shares: Decimal
    minimum_cash: Decimal
    tick: Decimal
    snapshot_id: str
    origin: str
    request_latency_measured: bool = True

    @classmethod
    def parse(cls,record,m,side):
        raw=record['raw'];tid=token(m,side)
        if str(raw.get('asset_id'))!=tid:
            raise Blocked('token_id_mismatch')
        if raw.get('market') and raw['market']!=m.get('conditionId'):
            raise Blocked('condition_id_mismatch')
        tick=dec(raw.get('tick_size'))
        if not 0<tick<1:
            raise Blocked('invalid_tick_size')
        def levels(key,reverse):
            levels=[]
            for r in raw.get(key,[]):
                p,q=dec(r['price']),dec(r['size'])
                if not 0<p<1 or q<=0 or p%tick!=0:
                    raise Blocked('invalid_book_level_or_price_precision')
                levels.append((p,q))
            return tuple(sorted(levels,reverse=reverse))
        minimum=dec(raw.get('min_order_size'))
        # Official place-orders docs define CLOB minimum in shares; market-details
        # defines Gamma minimum as cash. Keep both until acceptance is resolved.
        cash=dec(m.get('orderMinSize'))
        if minimum<=0 or cash<=0:
            raise Blocked('unknown_or_invalid_minimum_order')
        return cls(tid,levels('asks',False),levels('bids',True),record['sent_at'],record['received_at'],epoch(raw.get('timestamp')),
                   minimum,cash,tick,record.get('snapshot_id') or digest(record),record['origin'],record.get('request_latency_measured',True))


def fresh(books,now,cfg):
    if not math.isfinite(now):
        raise Blocked('invalid_decision_timestamp')
    if len({b.origin for b in books})!=1:
        raise Blocked('mixed_data_origins')
    for b in books:
        if not all(math.isfinite(t) for t in (b.sent,b.received,b.exchange)) or b.received<b.sent:
            raise Blocked('invalid_book_timestamps')
        # Request and receipt are in the decision's local clock domain. Only the
        # exchange clock has the existing skew allowance, anchored to receipt.
        if b.received>now:
            raise Blocked('book_received_after_decision')
        if b.request_latency_measured and b.received-b.sent>cfg['max_request_latency_seconds']:
            raise Blocked('request_latency_exceeded')
        if any(now-t>cfg['max_book_age_seconds'] for t in (b.sent,b.received,b.exchange)):
            raise Blocked('stale_book')
        if b.exchange-b.received>2:
            raise Blocked('future_book_timestamp_or_clock_skew')
    for field in ('exchange','received'):
        stamps=[getattr(b,field) for b in books]
        if max(stamps)-min(stamps)>cfg['max_book_skew_seconds']:
            raise Blocked('asynchronous_books')


def sweep(book,q,fee,*,side='buy',fraction=Decimal(1),limit=None,partial=False,step=STEP,submitted=False):
    q=dec(q);step=dec(step)
    if q<=0 or q%step:
        raise Blocked('invalid_share_precision_or_quantity')
    if side=='buy' and q<book.minimum_shares:
        raise Blocked('below_minimum_shares')
    levels=book.asks if side=='buy' else book.bids
    fills=[];remaining=q;cost=ZERO;fees=ZERO
    for p,size in levels:
        if limit is not None and ((side=='buy' and p>limit) or (side=='sell' and p<limit)):
            break
        available=(size*fraction/step).to_integral_value(rounding=ROUND_FLOOR)*step
        take=min(remaining,available)
        if take<=0:
            continue
        charge=fee.amount(take,p)
        fills.append({'price':str(p),'shares':str(take),'fee':str(charge)})
        cost+=p*take;fees+=charge;remaining-=take
        if not remaining:
            break
    filled=q-remaining
    if remaining and not partial:
        raise Blocked('insufficient_ask_depth' if side=='buy' else 'insufficient_bid_depth')
    # Once a valid order has been submitted, do not erase a sub-minimum fill.
    if side=='buy' and not submitted and filled>0 and (filled<book.minimum_shares or cost<book.minimum_cash):
        if partial:
            return {'filled':ZERO,'unfilled':q,'notional':ZERO,'fees':ZERO,'fills':[],'vwap':None}
        raise Blocked('below_minimum_cash')
    return {'filled':filled,'unfilled':remaining,'notional':cost,'fees':fees,'fills':fills,'vwap':cost/filled if filled else None}


def available_depth(book, step):
    return sum(((size // step) * step for _, size in book.asks), ZERO)


def fee_sensitivity(fill,fee):
    # Public precision is documented. Per-level rounding and half-up ties
    # here are explicit research assumptions. Actual match partitions are unknown.
    total=ZERO
    for level in fill['fills']:
        p=dec(level['price'])
        raw=dec(level['shares'])*fee.rate*p*(1-p)
        if raw>=Decimal('.00001'):
            total+=raw.quantize(Decimal('.00001'),rounding=ROUND_HALF_UP)
    return total


def conditions(m,book,fee,step,now):
    return dict(version='level-ceil-4-v1',as_of=now,metadata_at=m.get('_fetched_at'),
                effective_from=None,exchange_at=book.exchange,received_at=book.received,
                source=fee.source,rate=fee.rate,market=m['id'],minimum_cash=book.minimum_cash,
                minimum_shares=book.minimum_shares,tick=book.tick,assumed_share_step=step,
                venue_acceptance='unknown',snapshot_id=book.snapshot_id)


def quote(a,b,ba,bb,q,now,cfg):
    tradable(a,now);tradable(b,now);fresh((ba,bb),now,cfg)
    fa,fb=Fee.market(a),Fee.market(b)
    q=dec(q);step=dec(cfg['quantity_step'])
    x=sweep(ba,q,fa,step=step);y=sweep(bb,q,fb,step=step)
    spend=x['notional']+y['notional']+x['fees']+y['fees']
    buffer=q*dec(cfg['buffer_per_pair'])+dec(cfg['fixed_cost'])
    capital=spend+buffer
    if capital>dec(cfg['budget_per_trade']):
        raise Blocked('over_budget')
    da,db=fee_sensitivity(x,fa),fee_sensitivity(y,fb)
    gross=q-x['notional']-y['notional']
    return {'gross_floor':gross,'floor_after_fees':q-spend,
            'conditions':[conditions(a,ba,fa,step,now),conditions(b,bb,fb,step,now)],
            'document_sensitivity':dict(fee_a=da,fee_b=db,net_floor=gross-da-db-buffer,
                rounding='5 decimals per level, half up, raw below 0.00001 ignored',
                eligible_for_paper=False,source='https://docs.polymarket.com/trading/fees'),
            'quantity':q,'a':x,'b':y,'fee_a':{'rate':fa.rate,'source':fa.source},'fee_b':{'rate':fb.rate,'source':fb.source},
            'spend':spend,'buffer':buffer,'capital':capital,'conditional_payout_floor':q,'net_floor':q-capital,
            'return_on_capital':(q-capital)/capital,'payoff_table':payoff(q,q),'common_depth':min(available_depth(ba,step),available_depth(bb,step)),
            'snapshot_a':ba.snapshot_id,'snapshot_b':bb.snapshot_id,'age_a':now-ba.exchange,'age_b':now-bb.exchange,
            'skew_seconds':abs(ba.exchange-bb.exchange),'maturity':max(epoch(a['endDate']),epoch(b['endDate'])),
            'settlement_time_known':False,'maturity_note':'metadata deadline only; duration requirements, disputes and redemption can extend capital lockup',
            'abnormal_resolution_floor':ZERO,'relation_failure_loss':-capital,
            'normal_binary_assumption':True,'execution_ready':False,'minimum_policy':'both_share_and_cash',
            'request_latency_measured_a':ba.request_latency_measured,'request_latency_measured_b':bb.request_latency_measured}


def size_curve(a,b,ba,bb,now,cfg):
    fresh((ba,bb),now,cfg)
    step=dec(cfg["quantity_step"])
    cap=min(available_depth(ba,step),available_depth(bb,step),dec(cfg['max_shares']))
    if cap<=0:
        raise Blocked('empty_ask_book')
    minimum=max(ba.minimum_shares,bb.minimum_shares)
    points={minimum,cap,dec(5),dec(10),dec(25),dec(50),dec(100),dec(250),dec(500)}
    for book in (ba,bb):
        total=ZERO
        for p,q in book.asks:
            total+=(q//step)*step;points.add(total)
    min_units=(minimum/step).to_integral_value(rounding=ROUND_CEILING)
    max_units=(cap/step).to_integral_value(rounding=ROUND_FLOOR)
    lo_min,hi_min=min_units,max_units
    while lo_min<hi_min:
        mid=(lo_min+hi_min)//2
        try:
            quote(a,b,ba,bb,mid*step,now,{**cfg,'budget_per_trade':'1e60'})
            hi_min=mid
        except Blocked as e:
            if str(e) in ('below_minimum_cash','below_minimum_shares'):
                lo_min=mid+1
            else:
                raise
    points.add(lo_min*step)
    # Cash minimum and budget boundaries are monotone for increasing asks.
    low,high=ZERO,(cap/step).to_integral_value(rounding=ROUND_FLOOR)
    while low<high:
        mid=(low+high+1)//2
        try:
            quote(a,b,ba,bb,mid*step,now,cfg);low=mid
        except Blocked as e:
            if str(e) in ('below_minimum_cash','below_minimum_shares'):
                low=mid
            elif str(e)=='over_budget':
                high=mid-1
            else:
                raise
    points.update((low*step,(low-1)*step))
    rows=[];failures={}
    for q in sorted(points):
        q=(q/step).to_integral_value(rounding=ROUND_FLOOR)*step
        if q<minimum or q>cap or q<=0:
            continue
        try:
            rows.append(quote(a,b,ba,bb,q,now,cfg))
        except Blocked as e:
            failures[str(q)]=str(e)
    if not rows:
        raise Blocked('no_feasible_size:'+','.join(sorted(set(failures.values()))))
    rows=list({r['quantity']:r for r in rows}.values())
    best=max(rows,key=lambda r:r['net_floor'])
    # All depth boundaries and first/last feasible units are included. Inside
    # each resulting interval only one fee per leg varies. Removing those two
    # ceilings gives an affine upper bound. Bisect only where improvement
    # remains possible, with an extra quantum for Decimal arithmetic.
    work=list(zip(rows,rows[1:]))
    evaluated=len(rows)
    while work:
        left,right=work.pop()
        n=int((right['quantity']-left['quantity'])/step)
        if n<2:
            continue
        if max(left['net_floor'],right['net_floor'])+Decimal('.00020001')<=best['net_floor']:
            continue
        # At an interior point the unrounded upper bound is at most
        # max(endpoint)+2 ticks minus one grid step of the chord.
        delta=abs(left['net_floor']-right['net_floor'])/n
        if max(left['net_floor'],right['net_floor'])+Decimal('.00020001')-delta<=best['net_floor']:
            continue
        mid=quote(a,b,ba,bb,left['quantity']+step*(n//2),now,cfg)
        evaluated+=1
        if mid['net_floor']>best['net_floor']:
            best=mid
        work.extend(((left,mid),(mid,right)))
    if best not in rows:
        rows.append(best)
        rows.sort(key=lambda row:row['quantity'])
    return {'best':best,'rows':rows,'failed_sizes':failures,
            'decision':'positive_conditional_quote' if best['net_floor']>=dec(cfg['min_net_profit']) else 'no_positive_size',
            'optimization':'exact discrete optimum, two ceiling error bounds per depth interval',
            'grid':dict(step=step,feasible_min=rows[0]['quantity'],feasible_max=rows[-1]['quantity'],
                        feasible_count=1+int((rows[-1]['quantity']-rows[0]['quantity'])/step),
                        evaluated_feasible=evaluated,display='sampled rows plus maximizer')}
