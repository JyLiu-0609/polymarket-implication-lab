"""Sequential IOC paper orders; no remote order submission exists in this module."""
from __future__ import annotations
import json
import time
from decimal import Decimal
from .util import Blocked, dec, digest, dumps, utc
from .markets import rule_hash, tradable
from .certificates import check_binding, require_checked, stop_reason
from .pricing import Book, Fee, fresh, sweep
from .logic import payoff
from .scopes import revalidate
from .store import account_scope, paper_decision


def make_plan(run,candidate,review,q,a,b,ba,bb,quote,cfg,diagnostic=False):
    revalidate(review,a,b)
    if review['status']!='proven' or review['rule_hash_a']!=rule_hash(a) or review['rule_hash_b']!=rule_hash(b):
        raise Blocked('unproven_or_changed_rules')
    if quote.get('minimum_policy','both_share_and_cash')!='both_share_and_cash':
        raise Blocked('sensitivity_quote_not_eligible_for_paper')
    check_binding(review,a,b)
    if a['id'] != b['id'] and 'live' in (ba.origin, bb.origin):
        now = time.time()
        for market in (a, b):
            require_checked(market, now, cfg)
    if dec(q)>dec(cfg['max_unhedged_shares']):
        raise Blocked('sequential_first_leg_exposure_cap')
    if type(diagnostic) is not bool:
        raise Blocked('invalid_paper_scope')
    if not diagnostic and quote['net_floor']<dec(cfg['min_net_profit']):
        raise Blocked('no_positive_conditional_quote')
    plan={'run':run,'candidate_id':candidate['id'],'a':str(a['id']),'b':str(b['id']),'quantity':str(q),
          'rule_hash_a':rule_hash(a),'rule_hash_b':rule_hash(b),'review':review,'quote':quote,
          'limit_a':quote['a']['fills'][-1]['price'],'limit_b':quote['b']['fills'][-1]['price'],
          'snapshot_a':ba.snapshot_id,'snapshot_b':bb.snapshot_id,'decision':paper_decision(diagnostic),
          'diagnostic':diagnostic,'created_at':utc(),'paper_only':True}
    plan['id']=digest([run,candidate['id'],str(q),ba.snapshot_id,bb.snapshot_id,diagnostic])
    return plan


def execute(store,plan,scenario,a,b,first_record,second_record,now_first,now_second,cfg,*,leg_errors=None):
    diagnostic = plan.get('diagnostic')
    if (type(diagnostic) is not bool or plan.get('decision') != paper_decision(diagnostic)
            or first_record['origin'] not in ('live', 'synthetic')):
        raise Blocked('invalid_paper_scope')
    # Keep existing primary IDs and their depth claims. A diagnostic balance
    # has its own capital, reserve, open risk and per-snapshot consumption.
    scope = 'diagnostic' if diagnostic else 'primary'
    account = first_record['origin'] + (':diagnostic:' if diagnostic else ':') + scenario
    trade_id=digest([plan['id'],scenario])
    # Rule and fee metadata must have been freshly re-read by the caller.
    if rule_hash(a)!=plan['rule_hash_a'] or rule_hash(b)!=plan['rule_hash_b']:
        raise Blocked('rules_changed_before_execution')
    revalidate(plan.get('review',{}),a,b)
    if scenario not in ('conservative','lenient'):
        raise Blocked('unknown_paper_scenario')
    check_binding(plan['review'],a,b)
    first_error=stop_reason(store,cfg) if leg_errors is None else leg_errors[0]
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
    x=sweep(ba,q,fa,fraction=fraction,limit=dec(plan['limit_a']),partial=True,step=dec(cfg['quantity_step']))
    empty_hedge={'filled':dec(0),'unfilled':q,'notional':dec(0),'fees':dec(0),'fills':[],'vwap':None}
    y=empty_hedge
    second_error=None
    if x['filled']:
        try:
            stop=stop_reason(store,cfg) if leg_errors is None else leg_errors[1]
            if stop:
                raise Blocked(stop)
            if now_second < now_first:
                raise Blocked('reversed_leg_times')
            tradable(b,now_second)
            if first_record['origin']=='live' and a['id']!=b['id']:
                require_checked(b,now_second,cfg)
            bb=Book.parse(second_record,b,'yes');fresh([bb],now_second,cfg)
            y=sweep(bb,x['filled'],fb,fraction=fraction,limit=dec(plan['limit_b']),partial=True,step=dec(cfg['quantity_step']))
        except (ArithmeticError, AttributeError, KeyError, TypeError) as exc:
            second_error='invalid_hedge_book:' + type(exc).__name__
        except Blocked as e:
            second_error='market_expired' if str(e)=='market_expired_or_unknown_end' and b.get('endDate') else str(e)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        prior = store.trades(account, db=db)
        row = db.execute('SELECT * FROM accounts WHERE id=?', (account,)).fetchone()
        if account_scope(account, prior) != scope or (prior and not row):
            raise Blocked('paper_account_scope_conflict')
        existing = db.execute('SELECT account,body FROM trades WHERE id=?', (trade_id,)).fetchone()
        if existing:
            if existing['account'] != account:
                raise Blocked('paper_account_scope_conflict')
            return {**json.loads(existing['body']),'duplicate_ignored':True}
        # The first fill consumes fresh depth independently of hedge availability.
        # Check both keys under the same write lock as the cash and trade entries.
        consumed=[]
        for leg,record,fill in (('a',first_record,x),('b',second_record,y)):
            if not fill['filled']:
                continue
            raw=record['raw']
            key=digest([account,raw['asset_id'],raw.get('hash') or digest(raw)])
            if key in consumed or db.execute("SELECT 1 FROM objects WHERE kind='paper_used_depth' AND key=?",(key,)).fetchone():
                if leg=='a':
                    raise Blocked('same_book_state_already_consumed_in_this_paper_account')
                second_error='same_book_state_already_consumed_in_this_paper_account'
                y=empty_hedge
            else:
                consumed.append(key)
        cash_cost=x['notional']+y['notional']+x['fees']+y['fees']
        table=payoff(x['filled'],y['filled'])
        floor=min(r['payout'] for r in table if r['admissible'])
        exposure=abs(x['filled']-y['filled'])
        trade={'id':trade_id,'account':account,'plan':plan,'scenario':scenario,'paper_only':True,'origin':first_record['origin'],
               'at':utc(),'fills_a':x,'fills_b':y,'cash_spent':cash_cost,'paired_shares':min(x['filled'],y['filled']),
               'unhedged_shares':exposure,'conditional_pending_payout_floor':floor,'realized_pnl':dec(0),
               'status':'canceled_unfilled' if not x['filled'] and not y['filled'] else 'pending_resolution' if not exposure else 'unhedged_partial',
               'payoff_table':table,'second_leg_error':second_error,'canceled_remainders':{'a':q-x['filled'],'b':q-y['filled']},
               'execution_snapshot_a':first_record['snapshot_id'],'execution_snapshot_b':second_record.get('snapshot_id'),
               'execution_at_a':utc(now_first),'execution_at_b':utc(now_second),'latency_between_legs_seconds':now_second-now_first,
               'assumptions':{'depth_fraction':fraction,'limit_price_enforced':True,'execution':'sequential IOC; cancel remainder; no invented hedge',
                              'fee_rounding':'ceil per price level to 0.0001','buffer_is_reserve_not_realized_expense':True},
               'mark_value':None,'mark_pnl':None,'mark_at':None}
        cash=dec(row['cash']) if row else dec(cfg['paper_capital'])
        existing_exposure=sum(dec(t['unhedged_shares']) for t in prior)
        reserved=sum(dec(t['plan']['quote']['buffer']) for t in prior if t['status'] not in ('settled_demo','canceled_unfilled'))
        if existing_exposure+exposure>dec(cfg['max_unhedged_shares']):
            raise Blocked('portfolio_unhedged_limit')
        if existing_exposure+x['filled']>dec(cfg['max_unhedged_shares']):
            raise Blocked('portfolio_peak_sequential_exposure_limit')
        if cash_cost+dec(plan['quote']['buffer'])+reserved>cash or cash_cost>dec(cfg['budget_per_trade']):
            raise Blocked('paper_cash_or_trade_limit')
        if not row:
            db.execute('INSERT INTO accounts VALUES(?,?,?)',(account,str(cash),str(cash)))
        db.execute('UPDATE accounts SET cash=? WHERE id=?',(str(cash-cash_cost),account))
        db.execute('INSERT INTO trades VALUES(?,?,?,?,?)',(trade_id,account,dumps(trade),str(cash_cost),time.time()))
        for key in consumed:
            db.execute('INSERT INTO objects VALUES(?,?,?,?)',('paper_used_depth',key,dumps({'trade_id':trade_id}),time.time()))
    store.event(plan['run'],'paper_execution',{'trade_id':trade_id,'scenario':scenario,'paper_scope':scope,'filled_a':x['filled'],'filled_b':y['filled'],'exposure':exposure})
    return trade


def _owned_trade(db, trade):
    row = db.execute("SELECT account, body FROM trades WHERE id=?", (trade["id"],)).fetchone()
    if row is None or row["account"] != trade.get("account"):
        raise Blocked("paper_account_scope_conflict")
    current = json.loads(row["body"])
    if (current.get("id") != trade["id"] or current.get("account") != row["account"]
            or account_scope(row["account"], [current, trade]) == "held"):
        raise Blocked("paper_account_scope_conflict")
    return current


def mark(store,trade,a,b,records,now,cfg):
    if trade['status']=='settled_demo':
        return trade
    ba,bb=Book.parse(records[0],a,'no'),Book.parse(records[1],b,'yes')
    fresh([ba,bb],now,cfg)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        current = _owned_trade(db, trade)
        if current['status'] == 'settled_demo':
            return current
        value = dec(0)
        for book, key, market in ((ba, 'fills_a', a), (bb, 'fills_b', b)):
            q = dec(current[key]['filled'])
            if q:
                r = sweep(book, q, Fee.market(market), side='sell', partial=True, step=dec(cfg['quantity_step']))
                value += r['notional'] - r['fees']
        updated = dict(current, mark_value=value, mark_pnl=value-dec(current['cash_spent']), mark_at=utc(now),
                       mark_method='bid-depth liquidation net estimated fees; uncovered depth valued at zero')
        updated.pop('mark_error', None)
        db.execute('UPDATE trades SET body=? WHERE id=?',(dumps(updated),trade['id']))
    return updated


def settle_demo(store,trade,a_yes,b_yes):
    if trade['origin']!='synthetic' or a_yes not in (0,1) or b_yes not in (0,1) or (a_yes==1 and b_yes==0):
        raise Blocked('only_admissible_synthetic_settlement_allowed')
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        current = _owned_trade(db, trade)
        if current['origin'] != 'synthetic' or account_scope(current['account'],store.trades(current['account'],db=db)) == 'held':
            raise Blocked('paper_account_scope_conflict')
        trade = current
        payout=dec(trade['fills_a']['filled'])*(1-a_yes)+dec(trade['fills_b']['filled'])*b_yes
        if current['status']=='settled_demo':
            return current
        updated={**current,'status':'settled_demo','settlement':{'A':a_yes,'B':b_yes,'payout':payout,'source':'SYNTHETIC SCENARIO ONLY'},
                 'realized_pnl':payout-dec(current['cash_spent']),'conditional_pending_payout_floor':dec(0),'unhedged_shares':dec(0),'mark_value':None,'mark_pnl':None}
        cash=dec(db.execute('SELECT cash FROM accounts WHERE id=?',(trade['account'],)).fetchone()[0])
        db.execute('UPDATE accounts SET cash=? WHERE id=?',(str(cash+payout),trade['account']))
        db.execute('UPDATE trades SET body=? WHERE id=?',(dumps(updated),trade['id']))
    store.event(trade['plan']['run'],'synthetic_settlement',{'trade_id':trade['id'],'payout':payout,'realized_pnl':updated['realized_pnl']})
    return updated
