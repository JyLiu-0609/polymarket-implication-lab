"""Recompute saved S1 decisions and trace each selected book to the public tape.

Offline developer check. It verifies recorded decisions, not missing feed events,
first trigger optimality, or an independent approval.
"""
import argparse
from collections import defaultdict
from math import isfinite
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.continuous import DepthState
from polyarb.depth_observation import DepthObservation
from polyarb.markets import rule_hash, token
from polyarb.pricing import Book, fresh
from polyarb.store import Store
from polyarb.util import Blocked, digest, epoch
from scripts.observe_orbit_shadow import check, eligible_signal, load_plan, summarize


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def evidence(store, reference):
    record=store.get('book',reference)
    require(record is not None and digest(record)==reference,'book evidence missing or changed')
    return record


def ref_key(ref):
    return ref['file'],ref['tape_session'],ref['seq']


def reconcile_tape(directory, pending, constraints, observe=None):
    state=DepthState(constraints,check_sequences=True)
    with_expected_errors=set()
    verified=0
    sequence={}
    last_receipt=float('-inf')
    for file in sorted((directory/'websocket'/'tape').glob('*.jsonl.gz')):
        with gzip.open(file,'rt') as source:
            for entry in map(json.loads,source):
                kind,conn=entry['kind'],entry['connection_session']
                if observe is not None:
                    require(kind in ('subscription','events','gap'),'unexpected tape entry')
                    session=entry['tape_session']
                    require(entry['seq']==sequence.get(session,0)+1,'tape sequence missing or out of order')
                    sequence[session]=entry['seq']
                    stamp=epoch(entry['received_at'] if kind=='events' else entry['at'])
                    require(isfinite(stamp) and stamp>=last_receipt,'tape receipt time decreases')
                    last_receipt=stamp
                if kind=='subscription':
                    state.reset(conn)
                elif kind=='gap':
                    state.reset()
                    with_expected_errors.discard(conn)
                elif kind=='events':
                    require(state.connection==conn,'event outside its subscription')
                    ref=dict(file=file.name,tape_session=entry['tape_session'],seq=entry['seq'])
                    try:
                        state.ingest(entry['events'],entry['received_at'],ref)
                    except Blocked:
                        require(ref_key(ref) not in pending,'decision cites an invalid frame')
                        with_expected_errors.add(conn)
                        continue
                    if observe is not None:
                        observe(state, ref, entry['received_at'])
                    if ref_key(ref) in pending:
                        books=state.capture(constraints)
                        for record in pending.pop(ref_key(ref)).values():
                            require(books.get(record['raw']['asset_id'])==record,'book differs from raw tape')
                            verified+=1
    require(not pending,'decision cites a missing frame')
    require(not with_expected_errors,'tape ends before a rejected frame is accounted for')
    if observe is not None:
        require(sequence,'no recorded tape')
    return verified


def require_slots(plan,rows,outcome,allow_partial):
    expected=[(slot,tuple(case['pair'])) for slot in range(plan['seconds']//plan['interval'])
              for case in plan['cases']]
    actual=[(r['slot'],tuple(r['pair'])) for r in rows]
    if outcome=='closed':
        require(actual==expected,'missing, duplicate or out of order slots')
    else:
        require(allow_partial and outcome in ('clock_discontinuity','emergency_stop'),
                'window did not complete')
        require(len(actual)<len(expected) and len(actual)%len(plan['cases'])==0
                and actual==expected[:len(actual)],'invalid interrupted slot prefix')
    return len(expected)


def audit(directory,allow_partial=False,*,depth_attribution=False):
    plan=load_plan(directory/'plan.json')
    runner=Path(__file__).with_name('observe_orbit_shadow.py')
    require(sha256(runner.read_bytes()).hexdigest()==plan['implementation_sha256'],'runner differs from frozen plan')
    cfg=json.loads((directory/'config.json').read_text())
    summary=json.loads((directory/'summary.json').read_text())
    window=json.loads((directory/'window.json').read_text())
    require((window['planned_seconds'],window['interval_seconds'])==(plan['seconds'],plan['interval']),
            'window differs from plan')
    start=epoch(window['started_at'])
    rows=[json.loads(line) for line in (directory/'decisions.ndjson').read_text().splitlines()]
    planned=require_slots(plan,rows,summary['outcome'],allow_partial)
    store=Store.readonly(directory)
    setup=store.get('shadow','setup')
    pairs={}
    constraints={}
    for case in plan['cases']:
        pair=':'.join(case['pair'])
        if setup['admission'][pair]!='admitted':
            continue
        markets=[setup['markets'][mid] for mid in case['pair']]
        for m,rule in zip(markets,case['rules']):
            require(rule_hash(m)==rule and {str(e['id']) for e in m['events']}=={case['event']},
                    'market rules or event changed')
        pins=setup['cases'][pair]
        tokens=tuple(token(m,side) for m,side in zip(markets,('no','yes')))
        legs={t:{**evidence(store,ref),'snapshot_id':ref} for t,ref in zip(tokens,pins['constraints'])}
        constraints.update(legs)
        pairs[pair]=dict(markets=markets,proof=pins['proof'],constraints=legs,oldest=min(
            *(epoch(m['_fetched_at']) for m in markets),*(r['received_at'] for r in legs.values())))
    pending=defaultdict(dict)
    checked=0
    no_book=0
    for row in rows:
        pair=':'.join(row['pair'])
        closing=start+(row['slot']+1)*plan['interval']
        require(abs(epoch(row['close_at'])-closing)<.000001,'slot close differs from plan')
        scheduled,policy=(row['decisions'][name] for name in ('scheduled','policy'))
        require(scheduled['source']=='scheduled','invalid scheduled decision')
        require(policy==scheduled or policy['source']=='trigger' and policy['attempted'],
                'invalid fallback or trigger')
        for result in [scheduled] if policy==scheduled else [scheduled,policy]:
            snapshots=result.get('book_snapshots',[])
            if not result['attempted']:
                require(not snapshots and result['status'] in (setup['admission'][pair],'scheduled_capture_gap')
                        and result['status']!='admitted','unexpected unattempted decision')
                no_book+=1
                continue
            when=result['checked_at']
            if result['source']=='trigger':
                require(closing-plan['interval']<=when<closing,'trigger outside its slot')
            else:
                require(abs(when-closing)<.000001,'scheduled check outside its slot')
            runtime=pairs[pair]
            legs={record['raw']['asset_id']:record for record in (evidence(store,r) for r in snapshots)}
            require(not snapshots or len(snapshots)==2 and set(legs)==set(runtime['constraints']),
                    'wrong book pair')
            if result['source']=='trigger':
                require(eligible_signal(legs,runtime['constraints'],closing-plan['interval'],when,cfg),
                        'recorded trigger is not eligible')
            for reference,record in zip(snapshots,legs.values()):
                pending[ref_key(record['tape_ref'])][reference]=record
            actual=check(pair,runtime,{'records':legs},when,cfg,EvidenceReader(store),result['source'])
            require(digest(actual)==digest(result),'decision differs from recomputation')
            checked+=bool(snapshots)
            no_book+=not snapshots
    recalculated=summarize(plan,rows)
    require(all(recalculated[k]==summary[k] for k in recalculated),'aggregate differs from ledger')
    trace=ReceiptAudit(start,plan['interval'],rows,pairs,cfg) if depth_attribution else None
    frames=reconcile_tape(directory,pending,constraints,trace)
    result=dict(outcome=summary['outcome'],planned_pair_intervals=planned,
                pair_intervals=len(rows),missing_pair_intervals=planned-len(rows),
                decisions_recomputed_from_books=checked,
                decisions_without_book_evidence=no_book,distinct_book_records_matched_to_tape=frames,
                totals=recalculated['totals'])
    if trace is not None:
        result['depth_attribution']=trace.report()
    return result


class ReceiptAudit:
    def __init__(self,start,interval,rows,pairs,cfg):
        self.start,self.interval,self.pairs,self.cfg=start,interval,pairs,cfg
        self.slots={(row['slot'],':'.join(row['pair'])) for row in rows}
        self.triggers={(row['slot'],':'.join(row['pair'])) for row in rows
                       if row['decisions']['policy']['source']=='trigger'}
        self.frames=set()
        self.signals=set()
        self.observations={pair:DepthObservation(runtime['constraints'],cfg['max_book_age_seconds'])
                           for pair,runtime in pairs.items()}

    def __call__(self,depth,ref,receipt):
        if receipt < self.start:
            return
        slot=int((receipt-self.start)//self.interval)
        for pair,runtime in self.pairs.items():
            key=(slot,pair)
            trace=self.observations[pair]
            if key not in self.slots or not trace.observe(depth,ref):
                continue
            self.frames.add(key)
            records=depth.capture(runtime['constraints'])
            ids=runtime['constraints']
            if not all(t in records for t in ids):
                trace.states['waiting_for_depth']+=1
                continue
            try:
                books=[Book.parse(records[t],market,side)
                       for t,market,side in zip(ids,runtime['markets'],('no','yes'))]
                fresh(books,receipt,self.cfg)
            except Blocked as failure:
                trace.states[str(failure)]+=1
                continue
            trace.states['timely_depth']+=1
            if eligible_signal(records,ids,self.start+slot*self.interval,receipt,self.cfg):
                self.signals.add(key)

    def report(self):
        return {pair:dict(trace.report(),
                          completed_windows=sum(p==pair for _,p in self.slots),
                          windows_with_relevant_updates=sum(p==pair for _,p in self.frames),
                          windows_with_sync_cue=sum(p==pair for _,p in self.signals),
                          windows_with_recorded_trigger=sum(p==pair for _,p in self.triggers),
                          windows_with_cue_without_recorded_trigger=sum(p==pair for _,p in self.signals-self.triggers))
                for pair,trace in self.observations.items()}


class EvidenceReader:
    def __init__(self,store):
        self.store=store

    def evidence(self,kind,record):
        ref=digest(record)
        require(kind=='book' and evidence(self.store,ref)==record,'recomputed record missing')
        return ref


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--allow-partial',action='store_true',help='audit only the interrupted prefix')
    parser.add_argument('--depth-attribution',action='store_true',
                        help='attribute timing checks to received depth frames in completed windows')
    args=parser.parse_args()
    print(json.dumps(audit(args.directory,args.allow_partial,depth_attribution=args.depth_attribution),indent=2))
