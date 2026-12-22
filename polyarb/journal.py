"""Public activity digest. Only calendar fields and numeric aggregates leave the store."""
from datetime import date, datetime, timedelta

from .survey import report, TAIPEI
from .util import epoch


def render(store, end=None, days=7):
    today=datetime.now(TAIPEI).date()
    last=date.fromisoformat(end) if end else today
    if not 1<=days<=31 or last>today:
        raise ValueError('expected 1 to 31 days ending no later than today')
    lines=['# Orbit · Research activity','',
           'Real public quotes, simulated orders only. Dates use Taipei time. '
           'The last snapshot time marks the latest completed round in the sample. '
           'Gaps are unobserved. An empty day gives no evidence about profitability.','',
           '| Day | Last snapshot | Rounds | Verified stream seconds | Rounds with zero seconds | New market IDs | New groups | First pairs | Revisit requests | Priced requests |',
           '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    outcomes=['','## Rule and price checks','',
              '| Day | Detailed rounds | First pairs priced | Stale requests | Out of sync | Qualified pairs | Conservative paired fills¹ | Codex calls | Nominations | Reviews |',
              '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    costs=['','## What survived the costs?','',
           '| Day | Instrumented rounds | Requests | Priced | Positive before fees | Positive after fees | Meets reserve and profit target | Priority revisits | Priced priority revisits |',
           '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    def row(table, stamp, *values):
        table.append('| '+stamp+' | '+' | '.join('—' if v is None else f'{int(v):,}' for v in values)+' |')
    for offset in range(days):
        current=last-timedelta(days=offset)
        d=report(store,current.isoformat(),activity=True)
        old=d.get('legacy',{})
        stamp=str(current)+(' (partial)' if current==today else '')
        if d['rounds'] or old:
            at=max(epoch(v) for v in (d['end'],old.get('last_snapshot')) if v)
            clock=datetime.fromtimestamp(at,TAIPEI).strftime('%H:%M:%S')
            groups=None if old and old['new_groups'] is None else d['new_groups']+old.get('new_groups',0)
            seconds=d['covered_seconds']+old.get('covered_seconds',0)
            prefix=f"{stamp} | {clock} | {d['rounds']+old.get('rounds',0)} | {seconds:,.3f}"
            row(lines,prefix,d['zero_seconds'],d['new_markets']+old.get('new_markets',0),groups,
                d['first']+old.get('first',0),d['repeats']+old.get('repeats',0),
                d['valid_requests']+old.get('valid_requests',0))
        else:
            row(lines,stamp+' | No sample',0,None,None,None,None,None,None,None)
        if d['rounds'] or d['codex_slots']:
            blocked=d['blocked_requests']
            metrics=[d['first_priced'],blocked.get('stale_book',0),blocked.get('asynchronous_books',0),
                     d['positive'],d['paired']] if d['rounds'] else [None]*5
            row(outcomes,stamp,d['rounds'],*metrics,d['codex_calls'],d['codex_nominated'],d['codex_reviews'])
        if 'price_stages' in d:
            p=d['price_stages']
            row(costs,stamp,*(p.get(k,0) for k in ('rounds','requests','priced','gross','after_fees',
                                                   'qualified','priority_requests','priority_priced')))
    return '\n'.join(lines+[
        '', 'A new group can contain many thresholds. First pairs count once across the local archive, '
        'regardless of direction. Priced requests include revisits. Stream seconds require consecutive '
        'healthy samples on one connection. A REST snapshot can still be usable during a stream gap.'
        ]+outcomes+[
        '', '¹ Distinct pairs with both legs filled in a conservative simulation at the required margin. '
        'Settlement is still pending at observation time. Early rounds with only aggregate counters '
        'appear in the first table. Model counts include separate comparison studies.'
        ]+costs+[
        '', 'Only rounds with saved cost breakdowns appear here. One request contributes once per stage '
        'if any feasible size on its final saved curve passes. Priority revisits use indicative prices '
        'for scheduling. Every decision requires actual sell orders on both books.',
        '', 'See [the maintenance guide](MAINTENANCE.md) for the command and publication checks.'
        ])
