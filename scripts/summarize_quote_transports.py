"""Summarize paired observations and optionally replay recorded depth timing."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
import gzip
import json
import math
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.certificates import require_checked
from polyarb.continuous import DepthState
from polyarb.follow import observe
from polyarb.logic import deterministic_review
from polyarb.markets import rule_hash, token, tradable
from polyarb.pricing import Book
from polyarb.store import Store
from polyarb.util import Blocked, digest, epoch, load_config

PRICED = {'no_positive_size', 'positive_conditional_quote'}


def ndjson(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream]


def summarize(rows):
    counts = Counter(dict.fromkeys(('rest_priced','websocket_priced','rest_positive',
        'websocket_positive','both_priced','rest_only_priced','websocket_only_priced'),0))
    gaps = []
    for row in rows:
        rest, stream = (row['results'][arm] for arm in ('rest','websocket'))
        for arm, value in (('rest',rest),('websocket',stream)):
            if value['status'] != 'market_metadata_unavailable':
                counts[arm+'_metadata_usable'] += 1
            if 'ages' in value:
                counts[arm+'_with_two_parsed_books'] += 1
            if value['status'] in PRICED:
                counts[arm+'_priced'] += 1
            if value['status'] == 'positive_conditional_quote':
                counts[arm+'_positive'] += 1
        if rest['status'] in PRICED and stream['status'] in PRICED:
            counts['both_priced'] += 1
        elif rest['status'] in PRICED:
            counts['rest_only_priced'] += 1
        elif stream['status'] in PRICED:
            counts['websocket_only_priced'] += 1
        if (rest.get('methods') == ['POST /books']*2 and rest['receipt_gap']==0
                and rest['status']=='asynchronous_books'):
            counts['asynchronous_rest_from_same_response'] += 1
        if 'ages' in rest and 'ages' in stream:
            counts['both_arms_have_timestamps'] += 1
            if all(abs(a-b)<.001 for a,b in zip(rest['ages'],stream['ages'])):
                counts['both_arms_same_exchange_timestamps'] += 1
            if 'exchange_gap' in rest:
                gaps.append(rest['exchange_gap'])
    return dict(observations=len(rows),counts=dict(counts),median_paired_rest_exchange_skew=median(gaps) if gaps else None)


def synchronized_times(depth, ids, now, cfg):
    try:
        a,b=(depth.last_exchange[tid] for tid in ids)
        x,y=(depth.receipts[tid] for tid in ids)
    except KeyError:
        return False
    age=cfg['max_book_age_seconds']
    skew=cfg['max_book_skew_seconds']
    return (all(0<=now-r<=age for r in (x,y)) and all(now-t<=age for t in (a,b))
            and a-x<=2 and b-y<=2 and abs(a-b)<=skew and abs(x-y)<=skew)


def prior_constraints(directory):
    result=defaultdict(list)
    for row in Store.readonly(directory).all('book',4096):
        if row.get('origin')=='live' and row.get('method') in ('POST /books','GET /book'):
            result[str(row['raw']['asset_id'])].append({**row,'snapshot_id':digest(row)})
    return result


def event_result(depth, now, left, right, cfg, constraints, *, evidence=None):
    bound={}
    oldest=now
    try:
        for market,side in ((left,'no'),(right,'yes')):
            require_checked(market,now,cfg)
            tradable(market,now)
            tid=token(market,side)
            earlier=[r for r in constraints[tid] if r['received_at']<=now]
            if not earlier:
                raise Blocked('no_pre_event_rest_constraints')
            record=max(earlier,key=lambda r:r['received_at'])
            book=Book.parse(record,market,side)
            if not 0 <= book.received-book.sent <= cfg['max_request_latency_seconds']:
                raise Blocked('constraint_request_latency')
            oldest=min(oldest,book.received,epoch(market['_fetched_at']))
            bound[tid]=record
        if deterministic_review(left,right,now)['status']!='proven':
            raise Blocked('no_current_independent_proof')
        result=observe(('event',left,right,oldest),depth.capture(bound),now,cfg,sources=bound)
        if evidence is not None:
            evidence.update(checked_at=now,refs=result.get('refs'),constraints=result.get('constraints'))
            best=result.get('best')
            if best:
                for name in ('quantity','gross_floor','spend','buffer','net_floor','common_depth','skew_seconds'):
                    evidence[name]=str(best[name])
                for leg in ('a','b'):
                    evidence[leg]={k:str(best[leg][k]) for k in ('notional','fees')}
        return result['status']
    except Blocked as error:
        return str(error)


def frozen_rows(report, rows):
    """Keep the predeclared window on both clocks. Reject unequal or repeated checks."""
    pairs = set(map(tuple,report['pairs']))
    duration = report['planned_seconds']
    start = epoch(report['started'])
    if not pairs or len(pairs) != len(report['pairs']) or duration <= 0:
        raise ValueError('invalid cohort')
    seen = defaultdict(set)
    accepted = []
    previous = (-1, -1)
    for row in rows:
        wall, elapsed = epoch(row['at'])-start, row['elapsed_seconds']
        if not all(math.isfinite(v) and v >= 0 for v in (wall,elapsed)):
            raise ValueError('invalid time')
        if wall < previous[0] or elapsed < previous[1]:
            raise ValueError('reversed clock')
        previous = wall, elapsed
        if max(wall,elapsed) >= duration:
            continue
        pair = tuple(row['pair'])
        key = epoch(row['at'])
        if pair not in pairs or pair in seen[key]:
            raise ValueError('duplicate or unenrolled pair')
        seen[key].add(pair)
        accepted.append(row)
    if any(group != pairs for group in seen.values()):
        raise ValueError('incomplete round')
    if len(seen) > math.ceil(duration / report['interval_seconds']):
        raise ValueError('check budget exceeded')
    return accepted


def paired_detail(pairs, eligible, periodic, hits):
    out = []
    for a,b in pairs:
        keys = {(i,a,b) for i in eligible}
        priced = {k for k in keys if hits.get(k) in PRICED}
        regular = keys & periodic
        out.append(dict(pair=[a,b], control=a==b, eligible=len(keys),
                        periodic=len(regular) if keys else None,
                        event=len(priced) if keys else None,
                        gained=len(priced-regular) if keys else None,
                        lost=len(regular-priced) if keys else None,
                        untriggered=len(keys-hits.keys()),
                        event_status=dict(Counter(hits[k] for k in keys if k in hits))))
    return out


def event_timing(directory, report, rows, cfg, *, heldout=False):
    """Max one quote check per pair and adjacent periodic interval."""
    meta=ndjson(directory/'metadata.ndjson')
    samples=sorted({row['at'] for row in rows})
    if not samples or not meta:
        raise Blocked('no_matching_timing_evidence')
    moments=[epoch(at) for at in samples]
    eligible={}
    for i, at in enumerate(moments):
        if i==0 or not 0 < at-moments[i-1]<=2*report['interval_seconds']:
            continue
        previous=moments[i-1]
        older=[m for m in meta if epoch(m['received_at'])<=previous]
        if not older:
            continue
        last=older[-1]
        if any(previous<epoch(m['received_at'])<=at for m in meta) or at-epoch(last['received_at'])>cfg['catalog_ttl_seconds']:
            continue
        eligible[i]=last['markets']

    enrolled={}
    for wave in meta:
        for mid,market in wave['markets'].items():
            if isinstance(market,dict):
                enrolled.setdefault(mid,rule_hash(market))
    constraints=prior_constraints(directory)
    tape=[]
    for part in (directory/'websocket'/'tape').glob('*.jsonl.gz'):
        with gzip.open(part,'rt') as data:
            tape.extend(json.loads(line) for line in data)
    def timestamp(row):
        return epoch(row['received_at'] if row['kind']=='events' else row['at'])
    tape.sort(key=lambda row:(timestamp(row),row['tape_session'],row['seq']))

    hits={}
    receipts=[]
    depth=None
    active=None
    processed=0
    for item in tape:
        if item['kind']=='subscription':
            active=item['connection_session']
            depth=DepthState(item['tokens'],check_sequences=True)
            depth.reset(active)
        elif item['kind']=='gap' and active==item['connection_session']:
            depth=None
        elif item['kind']=='events' and depth and active==item['connection_session']:
            now=timestamp(item)
            try:
                depth.ingest(item['events'],now,dict(tape_session=item['tape_session'],seq=item['seq']))
            except (Blocked,KeyError,ValueError):
                depth=None
                continue
            i=bisect_left(moments,now)
            if i not in eligible or not any(event.get('event_type') in ('book','price_change') for event in item['events']):
                continue
            processed+=1
            for a,b in report['pairs']:
                left,right=(eligible[i].get(m) for m in (a,b))
                if not isinstance(left,dict) or not isinstance(right,dict):
                    continue
                if (rule_hash(left),rule_hash(right))!=(enrolled[a],enrolled[b]):
                    continue
                key=(i,a,b)
                ids=(token(left,'no'),token(right,'yes'))
                if heldout and not any(depth.receipts.get(tid)==now for tid in ids):
                    continue
                if key not in hits and synchronized_times(depth,ids,now,cfg):
                    receipt=dict(pair=[a,b],index=i,decision_end=moments[i],
                                 observed_at=now,connection=active,trigger=item['seq'],
                                 rule_hashes=[enrolled[a],enrolled[b]])
                    hits[key]=event_result(depth,now,left,right,cfg,constraints,evidence=receipt)
                    if heldout:
                        receipts.append(dict(receipt,status=hits[key]))

    periodic=set()
    for row in rows:
        i=bisect_left(moments,epoch(row['at']))
        ws=row['results']['websocket']
        if i in eligible and ws['status'] in PRICED:
            periodic.add((i,*row['pair']))
    event_priced={key for key,status in hits.items() if status in PRICED}
    for row in receipts:
        row['periodic_priced']=(row['index'],*row['pair']) in periodic
    return {'event_receipts': receipts, 'scope':'offline replay of retained public depth events and prior REST constraints',
            'eligible_pair_intervals':len(eligible)*len(report['pairs']),
            'by_pair':paired_detail(report['pairs'],eligible,periodic,hits),
            'depth_frames_checked':processed,'event_quote_attempts':len(hits),'event_outcomes':dict(Counter(hits.values())),
            'periodic_strict_quotes':len(periodic),'paired_added_quotes':len(event_priced-periodic),
            'paired_lost_quotes':len(periodic-event_priced)}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--timing-replay',action='store_true')
    parser.add_argument('--heldout',action='store_true',
                        help='Freeze time and enrollment, split controls, require updates to the pair.')
    args=parser.parse_args()
    report=json.loads((args.directory/'summary.json').read_text())
    if 'ended' not in report:
        parser.error('The source experiment must be closed.')
    rows=ndjson(args.directory/'rounds.ndjson')
    if args.heldout:
        original=len(rows)
        rows=frozen_rows(report,rows)
        stats={'records_outside_window':original-len(rows),
               'scheduled_per_pair':math.ceil(report['planned_seconds']/report['interval_seconds']),
               'strata':[]}
        for pair in report['pairs']:
            cohort=[r for r in rows if r['pair']==pair]
            stats['strata'].append(dict(pair=pair,control=pair[0]==pair[1],
                stats=summarize(cohort) if cohort else None,
                statuses={k:dict(Counter(r['results'][k]['status'] for r in cohort))
                          for k in ('rest','websocket')}))
    else:
        stats=summarize(rows)
    if args.timing_replay:
        stats['timing_replay']=event_timing(args.directory,report,rows,report['config'] if 'config' in report else load_config(),heldout=args.heldout)
    print(json.dumps(stats,indent=2))
