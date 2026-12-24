"""Compare time limits on existing, verified quote checks. Offline, no book or model calls."""
import gzip
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1]/'data'/'abc_development.json.gz'
FIXTURE_SHA256 = 'e3a93ae3285914e9bfcad0719513c3e0c770cd870b15f2095d07da8aa0f14faf'
MODES = ('periodic', 'trigger')
WINDOW = 60
DEADLINES = (5, 15, 30, 45, WINDOW)
PRICED = {'no_positive_size', 'positive_conditional_quote'}


def validated_rows(rows):
    """Keep unverified ticks in the cost count, but give them no observation credit."""
    if not rows:
        raise ValueError('no quote requests')
    for row in rows:
        rest = row['rest']
        for mode in MODES:
            previous = -1
            for check in row.get(mode, []):
                at = check['at']
                if (type(at) not in (int, float) or not math.isfinite(at)
                        or not 0 <= at <= WINDOW or at <= previous):
                    raise ValueError('invalid check chronology')
                previous = at
        for check in (rest, *(c for mode in MODES for c in row.get(mode, []))):
            if (check['priced'] is not (check['status'] in PRICED)
                    or check['positive'] is not (check['status']=='positive_conditional_quote')):
                raise ValueError('inconsistent quote outcome')
    return rows


def replay(rows, mode, deadline):
    recovered, outcomes = set(), Counter()
    totals = Counter()
    for key,row in enumerate(rows):
        rest = row['rest']
        observed = []
        for check in row.get(mode, []):
            if check['at'] > deadline:
                break
            totals['attempted_checks'] += 1
            if check['status'] != 'unverified_tick':
                totals['verified_outcome_checks'] += 1
                observed.append(check)
        any_price = any(check['priced'] for check in observed)
        qualifies = rest['positive'] or any(check['positive'] for check in observed)
        totals['qualified_requests'] += qualifies
        if rest['priced']:
            continue
        if any_price:
            recovered.add(key)
            outcomes[rest['status']] += 1
        elif observed:
            totals['initially_blocked_checked_no_price'] += 1
        else:
            totals['initially_blocked_no_verified_check'] += 1
    stats = {name:totals[name] for name in
             ('attempted_checks', 'verified_outcome_checks', 'initially_blocked_checked_no_price',
              'initially_blocked_no_verified_check', 'qualified_requests')}
    return recovered, dict(stats,recovered=len(recovered),recovered_by_initial_status=dict(outcomes))


def study(rows, deadlines=DEADLINES):
    if (not deadlines or any(type(t) is not int or not 0<t<=WINDOW for t in deadlines)
            or tuple(sorted(set(deadlines)))!=tuple(deadlines)):
        raise ValueError('invalid follow-up deadlines')
    rows = validated_rows(rows)
    initial = sum(row['rest']['priced'] for row in rows)
    reference, _ = replay(rows,'periodic',WINDOW)
    cutoffs = []
    for deadline in deadlines:
        arms, recovered_by_mode = {}, {}
        for mode in MODES:
            recovered, stats = replay(rows,mode,deadline)
            recovered_by_mode[mode] = recovered
            arms[mode] = dict(stats,priced_requests=initial+len(recovered),
                              lost_vs_full_periodic=len(reference-recovered),
                              gained_vs_full_periodic=len(recovered-reference))
        trigger, periodic = (recovered_by_mode[mode] for mode in ('trigger','periodic'))
        cutoffs.append(dict(deadline_since_follow_start_seconds=deadline,arms=arms,
                            trigger_vs_periodic=dict(gained=len(trigger-periodic),lost=len(periodic-trigger))))
    return dict(requests=len(rows),initial_priced=initial,
                initial_blocked=len(rows)-initial,
                initial_block_reasons=dict(Counter(row['rest']['status'] for row in rows
                                                   if not row['rest']['priced'])),
                no_follow_window=dict(Counter(row['excluded'] for row in rows if 'excluded' in row)),
                cutoffs=cutoffs)


def main():
    raw = FIXTURE.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=FIXTURE_SHA256:
        raise ValueError('changed ABC development sample')
    fixture = json.loads(gzip.decompress(raw))
    output = study(fixture['observations'])
    output.update(scope=fixture['scope'], fixture_sha256=FIXTURE_SHA256,
                  kind='historical_development_replay',
                  limitations=[
                      'Cutoffs use recorded periodic observations or existing simulated coalesced message checks.',
                      'Recorded checks at or before a cutoff only. No quote is carried between checks.',
                      'A checked failure or lack of a check leaves profitability unknown.',
                      'Retained development rounds only. Observations are quote requests, not new directions or fills.',
                  ])
    print(json.dumps(output,ensure_ascii=False,indent=2,sort_keys=True))


if __name__=='__main__':
    main()
