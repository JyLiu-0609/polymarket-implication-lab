"""Enumerate a saved Workbench quantity grid locally without requests or writes."""
import argparse
from collections import Counter
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.util import Blocked, dumps
from polyarb.workbench import History


def enumerate_grid(row):
    """Separate arithmetic check of the saved optimizer. Only use verified rows."""
    cfg = row['config']
    step = D(cfg['quantity_step'])
    total = int(D(cfg['max_shares']) // step)
    if total > 200_000 or total <= 0 or step <= 0:
        raise ValueError('quantity grid outside audit budget')
    legs = []
    for mid, record in zip((row['a'], row['b']), row['records'], strict=True):
        info = row['markets'][mid]
        raw = record['raw']
        rate = D(str(info['feeSchedule']['rate'])) if info['feesEnabled'] else D(0)
        # A fractional level remainder cannot be transferred to another price.
        levels = sorted((D(str(a['price'])), int(D(str(a['size'])) // step)) for a in raw['asks'])
        legs.append((D(str(raw['min_order_size'])), D(str(info['orderMinSize'])), rate, levels))
    minimum = maximum = best_size = best_net = None
    counts = Counter()
    budget = D(cfg['budget_per_trade'])
    fixed, reserve = D(cfg['fixed_cost']), D(cfg['buffer_per_pair'])
    for units in range(1, total + 1):
        shares = units * step
        spend = D(0)
        reason = None
        for min_shares, min_cash, rate, levels in legs:
            if shares < min_shares:
                reason = 'below_minimum_shares'
                break
            left = units
            cost = D(0)
            fees = D(0)
            for price, depth in levels:
                taken = min(left, depth)
                value = taken * step * price
                cost += value
                fees += (value * rate * (1-price) * 10000).to_integral_value(rounding=ROUND_CEILING) / 10000
                left -= taken
                if not left:
                    break
            if left or cost < min_cash:
                reason = 'insufficient_ask_depth' if left else 'below_minimum_cash'
                break
            spend += cost + fees
        capital = spend + fixed + shares * reserve
        if reason is None and capital > budget:
            reason = 'over_budget'
        if reason:
            counts[reason] += 1
            continue
        net = shares - capital
        counts['priced'] += 1
        minimum = minimum or shares
        maximum = shares
        if best_net is None or net > best_net:
            best_size, best_net = shares, net
    grid, best = row['result']['grid'], row['result']['best']
    if (minimum != D(grid['feasible_min']) or maximum != D(grid['feasible_max'])
            or counts['priced'] != grid['feasible_count'] or best_net != D(best['net_floor'])):
        raise ValueError('stored optimum or quantity bounds disagree with enumeration')
    return dict(steps=total, outcomes=dict(counts), step=step, minimum=minimum,
                maximum=maximum, first_maximizer=best_size, net_floor=best_net)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    parser.add_argument('study', nargs='+', help='saved study ID')
    args = parser.parse_args()
    history = History(args.workspace.resolve()/'workbench.sqlite3')
    for ident in args.study:
        row = history.read(ident)
        if row.get('result') is None:
            raise Blocked('no_archived_price')
        print(dumps(dict(study=ident, decision=row['decided_at'], grid=enumerate_grid(row))))


if __name__ == '__main__':
    main()
