"""Resolve simulated balances only. Two read-only public sources, no chain or wallet calls."""
import json
import re
import time

from .certificates import checked_market, require_checked
from .ledger import append
from .markets import CLOB, array, token, rule_hash
from .util import Blocked, dec, digest, dumps, epoch, utc


def result(m, clob, now):
    """Strict v1 Yes/No subset. Last trade price or closed status alone cannot pay."""
    if (m.get('version','v1')!='v1' or m.get('negRisk') is not False
            or m.get('closed') is not True or m.get('acceptingOrders') is not False
            or m.get('umaResolutionStatus')!='resolved' or m.get('disputed')
            or m.get('clarifications') or m.get('additionalContext')
            or epoch(m.get('closedTime'))>now):
        raise Blocked('unconfirmed_or_disputed_gamma')
    if (clob.get('closed') is not True or clob.get('accepting_orders') is not False
            or clob.get('condition_id')!=m.get('conditionId')
            or not m.get('description') or clob.get('description')!=m['description']
            or clob.get('question')!=m['question']):
        raise Blocked('conflicting_clob_identity_or_terms')
    labels=[s.lower() for s in array(m['outcomes'])]
    prices=[dec(p) for p in array(m['outcomePrices'])]
    if sorted(labels)!=['no','yes'] or sorted(prices)!=[0,1]:
        raise Blocked('not_final_binary_prices')
    tokens=clob.get('tokens') or []
    if len(tokens)!=2 or {t.get('outcome','').lower() for t in tokens}!=set(labels):
        raise Blocked('not_final_binary_tokens')
    values=dict(zip(labels,prices))
    for t in tokens:
        name=t['outcome'].lower()
        if (str(t.get('token_id'))!=token(m,name) or t.get('winner') is not bool(values[name])
                or dec(t.get('price'))!=values[name]):
            raise Blocked('conflicting_winner')
    return int(values['yes'])


def observe(client, original):
    mid=str(original['id'])
    condition=original['conditionId']
    if not mid.isdigit() or not re.fullmatch(r'0x[0-9a-fA-F]{64}',condition):
        raise Blocked('unsupported_public_identity')
    m=checked_market(client,mid)
    url=CLOB+'/markets/'+condition
    book=client.http.get(url)
    return interpret(original,m,book,time.time(),client.cfg)


def interpret(original,m,book,now,cfg):
    """Interpret the two retained responses without retrieving new information."""
    mid=str(original['id'])
    condition=original['conditionId']
    url=CLOB+'/markets/'+condition
    if str(m['id'])!=mid or m['conditionId']!=condition:
        raise Blocked('terminal_market_mismatch')
    # Only the dynamic UMA process history may change without a fresh audit.
    if rule_hash(dict(m,umaResolutionStatuses=original.get('umaResolutionStatuses')))!=rule_hash(original):
        issue='resolution_terms_changed'
    else:
        issue=None
    value=None
    try:
        if issue:
            raise Blocked(issue)
        require_checked(m,now,cfg)
        value=result(m,book,now)
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        issue=str(exc) or 'ambiguous_response'
    return dict(market=mid,condition=condition,gamma=m,clob=book,source=url,
                yes=value,issue=issue,observed_at=utc(now),checked_at=now,metadata_ttl=cfg["catalog_ttl_seconds"])


def check_terminal_times(trade, data):
    """A later posting cannot make either leg of a past observation new."""
    at = epoch(data['at'])
    prior = trade.get('settlement')
    if prior and epoch(prior['at']) >= at:
        raise Blocked('non_monotonic_settlement')
    for record in data['records'].values():
        checked = record['checked_at']
        if (type(checked) not in (int, float) or not 0 <= checked <= at + 1e-6
                or record['observed_at'] != utc(checked)
                or ('execution_at_b' in trade and checked < epoch(trade['execution_at_b']))):
            raise Blocked('terminal_time_mismatch')
        if prior and epoch(record['observed_at']) <= epoch(prior['at']):
            raise Blocked('stale_terminal_observation')


def settle(store, client, trade_id):
    """Caller holds scan.lock. Unreachable sources cannot reverse an existing result."""
    trade=next((t for t in store.trades() if t['id']==trade_id),None)
    if not trade or trade['origin']!='live' or not trade.get('paper_only') or trade['status']=='canceled_unfilled':
        raise Blocked('requires_live_data_paper_position')
    plan=trade['plan']
    from .evidence import fetch
    if store.get('plan_digest',plan['id'])!=digest(plan):
        raise Blocked('missing_or_changed_plan')
    records={}
    for k in 'ab':
        m=fetch(store,'market',plan['metadata_snapshot_'+k])
        if str(m['id'])!=plan[k] or rule_hash(m)!=plan['rule_hash_'+k]:
            raise Blocked('changed_plan_market')
        if plan[k] not in records:
            records[plan[k]]=observe(client,m)
    a,b=(records[plan[k]]['yes'] for k in 'ab')
    issue=next((r['issue'] for r in records.values() if r['issue']),None)
    if a==1 and b==0:
        issue='implication_broken_manual_review'
    # No inference from a disputed or exceptional state. Quarantine both legs.
    state='settlement_hold' if issue or None in (a,b) else 'settled_public'
    signature=digest([state,issue,a,b])
    data=dict(records=records,at=utc(),policy='gamma-uma-and-clob-v1')
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        current=json.loads(db.execute('SELECT body FROM trades WHERE id=?',(trade_id,)).fetchone()[0])
        previous=current.get('settlement') or {}
        if previous.get('signature')==signature:
            return dict(current,duplicate_ignored=True)
        check_terminal_times(current, data)
        qa,qb=(dec(current['fills_'+k]['filled']) for k in 'ab')
        final=state=='settled_public'
        payout=qa*(1-a)+qb*b if final else dec(0)
        delta=payout-dec(previous.get('payout',0))
        account=current['account']
        before=dec(db.execute('SELECT cash FROM accounts WHERE id=?',(account,)).fetchone()[0])
        ref=digest(data)
        db.execute("INSERT OR IGNORE INTO objects VALUES('public_terminal',?,?,?)",(ref,dumps(data),time.time()))
        entry=dict(at=data['at'],trade_id=trade_id,signature=signature,evidence_id=ref,A=a,B=b,
                   status=state,issue=issue,payout=payout,cash_delta=delta,prior=previous.get('revision'),
                   source='public APIs, simulated credit only')
        entry['revision']=digest(entry)
        append(db,'settlement_revision',entry['revision'],entry)
        updated=dict(current,status=state,settlement=entry,
                     realized_pnl=payout-dec(current['cash_spent']) if final else dec(0),
                     unhedged_shares=dec(0) if final else max(qa,qb),
                     conditional_pending_payout_floor=dec(0),mark_value=None,mark_pnl=None,mark_at=None)
        db.execute('UPDATE accounts SET cash=? WHERE id=?',(str(before+delta),account))
        db.execute('UPDATE trades SET body=? WHERE id=?',(dumps(updated),trade_id))
        db.execute('INSERT INTO events(run,stage,at,body) VALUES(?,?,?,?)',
                   (plan['run'],'settlement_revision',time.time(),dumps(entry)))
    return updated
