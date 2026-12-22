"""Offline second implementation for the fixed demo. No engine calculation imports."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from copy import deepcopy
from decimal import Decimal as D, ROUND_CEILING
from itertools import product
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def check(condition, message):
    if not condition:
        raise ValueError(message)


def cli(args, expect_success=True):
    env = {k:v for k,v in os.environ.items() if not k.startswith(('PYTHON','POLYARB','LLM_'))}
    done = subprocess.run([sys.executable, '-m', 'polyarb', *args], cwd=root, env=env,
                          text=True, capture_output=True)
    output = done.stdout + done.stderr
    if expect_success:
        check(done.returncode == 0, output[-500:])
    else:
        check(done.returncode != 0 and 'trade_does_not_reproduce:' in output, output[-500:])


def sweep(raw, limit, qty, fraction, rate, sell=False):
    quantity = cash = D(0)
    key = 'bids' if sell else 'asks'
    for price, size in sorted([(D(x['price']), D(x['size'])) for x in raw[key]], reverse=sell):
        if not sell and price > limit:
            break
        taken = min(qty-quantity, D(int(size*fraction*100))/100)
        if taken <= 0:
            continue
        fee = (taken*price*(1-price)*rate*10000).to_integral_value(rounding=ROUND_CEILING)/10000
        cash += taken*price + (-fee if sell else fee)
        quantity += taken
    return quantity, cash


def oracle(b):
    check(len(b['trades']) == len(b['accounts']) == 2, 'incomplete demo')
    for trade in b['trades']:
        p = trade['plan']
        qty = D(p['quantity'])
        fraction = D('.5') if trade['scenario'] == 'conservative' else D(1)
        q, spend = [], D(0)
        for k in 'ab':
            raw = b['books'][trade['execution_snapshot_'+k]]['raw']
            rate = D(b['execution_metadata'][p['metadata_snapshot_'+k]]['feeSchedule']['rate'])
            taken, cost = sweep(raw, D(p['limit_'+k]), qty, fraction, rate)
            check(D(trade['fills_'+k]['filled']) == taken, 'fill')
            q.append(taken)
            qty = taken
            spend += cost
        check(D(trade['cash_spent']) == spend, 'cash_spent')
        check(D(trade['paired_shares']) == min(q), 'paired')
        scenarios = {(i,j): q[0]*(1-i)+q[1]*j for i in (0,1) for j in (0,1)}
        check({(r['A'],r['B']):D(r['payout']) for r in trade['payoff_table']} == scenarios, 'payoffs')
        floor = min(scenarios[k] for k in ((0,0),(0,1),(1,1)))
        credit = reserve = realized = D(0)
        if fraction == 1:
            credit = scenarios[0,0]
            realized = credit-spend
            floor = D(0)
            check(D(trade['settlement']['payout']) == credit and realized == D('1.905'), 'demo credit')
        else:
            reserve = D('.005')*D(p['quantity'])+D('.02')
            inputs = b['mark_inputs'][trade['id']]
            value = sum(sweep(r['raw'], None, size, D(1), D('.01'), True)[1]
                        for r, size in zip(inputs['books'], q, strict=True))
            check(value-spend == D(trade['mark_pnl']) == D('-.7396'), 'liquidation')
        check(D(trade['conditional_pending_payout_floor']) == floor, 'floor')
        check(D(trade['realized_pnl']) == realized, 'realized')
        check(D(trade['unhedged_shares']) == abs(q[0]-q[1]), 'exposure')
        ledger = next(row for row in b['accounts'] if row['id'] == trade['account'])
        check(D(ledger['cash']) == 1000-spend+credit, 'balance')
        check(D(ledger['available_cash']) == 1000-spend+credit-reserve, 'free cash')


def check_readiness():
    # Only import the function under test and its schedule factory.
    sys.path.insert(0, str(root))
    from polyarb.worker import schedule, score
    plan = schedule(100, 86400, 300, 60)
    row = dict(slot=5, at=1600, published=1700, stream=dict(state='completed'))
    ages = (-1, 0, 1, 29, 30, 31, 1601)
    cases = product((-1, 0, 12, 13), ages, ages, ('running', 'stopped'), (0, 1), (1700, 1701, 1702))
    counts = [0, 0, 0, 0]
    for beat, receipt, exchange, state, priced, deadline in cases:
        pulse = dict(at=1701-beat, state=state,
                     last_book_success=dict(at=1701-receipt, latest_exchange_at=1701-exchange),
                     latest_tick=dict(at=1700, pairs=priced, receipt_at=1701-receipt,
                                      latest_exchange_at=1701-exchange, priceable_until=deadline))
        answer = score(plan, [row], pulse, 1701)
        alive = beat in (0, 12) and state == 'running'
        ready = alive and receipt in (0, 1, 29, 30) and exchange in (0, 1, 29, 30)
        priced_now = ready and bool(priced) and deadline == 1702
        actual = tuple(answer[k] for k in ('worker_alive','market_data_ready','ready','quote_priceable'))
        check(actual == (alive, ready, ready, priced_now), str(pulse))
        counts = [a+b for a, b in zip(counts, (1, alive, ready, priced_now))]
    print('PASS readiness matrix (total, alive, intake, priceable)', counts)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'evidence.json'
        options = ['--data-dir',tmp]
        cli([*options,'demo'])
        cli([*options,'export','--demo','--out',str(path)])
        cli([*options,'verify-export',str(path)])
        b = json.loads(path.read_text())
        oracle(b)
        print('PASS independent demo depth, payouts, fee ceilings, marks and account cash')
        for keys in ('paired_shares', 'unhedged_shares', 'realized_pnl', 'fills_a.filled'):
            changed = deepcopy(b)
            item = changed['trades'][0]
            *prefix, final = keys.split('.')
            for field in prefix:
                item = item[field]
            item[final] = 999999
            del changed['manifest']
            raw = json.dumps(changed, sort_keys=True, separators=(',',':'), ensure_ascii=False)
            changed['manifest'] = hashlib.sha256(raw.encode()).hexdigest()
            path.write_text(json.dumps(changed))
            cli([*options,'verify-export',str(path)], False)
        print('PASS all four resealed mutations rejected by the CLI at business checks')


if __name__ == '__main__':
    main()
    check_readiness()
