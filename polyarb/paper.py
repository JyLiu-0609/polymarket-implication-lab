"""Sequential IOC paper orders; no remote order submission exists in this module."""
from __future__ import annotations
import json
import time
from decimal import Decimal
from .util import Blocked, dec, digest, dumps, epoch, utc
from .markets import rule_hash, tradable
from .certificates import check_binding, leg, require_checked, stop_reason
from .pricing import Book, Fee, fresh, sweep
from .logic import payoff
from .scopes import revalidate


def allocation(store,origin,cfg,now):
    """One common plan feasible in both simulated accounts. Recheck at posting."""
    cash=dec(cfg['budget_per_trade'])
    peak=min(dec(cfg['max_shares']),dec(cfg['max_unhedged_shares']))
    with store.snapshot() as view:
        balances={r['id']:r for r in view.accounts()}
        for scenario in ('conservative','lenient'):
            account=origin+':'+scenario
            row=balances.get(account)
            free=dec(row['available_cash']) if row else dec(cfg['paper_capital'])
            exposure=sum(dec(t['unhedged_shares']) for t in view.trades(account))
            cash=min(cash,free)
            peak=min(peak,dec(cfg['max_unhedged_shares'])-exposure)
    if cash<=0 or peak<=0:
        raise Blocked('no_remaining_paper_capacity')
    return dict(as_of=now,available_budget=cash,available_peak=peak,
                policy='common plan under both accounts')


def feasible_quote(store,a,b,ba,bb,now,cfg):
    from .pricing import size_curve
    limits=allocation(store,ba.origin,cfg,now)
    limited=dict(cfg,budget_per_trade=limits['available_budget'],max_shares=limits['available_peak'])
    return size_curve(a,b,ba,bb,now,limited)['best'],limits


def make_plan(run,candidate,review,q,a,b,ba,bb,quote,cfg,diagnostic=False):
    revalidate(review,a,b)
    if review['status']!='proven' or review['rule_hash_a']!=rule_hash(a) or review['rule_hash_b']!=rule_hash(b):
        raise Blocked('unproven_or_changed_rules')
    if quote.get('minimum_policy','both_share_and_cash')!='both_share_and_cash':
        raise Blocked('sensitivity_quote_not_eligible_for_paper')
    check_binding(review,a,b)
    if dec(q)>dec(cfg['max_unhedged_shares']):
        raise Blocked('sequential_first_leg_exposure_cap')
    if not diagnostic and quote['net_floor']<dec(cfg['min_net_profit']):
        raise Blocked('no_positive_conditional_quote')
    plan={'run':run,'candidate_id':candidate['id'],'a':str(a['id']),'b':str(b['id']),'quantity':str(q),
          'rule_hash_a':rule_hash(a),'rule_hash_b':rule_hash(b),'review':review,'quote':quote,
          'limit_a':quote['a']['fills'][-1]['price'],'limit_b':quote['b']['fills'][-1]['price'],
          'snapshot_a':ba.snapshot_id,'snapshot_b':bb.snapshot_id,'decision':'diagnostic_negative_edge_paper_only' if diagnostic else 'positive_snapshot_paper_only',
          'diagnostic':diagnostic,'created_at':utc(),'paper_only':True}
    plan['id']=digest([run,candidate['id'],str(q),ba.snapshot_id,bb.snapshot_id,diagnostic])
    return plan


def simulate(plan,scenario,a,b,first_record,second_record,now_first,now_second,cfg,stop,posted):
    """Pure IOC calculation given the recorded pre-leg control responses."""
    account=first_record['origin']+':'+scenario
    trade_id=digest([plan['id'],scenario])
    # Rule and fee metadata must have been freshly re-read by the caller.
    if rule_hash(a)!=plan['rule_hash_a'] or rule_hash(b)!=plan['rule_hash_b']:
        raise Blocked('rules_changed_before_execution')
    revalidate(plan.get('review',{}),a,b)
    if scenario not in ('conservative','lenient'):
        raise Blocked('unknown_paper_scenario')
    check_binding(plan['review'],a,b)
    first_error=stop(0)
    if first_error:
        raise Blocked(first_error)
    for m in (a,b):
        tradable(m,now_first)
        if first_record['origin']=='live' and a['id']!=b['id']:
            require_checked(m,now_first,cfg)
    fraction=dec(cfg['conservative_depth_fraction']) if scenario=='conservative' else dec(1)
    q=dec(plan['quantity']);fa,fb=Fee.market(a),Fee.market(b)
    if q>dec(cfg['max_unhedged_shares']):
        raise Blocked('sequential_first_leg_exposure_cap')
    ba=Book.parse(first_record,a,'no')
    fresh([ba],now_first,cfg)
    if dec(plan['limit_a'])%ba.tick:
        raise Blocked('changed_tick')
    if q*dec(plan['limit_a'])<ba.minimum_cash:
        raise Blocked('below_minimum_cash')
    x=sweep(ba,q,fa,fraction=fraction,limit=dec(plan['limit_a']),partial=True,submitted=True,step=dec(cfg['quantity_step']))
    y={'filled':dec(0),'unfilled':q,'notional':dec(0),'fees':dec(0),'fills':[],'vwap':None}
    second_error=None
    if x['filled']:
        try:
            stop=stop(1)
            if stop:
                raise Blocked(stop)
            if second_record and second_record.get('origin')!=first_record['origin']:
                raise Blocked('mixed_execution_origins')
            if now_second < now_first:
                raise Blocked('reversed_leg_times')
            tradable(b,now_second)
            if first_record['origin']=='live' and a['id']!=b['id']:
                require_checked(b,now_second,cfg)
            bb=Book.parse(second_record,b,'yes');fresh([bb],now_second,cfg)
            if dec(plan['limit_b'])%bb.tick:
                raise Blocked('changed_tick')
            if x['filled']*dec(plan['limit_b'])<bb.minimum_cash:
                raise Blocked('below_minimum_cash')
            y=sweep(bb,x['filled'],fb,fraction=fraction,limit=dec(plan['limit_b']),partial=True,submitted=True,step=dec(cfg['quantity_step']))
        except (Blocked,KeyError,TypeError) as e:
            second_error='market_expired' if str(e)=='market_expired_or_unknown_end' and b.get('endDate') else str(e)
    cash_cost=x['notional']+y['notional']+x['fees']+y['fees']
    table=payoff(x['filled'],y['filled'])
    floor=min(r['payout'] for r in table if r['admissible'])
    exposure=abs(x['filled']-y['filled'])
    trade={'id':trade_id,'account':account,'plan':plan,'scenario':scenario,'paper_only':True,'origin':first_record['origin'],
           'at':posted,'fills_a':x,'fills_b':y,'cash_spent':cash_cost,'paired_shares':min(x['filled'],y['filled']),
           'unhedged_shares':exposure,'conditional_pending_payout_floor':floor,'realized_pnl':dec(0),
           'status':'canceled_unfilled' if not x['filled'] and not y['filled'] else 'pending_resolution' if not exposure else 'unhedged_partial',
           'payoff_table':table,'second_leg_error':second_error,'canceled_remainders':{'a':q-x['filled'],'b':q-y['filled']},
           'execution_snapshot_a':first_record['snapshot_id'],'execution_snapshot_b':second_record.get('snapshot_id'),
           'execution_at_a':utc(now_first),'execution_at_b':utc(now_second),'latency_between_legs_seconds':now_second-now_first,
           'assumptions':{'depth_fraction':fraction,'limit_price_enforced':True,'execution':'sequential IOC; cancel remainder; no invented hedge',
                          'partial_policy':'validate order quantity and limit notional before IOC, keep smaller fills',
                          'fee_rounding':'ceil per price level to 0.0001','buffer_is_reserve_not_realized_expense':True},
           'mark_value':None,'mark_pnl':None,'mark_at':None}
    return trade


def preleg_witness(plan, trade, markets, times, events, lookup, cfg):
    """Both scenarios use the same ordered checks. A failed refresh may lack B."""
    if not events:
        return {}

    def terms(market):
        # Match verify_execution_market. Check fresh clarification receipts separately.
        details = leg(market)
        details.pop('clarifications')
        return details, [market.get(k) for k in ('orderMinSize', 'orderPriceMinTickSize',
                                                'feesEnabled', 'feeSchedule')]

    witness = {}
    for index, event in enumerate(events):
        data = event['body']
        key = data['leg']
        if index >= 2 or key != 'ab'[index] or data['plan'] != plan['id']:
            raise Blocked('ambiguous_execution_metadata')
        ref = data['market_ref']
        current = lookup(ref)
        if not current or digest(current) != ref or str(current['id']) != plan[key]:
            raise Blocked('invalid_execution_metadata')
        witness[key] = dict(seq=event['seq'], market_ref=ref)
        now = times[index]
        try:
            tradable(current, now)
            stamps = [current.get('_fetched_at')]
            if plan['a'] != plan['b']:
                require_checked(current, now, cfg)
                stamps.append(current['_clarification_check']['at'])
            earliest = max(now - cfg['catalog_ttl_seconds'], plan.get('decision_at', 0) - 1e-6)
            if any(not earliest <= epoch(t) <= now + 1e-6 for t in stamps):
                raise Blocked('stale_execution_metadata')
            if terms(current) != terms(markets[index]):
                raise Blocked('terms_changed_before_leg')
        except Blocked as exc:
            # The collector logs even a failed B check before canceling the remainder.
            reason = 'market_expired' if str(exc) == 'market_expired_or_unknown_end' else str(exc)
            if (key != 'b' or trade['fills_b']['filled']
                    or (trade['fills_a']['filled'] and trade['second_leg_error'] != reason)):
                raise
    if 'b' not in witness and (trade['fills_b']['filled'] or trade['execution_snapshot_b']):
        raise Blocked('missing_second_leg_check')
    return witness


def execute(store,plan,scenario,a,b,first_record,second_record,now_first,now_second,cfg,*,leg_errors=None):
    stops=[None,None]

    def stop(index):
        stops[index]=stop_reason(store,cfg) if leg_errors is None else leg_errors[index]
        return stops[index]

    trade=simulate(plan,scenario,a,b,first_record,second_record,now_first,now_second,cfg,stop,utc())
    trade_id,account=trade['id'],trade['account']
    x,y=trade['fills_a'],trade['fills_b']
    exposure,cash_cost=trade['unhedged_shares'],trade['cash_spent']
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        existing=db.execute('SELECT body FROM trades WHERE id=?',(trade_id,)).fetchone()
        if existing:
            if plan['run'].startswith('demo-v1-'):
                reuse = dict(trade_id=trade_id, plan_id=plan['id'], scenario=scenario)
                db.execute('INSERT INTO events(run,stage,at,body) VALUES(?,?,?,?)',
                           (plan['run'], 'paper_reuse', time.time(), dumps(reuse)))
            return {**json.loads(existing[0]),'duplicate_ignored':True}
        checks = [dict(seq=seq, body=json.loads(body)) for seq, body in db.execute(
            "SELECT seq,body FROM events WHERE run=? AND stage='execution_metadata' "
            "AND json_extract(body,'$.plan')=? ORDER BY seq", (plan['run'], plan['id']))]
        witness = preleg_witness(plan, trade, (a, b), (now_first, now_second), checks,
                                 lambda ref: store.get('market', ref), cfg)
        if trade['origin'] == 'live' and not witness and db.execute(
                "SELECT 1 FROM events WHERE run=? AND stage='planned' AND json_extract(body,'$.plan_id')=?",
                (plan['run'], plan['id'])).fetchone():
            raise Blocked('missing_execution_metadata')
        row=db.execute('SELECT * FROM accounts WHERE id=?',(account,)).fetchone()
        cash=dec(row['cash']) if row else dec(cfg['paper_capital'])
        prior=[json.loads(r[0]) for r in db.execute('SELECT body FROM trades WHERE account=?',(account,))]
        existing_exposure=sum(dec(t['unhedged_shares']) for t in prior)
        reserved=sum(dec(t['plan']['quote']['buffer']) for t in prior if t['status'] not in ('settled_demo','settled_public','canceled_unfilled'))
        if existing_exposure+exposure>dec(cfg['max_unhedged_shares']):
            raise Blocked('portfolio_unhedged_limit')
        if existing_exposure+x['filled']>dec(cfg['max_unhedged_shares']):
            raise Blocked('portfolio_peak_sequential_exposure_limit')
        if cash_cost+dec(plan['quote']['buffer'])+reserved>cash or cash_cost>dec(cfg['budget_per_trade']):
            raise Blocked('paper_cash_or_trade_limit')
        consumed=[]
        for record,fill in [(first_record,x),(second_record,y)]:
            if fill['filled']:
                raw=record['raw']
                key=digest([account,raw['asset_id'],raw.get('hash') or digest(raw)])
                if db.execute("SELECT key FROM objects WHERE kind='paper_used_depth' AND key=?",(key,)).fetchone():
                    raise Blocked('same_book_state_already_consumed_in_this_paper_account')
                consumed.append(key)
        if not row:
            db.execute('INSERT INTO accounts VALUES(?,?,?)',(account,str(cash),str(cash)))
        db.execute('UPDATE accounts SET cash=? WHERE id=?',(str(cash-cash_cost),account))
        db.execute('INSERT INTO trades VALUES(?,?,?,?,?)',(trade_id,account,dumps(trade),str(cash_cost),time.time()))
        # This witness must survive even a crash before the presentation event.
        inputs=dict(trade_id=trade_id,plan_id=plan['id'],scenario=scenario,posted=trade['at'],
                    first=trade['execution_snapshot_a'],second=trade['execution_snapshot_b'],
                    times=[now_first,now_second],stops=stops,config_id=digest(cfg),preleg=witness)
        db.execute('INSERT INTO events(run,stage,at,body) VALUES(?,?,?,?)',
                   (plan['run'],'ioc_inputs',time.time(),dumps(inputs)))
        for key in consumed:
            db.execute('INSERT INTO objects VALUES(?,?,?,?)',('paper_used_depth',key,dumps({'trade_id':trade_id}),time.time()))
    store.event(plan['run'],'paper_execution',{'trade_id':trade_id,'scenario':scenario,'filled_a':x['filled'],'filled_b':y['filled'],'exposure':exposure})
    return trade


def valuation(trade,a,b,records,now,cfg):
    # An explicit [] is observed zero depth. Omission is not an observation.
    if any(not isinstance(r['raw'].get('bids'), list) for r in records):
        return dict(mark_value=None, mark_pnl=None, mark_at=None, mark_error='missing_bid_depth')
    ba,bb=Book.parse(records[0],a,'no'),Book.parse(records[1],b,'yes')
    fresh([ba,bb],now,cfg)
    value=dec(0)
    for book,key,m in [(ba,'fills_a',a),(bb,'fills_b',b)]:
        q=dec(trade[key]['filled'])
        if q:
            r=sweep(book,q,Fee.market(m),side='sell',partial=True,step=dec(cfg['quantity_step']))
            value+=r['notional']-r['fees']
    return {'mark_value':value,'mark_pnl':value-dec(trade['cash_spent']),'mark_at':utc(now),
             'mark_method':'bid-depth liquidation net estimated fees; uncovered depth valued at zero'}


def mark(store,trade,a,b,records,now,cfg):
    if trade['status'] in ('settled_demo','settled_public','settlement_hold'):

        return trade
    inputs=dict(markets=[a,b],books=records,now=now,config=cfg)
    updated={**trade,**valuation(trade,a,b,records,now,cfg),'mark_input_id':digest(inputs)}
    updated.pop('mark_method' if updated['mark_value'] is None else 'mark_error', None)
    updated.pop('duplicate_ignored',None)  # A retry response is not a new posting.
    with store.connect() as db:
        # One current mark per position. Never rely on an evictable discovery cache.
        db.execute('INSERT OR REPLACE INTO objects VALUES(?,?,?,?)',
                   ('mark_inputs',trade['id'],dumps(inputs),time.time()))
        db.execute('UPDATE trades SET body=? WHERE id=?',(dumps(updated),trade['id']))
    return updated


def settle_demo(store,trade,a_yes,b_yes):
    if trade['origin']!='synthetic' or a_yes not in (0,1) or b_yes not in (0,1) or (a_yes==1 and b_yes==0):
        raise Blocked('only_admissible_synthetic_settlement_allowed')
    payout=dec(trade['fills_a']['filled'])*(1-a_yes)+dec(trade['fills_b']['filled'])*b_yes
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT body FROM trades WHERE id=?',(trade['id'],)).fetchone()
        current=json.loads(row[0])
        if current['status']=='settled_demo':
            return current
        updated={**current,'status':'settled_demo','settlement':{'A':a_yes,'B':b_yes,'payout':payout,'source':'SYNTHETIC SCENARIO ONLY'},
                 'realized_pnl':payout-dec(current['cash_spent']),'conditional_pending_payout_floor':dec(0),'unhedged_shares':dec(0),'mark_value':None,'mark_pnl':None}
        cash=dec(db.execute('SELECT cash FROM accounts WHERE id=?',(trade['account'],)).fetchone()[0])
        db.execute('UPDATE accounts SET cash=? WHERE id=?',(str(cash+payout),trade['account']))
        db.execute('UPDATE trades SET body=? WHERE id=?',(dumps(updated),trade['id']))
        event=dict(trade_id=trade['id'],A=a_yes,B=b_yes,payout=payout,realized_pnl=updated['realized_pnl'])
        db.execute('INSERT INTO events(run,stage,at,body) VALUES(?,?,?,?)',
                   (trade['plan']['run'],'synthetic_settlement',time.time(),dumps(event)))
    return updated
