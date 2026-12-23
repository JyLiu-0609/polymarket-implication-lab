"""Replay paper postings from the ordered input journal. No writes or network access."""
from .paper import preleg_witness, simulate, valuation
from .markets import rule_hash
from .settlement import check_terminal_times, interpret
from .util import Blocked, dec, digest, epoch


def require(test, reason):
    if not test:
        raise Blocked(reason)


def index(rows):
    by_id = {r['id']: r for r in rows}
    require(len(rows) == len(by_id), 'duplicate_evidence_row')
    return by_id


def apply_revision(trade, data, markets):
    """Derive a revision from both raw responses and the preceding credit."""
    plan = trade['plan']
    prior = trade.get('settlement', {})
    require(trade['origin'] == 'live' and trade['status'] != 'canceled_unfilled'
            and data['policy'] == 'gamma-uma-and-clob-v1', 'invalid_terminal_policy')
    check_terminal_times(trade, data)
    records = data['records']
    require(set(records) == {plan['a'], plan['b']}, 'wrong_terminal_markets')
    values = []
    issues = []
    for k, original in zip('ab', markets):
        record = records[plan[k]]
        now = record['checked_at']
        replay = interpret(original, record['gamma'], record['clob'], now, plan['config'])
        require(digest(replay) == digest(record), 'terminal_does_not_reproduce')
        values.append(replay['yes'])
        if replay['issue']:
            issues.append(replay['issue'])
    a, b = values
    issue = issues[0] if issues else None
    if (a, b) == (1, 0):
        issue = 'implication_broken_manual_review'
    final = not issue and None not in values
    state = 'settled_public' if final else 'settlement_hold'
    signature = digest([state, issue, a, b])
    require(signature != prior.get('signature'), 'duplicate_terminal_credit')
    qa, qb = (dec(trade['fills_'+k]['filled']) for k in 'ab')
    payout = qa*(1-a) + qb*b if final else dec(0)
    entry = dict(at=data['at'], trade_id=trade['id'], signature=signature,
                 evidence_id=digest(data), A=a, B=b, status=state, issue=issue,
                 payout=payout, cash_delta=payout-dec(prior.get('payout', 0)),
                 prior=prior.get('revision'), source='public APIs, simulated credit only')
    entry['revision'] = digest(entry)
    trade.update(status=state, settlement=entry, unhedged_shares=dec(0) if final else max(qa, qb),
                 realized_pnl=payout-dec(trade['cash_spent']) if final else dec(0),
                 conditional_pending_payout_floor=dec(0), mark_value=None, mark_pnl=None, mark_at=None)
    return entry


def apply_demo(trade, event):
    a, b = event['A'], event['B']
    require(trade['origin'] == 'synthetic' and 'settlement' not in trade
            and type(a) is int and type(b) is int and (a, b) in ((0, 0), (0, 1), (1, 1)),
            'invalid_demo_settlement')
    payout = trade['fills_a']['filled']*(1-a) + trade['fills_b']['filled']*b
    pnl = payout-trade['cash_spent']
    expected = dict(trade_id=trade['id'], A=a, B=b, payout=payout, realized_pnl=pnl)
    require(digest(event) == digest(expected), 'demo_credit_mismatch')
    trade.update(status='settled_demo', realized_pnl=pnl, mark_value=None, mark_pnl=None,
                 unhedged_shares=dec(0), conditional_pending_payout_floor=dec(0),
                 settlement=dict(A=a, B=b, payout=payout, source='SYNTHETIC SCENARIO ONLY'))
    return payout


def apply_mark(bundle, trade, reported, unverified):
    inputs = bundle['mark_inputs'].get(trade['id'])
    if inputs is None:
        require('mark_input_id' not in reported, 'missing_mark_inputs')
        if 'mark_error' in reported:
            unverified.append([trade['id'], 'mark_error'])
            trade['mark_error'] = reported['mark_error']
        if 'settlement' not in trade:
            unverified.append([trade['id'], 'mark_unavailable'])
        return
    a, b = inputs['markets']
    for key, m, record in zip('ab', (a, b), inputs['books'], strict=True):
        if 'snapshot_id' in record:
            require(digest({k:v for k,v in record.items() if k != 'snapshot_id'}) == record['snapshot_id'],
                    'changed_mark_book')
        require(rule_hash(m) == trade['plan']['rule_hash_'+key]
                and str(m['id']) == trade['plan'][key] and record['origin'] == trade['origin'],
                'wrong_mark_market')
    require(inputs['now'] >= epoch(trade['execution_at_b']) - 1e-6, 'mark_before_execution')
    trade.update(valuation(trade, a, b, inputs['books'], inputs['now'], inputs['config']),
                 mark_input_id=digest(inputs))
    if trade.get('mark_error'):
        unverified.append([trade['id'], 'mark_unavailable'])
    if 'settlement' in trade:
        trade.update(mark_value=None, mark_pnl=None)
        if trade['origin'] == 'live':
            trade['mark_at'] = None


def replay_ioc(bundle, plan, inputs, markets, consumed):
    def raw(key):
        ref = inputs[key]
        return dict(bundle['books'][ref], snapshot_id=ref) if ref else {}

    cfg = plan['config']
    require(inputs['config_id'] == digest(cfg), 'execution_config_mismatch')
    first, second = raw('first'), raw('second')
    t1, t2 = inputs['times']
    require(t1 >= plan['decision_at'] and len(inputs['stops']) == 2, 'invalid_execution_inputs')
    trade = simulate(plan, inputs['scenario'], *markets, first, second, t1, t2, cfg,
                     inputs['stops'].__getitem__, inputs['posted'])
    require(trade['id'] == inputs['trade_id'] and
            first['origin'] == bundle['books'][plan['snapshot_a']]['origin'], 'wrong_trade_binding')
    for record, k in ((first, 'a'), (second, 'b')):
        if trade['fills_'+k]['filled']:
            book = record['raw']
            depth = (trade['account'], book['asset_id'], book.get('hash') or digest(book))
            require(depth not in consumed, 'duplicate_paper_depth')
            consumed.add(depth)
    return trade


def reserve(trade):
    if trade['status'] in ('settled_demo', 'settled_public', 'canceled_unfilled'):
        return dec(0)
    return dec(trade['plan']['quote']['buffer'])


def reconcile(bundle):
    plans, trades, accounts = (index(bundle[k]) for k in ('plans', 'trades', 'accounts'))
    run = bundle['run']
    timelines = bundle['plan_timelines']
    require(digest(bundle['timeline']) == digest(timelines[run['id']]), 'inconsistent_run_timeline')
    listed = run['trades_this_run']
    require(len(listed) == len(set(listed)) and set(listed) <= trades.keys()
            and all(trades[tid]['plan']['run'] == run['id'] for tid in listed), 'missing_run_trade')
    # A broad scan may post additional trades after its initial 'finished' event.
    finished = [e for e in timelines[run['id']] if e['stage'] == 'finished']
    if finished:
        count = finished[-1]['body']['paper_trades']
        if run.get('stream_observation'):
            later = {e['body']['trade_id'] for e in timelines[run['id']]
                     if e['seq'] > finished[-1]['seq'] and e['stage'] == 'ioc_inputs'}
            count += len(later)
        require(len(listed) == count, 'wrong_run_trade_count')
    journal = []
    checks, planned = {}, set()
    for rid, events in timelines.items():
        for event in events:
            require(event['run'] == rid, 'wrong_journal_run')
            if event['stage'] == 'planned':
                data = event['body']
                plan = plans[data['plan_id']]
                require(plan['run'] == rid and data['candidate'] == plan['candidate_id']
                        and type(data['diagnostic']) is bool
                        and data['diagnostic'] is plan['diagnostic'], 'wrong_planned_event')
                planned.add(plan['id'])
            if event['stage'] in ('execution_metadata', 'ioc_inputs', 'paper_execution',
                                  'synthetic_settlement', 'settlement_revision'):
                journal.append(event)
    require(len({e['seq'] for e in journal}) == len(journal), 'duplicate_posting')
    expected, initial, cash = {}, {}, {}
    consumed, revisions, terminals, summaries = set(), set(), set(), set()
    unverified = []
    for event in sorted(journal, key=lambda e: e['seq']):
        data, stage = event['body'], event['stage']
        if stage == 'execution_metadata':
            # Even an aborted plan can have a saved refresh, but never a dangling reference.
            pid, key = data['plan'], data['leg']
            market = bundle['execution_metadata'].get(data['market_ref'])
            require(pid in plans and plans[pid]['run'] == event['run'] and key in ('a', 'b')
                    and market and str(market['id']) == plans[pid][key], 'orphan_execution_metadata')
            require(not any(t['plan']['id'] == pid for t in expected.values()), 'late_execution_metadata')
            checks.setdefault(pid, []).append(event)
            continue
        tid = data['trade_id']
        plan = plans[trades[tid]['plan']['id']]
        require(plan['run'] == event['run'], 'wrong_plan_run')
        markets = [bundle['execution_metadata'][plan['metadata_snapshot_'+k]] for k in 'ab']
        if stage == 'ioc_inputs':
            require(tid not in expected and data['plan_id'] == plan['id'], 'duplicate_or_wrong_ioc')
            trade = replay_ioc(bundle, plan, data, markets, consumed)
            witness = preleg_witness(plan, trade, markets, data['times'], checks.get(plan['id']),
                                     bundle['execution_metadata'].get, plan['config'])
            require(digest(data['preleg']) == digest(witness), 'execution_metadata_mismatch')
            if trade['origin'] == 'live' and not witness:
                require(plan['id'] not in planned, 'missing_execution_metadata')
                unverified.append([tid, 'execution_metadata'])
            account = trade['account']
            cfg = plan['config']
            initial.setdefault(account, dec(cfg['paper_capital']))
            cash.setdefault(account, initial[account])
            prior = [t for t in expected.values() if t['account'] == account]
            locked = sum(reserve(t) for t in prior)
            peak = sum(t['unhedged_shares'] for t in prior) + trade['fills_a']['filled']
            require(trade['cash_spent'] <= dec(cfg['budget_per_trade'])
                    and trade['cash_spent'] + dec(plan['quote']['buffer']) + locked <= cash[account]
                    and peak <= dec(cfg['max_unhedged_shares']), 'paper_posting_limit')
            cash[account] -= trade['cash_spent']
            expected[tid] = trade
            if any(data['stops']):
                unverified.append([tid, 'external_stop_cause'])
            continue
        trade = expected[tid]
        account = trade['account']
        if stage == 'paper_execution':
            summary = dict(trade_id=tid, scenario=trade['scenario'], filled_a=trade['fills_a']['filled'],
                           filled_b=trade['fills_b']['filled'], exposure=trade['unhedged_shares'])
            require(tid not in summaries and digest(data) == digest(summary), 'execution_summary_mismatch')
            summaries.add(tid)
        elif stage == 'synthetic_settlement':
            cash[account] += apply_demo(trade, data)
        else:
            terminal = bundle['terminal_evidence'][data['evidence_id']]
            entry = apply_revision(trade, terminal, markets)
            key = entry['revision']
            require(digest(data) == digest(entry) == digest(bundle['settlement_revisions'][key]),
                    'settlement_revision_mismatch')
            revisions.add(key)
            terminals.add(entry['evidence_id'])
            cash[account] += entry['cash_delta']
    require(revisions == bundle['settlement_revisions'].keys()
            and terminals == bundle['terminal_evidence'].keys(), 'orphan_settlement_evidence')
    require(expected.keys() == trades.keys() and cash.keys() == accounts.keys()
            and bundle['mark_inputs'].keys() <= trades.keys(), 'incomplete_paper_journal')
    for tid, trade in expected.items():
        apply_mark(bundle, trade, trades[tid], unverified)
        for key in sorted(trade.keys() | trades[tid].keys()):
            require(key in trades[tid] and key in trade and digest(trades[tid][key]) == digest(trade[key]),
                    'trade_does_not_reproduce:'+key)
    for account, row in accounts.items():
        require(set(row) == {'id','cash','initial','reserved_buffer','available_cash'}, 'unknown_account_fields')
        locked = sum(reserve(t) for t in expected.values() if t['account'] == account)
        require(dec(row['initial']) == initial[account] and dec(row['cash']) == cash[account]
                and dec(row['reserved_buffer']) == locked
                and dec(row['available_cash']) == cash[account]-locked, 'account_balance_mismatch')
    return dict(cash_checks=len(expected), replayed_revisions=len(revisions),
                replayed_marks=len(bundle['mark_inputs']), unverified_fields=unverified,
                unverified_metadata=['plans[].created_at', 'plans[].allocation', 'trades[].at (clock accuracy)',
                                     'ioc_inputs.stops (cause)', 'external source authenticity',
                                     'history outside the retained journal', 'administrative event payloads'],
                scope='Internal consistency only. Source authenticity, completeness outside the journal, '
                      'clock accuracy, administrative events and allocation metadata are unverified.')
