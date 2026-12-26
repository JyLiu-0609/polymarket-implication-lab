"""Summarize paired observations and optionally replay recorded depth timing."""
import argparse
from bisect import bisect_left
from decimal import Decimal
from collections import Counter, defaultdict
import gzip
from heapq import heappop, heappush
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


def timing_failures(depth, ids, now, cfg):
    try:
        exchange = tuple(depth.last_exchange[tid] for tid in ids)
        receipt = tuple(depth.receipts[tid] for tid in ids)
    except KeyError:
        return {'missing_book'}
    age=cfg['max_book_age_seconds']
    skew=cfg['max_book_skew_seconds']
    flags=set()
    for leg,stamp,arrived in zip(('a','b'),exchange,receipt):
        if arrived > now or stamp-arrived > 2:
            flags.add('clock_'+leg)
        if now-stamp > age or now-arrived > age:
            flags.add('stale_'+leg)
    if abs(exchange[0]-exchange[1]) > skew:
        flags.add('exchange_skew')
    if abs(receipt[0]-receipt[1]) > skew:
        flags.add('receipt_skew')
    return flags


def synchronized_times(depth, ids, now, cfg):
    return not timing_failures(depth, ids, now, cfg)


class DepthDiagnostics:
    """Count observed states and ask changes without changing the quote policy."""
    def __init__(self):
        self.flags=defaultdict(set)
        self.synced=set()
        self.synced_signatures=defaultdict(set)
        self.relevant_frames=Counter()
        self.ask_changes=Counter()
        self.last={}
        self.gaps=0
        self.invalid_frames=0

    def reset(self):
        self.last.clear()

    def record(self,key,depth,ids,now,flags):
        pair=key[1:]
        self.flags[key].update(flags)
        if not flags:
            self.synced.add(key)
        if not any(depth.receipts.get(tid)==now for tid in ids):
            return
        self.relevant_frames[pair]+=1
        if any(tid not in depth.cache for tid in ids):
            return
        signature=tuple(tuple(sorted((Decimal(level['price']),Decimal(level['size']))
                        for level in depth.cache[tid]['asks'])) for tid in ids)
        if pair in self.last and self.last[pair]!=signature:
            self.ask_changes[pair]+=1
        self.last[pair]=signature
        if not flags:
            self.synced_signatures[pair].add(signature)

    def report(self,pairs,eligible,hits):
        rows=[]
        for left,right in pairs:
            pair=(left,right)
            keys={(i,*pair) for i in eligible}
            observed=keys & self.flags.keys()
            synced=keys & self.synced
            blockers=Counter(flag for key in observed-synced for flag in self.flags[key])
            rows.append(dict(pair=list(pair),control=left==right,eligible_intervals=len(keys),
                observed_intervals=len(observed),without_observed_frame=len(keys-observed),
                with_synchronized_book_seen=len(synced),
                failed_intervals_by_flag=dict(sorted(blockers.items())),
                reached_quote_gate=sum(key in hits for key in keys),
                relevant_updates=self.relevant_frames[pair],
                changed_ask_ladder_updates=self.ask_changes[pair],
                distinct_synchronized_ask_ladders=len(self.synced_signatures[pair])))
        return dict(scope='observed in recorded frames; flags may overlap; ask changes are not opportunities',
                    stream_gaps=self.gaps,invalid_frames=self.invalid_frames,by_pair=rows)


def prior_constraints(directory):
    result=defaultdict(list)
    for row in Store.readonly(directory).all('book',4096):
        if row.get('origin')=='live' and row.get('method') in ('POST /books','GET /book'):
            result[str(row['raw']['asset_id'])].append({**row,'snapshot_id':digest(row)})
    return result


def event_result(depth, now, left, right, cfg, constraints, *, evidence=None, signal_at=None):
    bound={}
    oldest=now
    constraints_at=now if signal_at is None else signal_at
    try:
        for market,side in ((left,'no'),(right,'yes')):
            require_checked(market,now,cfg)
            tradable(market,now)
            tid=token(market,side)
            earlier=[r for r in constraints[tid] if r['received_at']<=constraints_at]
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



def fixed_control(plan, report, rows):
    """Audit a closed control against every preregistered pair and minute."""
    if not report.get('ended'):
        raise ValueError('wait for a terminal transport control summary')
    interval=plan['interval']
    planned=plan['seconds']//interval
    ids={case['market'] for case in plan['cases']}
    if (planned!=report['planned_rounds'] or interval!=report['interval_seconds']
            or plan['seconds']!=report['planned_seconds']
            or {(mid,mid) for mid in ids}!=set(map(tuple,report['pairs']))):
        raise ValueError('summary and plan disagree on the planned cohort')
    cases={mid:{} for mid in sorted(ids)}
    for row in rows:
        a,b=row['pair']
        slot=row['slot']
        if (a!=b or a not in cases or type(slot) is not int or not 0<=slot<planned
                or slot in cases[a] or not slot*interval<=row['elapsed_seconds']<(slot+1)*interval
                or set(row['results'])!={'rest','websocket'}):
            raise ValueError('invalid or duplicate recorded case-slot')
        cases[a][slot]=row

    strata={}
    for mid,slots in cases.items():
        if len(slots)!=report['rounds']:
            raise ValueError('summary and ledger disagree on observed case-slots')
        cohort=list(slots.values())
        entry=summarize(cohort)
        strata[mid]=dict(entry,planned=planned,unobserved=planned-len(cohort),
                         statuses={arm:dict(Counter(row['results'][arm]['status'] for row in cohort))
                                   for arm in ('rest','websocket')})
    return dict(study=plan.get('study'),outcome=report['outcome'],planned_slots_per_market=planned,
                started=report.get('started'),ended=report['ended'],
                elapsed_seconds=report.get('elapsed_seconds'),wall_seconds=report.get('wall_seconds'),
                warmup=report.get('warmup'),observed_slots=report['rounds'],markets=strata)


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


def one_check_policy(periodic_status, triggered_status):
    """Use the first trigger, or the endpoint when no trigger used the slot.

    Never fall back after a failed pricing check. A rejected size or stale
    constraint still consumed the trigger budget.
    """
    periodic_priced={key for key,status in periodic_status.items() if status in PRICED}
    used={key:triggered_status.get(key,status) for key,status in periodic_status.items()}
    priced={key for key,status in used.items() if status in PRICED}
    pair_rows=[]
    for pair in sorted({key[1:] for key in used}):
        keys={key for key in used if key[1:]==pair}
        pair_rows.append(dict(pair=list(pair),control=pair[0]==pair[1],slots=len(keys),
            periodic_priced=len(keys & periodic_priced),policy_priced=len(keys & priced),
            gained=len(keys & (priced-periodic_priced)),lost=len(keys & (periodic_priced-priced)),
            triggered_checks=len(keys & triggered_status.keys()),
            policy_positive=sum(used[k]=='positive_conditional_quote' for k in keys),
            periodic_positive=sum(periodic_status[k]=='positive_conditional_quote' for k in keys)))
    return dict(policy='first synchronized relevant update, else the scheduled endpoint',
                slots=len(used),triggered_checks=len(used.keys() & triggered_status.keys()),
                scheduled_fallbacks=len(used.keys()-triggered_status.keys()),
                periodic_priced=len(periodic_priced),policy_priced=len(priced),
                gained=len(priced-periodic_priced),lost=len(periodic_priced-priced),by_pair=pair_rows)



def eligible_intervals(rows, meta, report, cfg):
    """Only compare between nearby samples with unchanged, current metadata."""
    slots={}
    for row in rows:
        stamp=epoch(row['at'])
        slot=row.get('slot')
        if stamp in slots and slots[stamp]!=slot:
            raise ValueError('sample legs disagree on the fixed slot')
        slots[stamp]=slot
    moments=sorted(slots)
    eligible={}
    for i,at in enumerate(moments[1:],1):
        previous=moments[i-1]
        before,after=slots[previous],slots[at]
        if before is not None or after is not None:
            if before is None or after!=before+1:
                continue
        if not 0<at-previous<=2*report['interval_seconds']:
            continue
        older=[m for m in meta if epoch(m['received_at'])<=previous]
        if not older:
            continue
        last=older[-1]
        if any(previous<epoch(m['received_at'])<=at for m in meta) or at-epoch(last['received_at'])>cfg['catalog_ttl_seconds']:
            continue
        eligible[i]=last['markets']
    return moments,eligible


def event_timing(directory, report, rows, cfg, *, heldout=False, diagnose=False, delay_ms=0, decision_depth='pinned'):
    """Max one quote check per pair and adjacent periodic interval."""
    if type(delay_ms) is not int or not 0<=delay_ms<=5000 or delay_ms and not heldout:
        raise ValueError('decision delay requires heldout replay and 0–5000 ms')
    if decision_depth not in ('pinned','latest') or not delay_ms and decision_depth!='pinned':
        raise ValueError('a delayed decision is required to use the latest depth')
    meta=ndjson(directory/'metadata.ndjson')
    if not rows or not meta:
        raise Blocked('no_matching_timing_evidence')
    moments,eligible=eligible_intervals(rows,meta,report,cfg)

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
    pending=[]
    reserved=set()
    too_late=set()
    diagnostics=DepthDiagnostics() if diagnose else None
    depth=None
    active=None
    processed=0

    def finish(key,receipt,status):
        hits[key]=status
        if heldout:
            receipts.append(dict(receipt,status=status))

    def resolve_before(at):
        while pending and pending[0][0]<at:
            due,key,seen_depth,token_ids,refs,left,right,receipt=heappop(pending)
            if depth is not seen_depth:
                status='trigger_stream_interrupted'
            else:
                replaced=tuple(depth.refs.get(tid) for tid in token_ids)!=refs
                receipt['depth_replaced']=replaced
                if replaced and decision_depth=='pinned':
                    status='trigger_depth_replaced'
                else:
                    status=event_result(depth,due,left,right,cfg,constraints,evidence=receipt,
                                        signal_at=receipt['observed_at'])
            finish(key,receipt,status)

    for item in tape:
        if pending:
            resolve_before(timestamp(item))
        if item['kind']=='subscription':
            active=item['connection_session']
            depth=DepthState(item['tokens'],check_sequences=True)
            depth.reset(active)
            if diagnostics:
                diagnostics.reset()
        elif item['kind']=='gap' and active==item['connection_session']:
            depth=None
            if diagnostics:
                diagnostics.gaps+=1
                diagnostics.reset()
        elif item['kind']=='events' and depth and active==item['connection_session']:
            now=timestamp(item)
            try:
                depth.ingest(item['events'],now,dict(tape_session=item['tape_session'],seq=item['seq']))
            except (Blocked,KeyError,ValueError):
                depth=None
                if diagnostics:
                    diagnostics.invalid_frames+=1
                    diagnostics.reset()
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
                flags=timing_failures(depth,ids,now,cfg)
                if diagnostics:
                    diagnostics.record(key,depth,ids,now,flags)
                if heldout and not any(depth.receipts.get(tid)==now for tid in ids):
                    continue
                if key in reserved or key in hits or flags:
                    continue
                due=now+delay_ms/1000
                if due>moments[i]:
                    too_late.add(key)
                    continue
                receipt=dict(pair=[a,b],index=i,decision_end=moments[i],
                             observed_at=now,connection=active,trigger=item['seq'],
                             rule_hashes=[enrolled[a],enrolled[b]])
                if not delay_ms:
                    finish(key,receipt,event_result(depth,now,left,right,cfg,constraints,evidence=receipt))
                    continue
                receipt['decision_due']=due
                reserved.add(key)
                refs=tuple(depth.refs.get(tid) for tid in ids)
                heappush(pending,(due,key,depth,ids,refs,left,right,receipt))

    if pending:
        resolve_before(math.nextafter(timestamp(tape[-1]),math.inf))
    for _,key,_,_,_,_,_,receipt in pending:
        finish(key,receipt,'trigger_observation_ended')

    periodic_status={}
    for row in rows:
        i=bisect_left(moments,epoch(row['at']))
        ws=row['results']['websocket']
        if i in eligible:
            periodic_status[i,*row['pair']]=ws['status']
    periodic={key for key,status in periodic_status.items() if status in PRICED}
    event_priced={key for key,status in hits.items() if status in PRICED}
    for row in receipts:
        row['periodic_priced']=(row['index'],*row['pair']) in periodic
    return {**({'depth_diagnostics':diagnostics.report(report['pairs'],eligible,hits)} if diagnostics else {}),
            **({'one_check_policy':one_check_policy(periodic_status,hits)} if heldout else {}),
            **({'decision_delay_ms':delay_ms,'decision_depth':decision_depth,
                'late_signals_kept_endpoint':len(too_late-reserved)} if delay_ms else {}),
            'event_receipts': receipts, 'scope':'offline replay of retained public depth events and prior REST constraints',
            'eligible_pair_intervals':len(eligible)*len(report['pairs']),
            'by_pair':paired_detail(report['pairs'],eligible,periodic,hits),
            'depth_frames_checked':processed,'event_quote_attempts':len(hits),'event_outcomes':dict(Counter(hits.values())),
            'periodic_strict_quotes':len(periodic),'paired_added_quotes':len(event_priced-periodic),
            'paired_lost_quotes':len(periodic-event_priced)}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--timing-replay',action='store_true')
    parser.add_argument('--fixed-control',action='store_true',help='Validate all preregistered pair slots and account for unobserved slots.')
    parser.add_argument('--depth-diagnostics',action='store_true',help='Attribute timing failures and identical ask updates in the replay.')
    parser.add_argument('--heldout',action='store_true',
                        help='Freeze time and enrollment, split controls, require updates to the pair.')
    parser.add_argument('--decision-delay-ms',type=int,default=0,
                        help='Stress the trigger with a fixed delay on the same recorded books')
    parser.add_argument('--decision-depth',choices=('pinned','latest'),default='pinned',
                        help='At the delayed deadline, require original depth or price the latest observed depth')
    args=parser.parse_args()
    if args.decision_depth=='latest' and not args.decision_delay_ms:
        parser.error('--decision-depth latest requires --decision-delay-ms')
    if args.decision_delay_ms and (not 0<args.decision_delay_ms<=5000 or not (args.heldout and args.timing_replay)):
        parser.error('--decision-delay-ms requires --heldout --timing-replay and 1–5000 ms')
    if args.depth_diagnostics and not args.timing_replay:
        parser.error('--depth-diagnostics requires --timing-replay')
    report=json.loads((args.directory/'summary.json').read_text())
    if 'ended' not in report:
        parser.error('The source experiment must be closed.')
    rows=ndjson(args.directory/'rounds.ndjson')
    control=None
    if args.fixed_control:
        plan=json.loads((args.directory/'plan.json').read_text())
        control=fixed_control(plan,report,rows)
    if args.heldout and rows:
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
    if control is not None:
        stats['fixed_control']=control
    if args.timing_replay and rows:
        stats['timing_replay']=event_timing(args.directory,report,rows,report['config'] if 'config' in report else load_config(),heldout=args.heldout,diagnose=args.depth_diagnostics,delay_ms=args.decision_delay_ms,decision_depth=args.decision_depth)
    print(json.dumps(stats,indent=2))
