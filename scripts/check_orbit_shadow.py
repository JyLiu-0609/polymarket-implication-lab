"""Recompute saved S1 decisions and trace each selected book to the public tape.

Offline developer check. It verifies recorded decisions, not missing feed events,
first trigger optimality, or an independent approval.
"""
import argparse
import base64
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
from polyarb.ledger import code_version
from polyarb.markets import rule_hash, token
from polyarb.logic import deterministic_review
from polyarb.pricing import Book, fresh
from polyarb.store import Store
from polyarb.rule_documents import MAX_BYTES
from polyarb.trial_rule_approval import approve_trial_proof, assess, curated_reviews, trial_approvals
from polyarb.util import Blocked, digest, epoch
from scripts.observe_orbit_shadow import (
    MAX_ENDPOINT_LAG, check, eligible_signal, load_plan, renewed_inputs, summarize, use_recapture,
)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def evidence(store, reference):
    record=store.get('book',reference)
    require(record is not None and digest(record)==reference,'book evidence missing or changed')
    return record


def ref_key(ref):
    return ref['file'],ref['tape_session'],ref['seq']


def reconcile_tape(directory, pending, constraints, observe=None, *, constraint_versions=None):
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
                        for record in pending.pop(ref_key(ref)).values():
                            tid=record['raw']['asset_id']
                            if constraint_versions is None:
                                source=constraints[tid]
                            else:
                                source=constraint_versions.get(record['constraints_source_snapshot'])
                                require(source is not None and source['raw']['asset_id']==tid,
                                        'unbound constraint version')
                            books=state.capture({tid:source})
                            require(books.get(tid)==record,'book differs from raw tape')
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
        require(allow_partial and outcome in ('clock_discontinuity','emergency_stop','watch_paused','stream_constraints_changed','stream_terminal_failure'),
                'window did not complete')
        require(len(actual)<len(expected) and len(actual)%len(plan['cases'])==0
                and actual==expected[:len(actual)],'invalid interrupted slot prefix')
    return len(expected)



def runtimes(plan,receipt,store,continued_at=None,*,approvals=None,cfg=None):
    pairs={}
    for case in plan['cases']:
        pair=':'.join(case['pair'])
        if receipt['admission'].get(pair)!='admitted':
            continue
        markets=[receipt['markets'][mid] for mid in case['pair']]
        for m,rule in zip(markets,case['rules']):
            require(rule_hash(m)==rule and {str(e['id']) for e in m['events']}=={case['event']},
                    'market rules or event changed')
        pins=receipt['cases'][pair]
        if approvals is not None:
            a,b=markets
            when=pins['proof']['certificate']['as_of']
            document=pins.get('rule_document')
            def attachment():
                encoded=(document or {}).get('pdf_base64','')
                require(0<len(encoded)<=4*((MAX_BYTES+2)//3),'missing or oversized archived rule document')
                return base64.b64decode(encoded,validate=True)
            proposed,rebuilt=assess(a,b,when,cfg,deterministic_review(a,b,when),
                                    clock=lambda:when,load_document=attachment,stopped=lambda:False)
            require(document==rebuilt and approve_trial_proof(proposed,a,b,when,approvals[pair])==pins['proof'],
                    'approved rule proof differs from its archived inputs')
            require(when<=continued_at,'approved rule proof is from the future')
        tokens=tuple(token(m,side) for m,side in zip(markets,('no','yes')))
        require(len(pins['constraints'])==len(tokens)==2,'missing constraint version')
        legs={t:{**evidence(store,ref),'snapshot_id':ref} for t,ref in zip(tokens,pins['constraints'])}
        stamps=[*(epoch(m['_fetched_at']) for m in markets),*(r['received_at'] for r in legs.values())]
        if continued_at is not None:
            require(max(stamps)<=continued_at,'renewal references a later market or book')
        pairs[pair]=dict(markets=markets,proof=pins['proof'],constraints=legs,oldest=min(stamps))
    return pairs


def measured_observation(result, legs, store, runtime, opening, closing, cfg, pending):
    measurement=result.get('observation')
    require(isinstance(measurement,dict),'missing decision observation')
    clocks=[measurement.get(key) for key in ('capture_started_at','captured_at',
                                              'pricing_started_at','pricing_finished_at')]
    require(all(type(t) in (int,float) and isfinite(t) for t in clocks),'invalid observation clock')
    began,captured,priced,finished=clocks
    when=result['checked_at']
    require(opening<=began<=captured<=when<=priced<=finished and captured<closing,
            'observation outside its slot or clocks out of order')
    require(all(record['received_at']<=captured for record in legs.values()),
            'book arrived after its recorded capture')
    if result['source']=='trigger':
        require(priced==when and priced<closing,'trigger measured after its registered deadline')
    for field,wall_seconds in (('capture_ms',captured-began),('pricing_ms',finished-priced)):
        measured=measurement.get(field)
        require(type(measured) in (int,float) and isfinite(measured) and measured>=0
                and abs(measured/1000-wall_seconds)<=MAX_ENDPOINT_LAG,'invalid measured duration')
    if result['source']=='scheduled':
        require('signal' not in measurement,'scheduled decision has a trigger receipt')
        return None
    cue=measurement.get('signal')
    require(isinstance(cue,dict),'missing trigger signal')
    captured_signal=cue.get('captured_at')
    duration=cue.get('to_recapture_ms')
    require(type(captured_signal) in (int,float) and isfinite(captured_signal)
            and opening<=captured_signal<=began and type(duration) in (int,float)
            and isfinite(duration) and duration>=0
            and abs(duration/1000-(captured-captured_signal))<=MAX_ENDPOINT_LAG,'invalid signal-to-capture clock')
    pins=cue.get('books')
    require(isinstance(pins,list) and len(pins)==2,'missing signal book pair')
    seen={r['raw']['asset_id']:r for r in (evidence(store,ref) for ref in pins)}
    require(set(seen)==runtime['constraints'].keys()
            and eligible_signal(seen,runtime['constraints'],opening,captured_signal,cfg),
            'recorded trigger signal was not eligible')
    replacement=sum(legs[tid]['tape_ref']!=r['tape_ref'] for tid,r in seen.items()) if legs else None
    require(cue.get('replaced_legs')==replacement,'recapture differs from replacement evidence')
    for ref,record in zip(pins,seen.values()):
        pending[ref_key(record['tape_ref'])][ref]=record
    return seen


def audit(directory,allow_partial=False,*,depth_attribution=False,runner_source=None,approval_source=None):
    plan=load_plan(directory/'plan.json')
    runner=runner_source or Path(__file__).with_name('observe_orbit_shadow.py')
    require(sha256(runner.read_bytes()).hexdigest()==plan['implementation_sha256'],'runner differs from frozen plan')
    cfg=json.loads((directory/'config.json').read_text())
    if 'config_digest' in plan:
        require(plan['config_digest']==digest(cfg),'configuration differs from frozen plan')
    summary=json.loads((directory/'summary.json').read_text())
    window=json.loads((directory/'window.json').read_text())
    require((window['planned_seconds'],window['interval_seconds'])==(plan['seconds'],plan['interval']),
            'window differs from plan')
    start=epoch(window['started_at'])
    rows=[json.loads(line) for line in (directory/'decisions.ndjson').read_text().splitlines()]
    planned=require_slots(plan,rows,summary['outcome'],allow_partial)
    store=Store.readonly(directory)
    setup=store.get('shadow','setup')
    cadence=plan.get('renew_every_slots')
    recapture=use_recapture(plan)
    if recapture:
        require(plan.get('pricing_code_id')==code_version(),'pricing code differs from the registered candidate')
    approvals=None
    archived=store.get('shadow','trial_approvals')
    if cadence or recapture or 'config_digest' in plan or archived is not None:
        require(plan.get('config_digest')==digest(cfg),'configuration differs from frozen plan')
        require(isinstance(archived,dict),'missing frozen independent rule approvals')
        approvals=trial_approvals(plan,curated_reviews(approval_source))
        require(approvals==archived,'unbound archived approval')
    initial=runtimes(plan,setup,store,start,approvals=approvals,cfg=cfg)
    pairs=initial
    constraints={t:r for runtime in initial.values() for t,r in runtime['constraints'].items()}
    versions={r['snapshot_id']:r for r in constraints.values()}
    admission=setup['admission']
    context='setup'
    retired=set()
    runtime_slots={}
    renewal_gaps=renewal_waves=0
    last_slot=None
    pending=defaultdict(dict)
    checked=0
    no_book=0
    for row in rows:
        pair=':'.join(row['pair'])
        slot=row['slot']
        closing=start+(slot+1)*plan['interval']
        gap=bool(cadence and slot and slot%cadence==0)
        if gap and slot!=last_slot:
            renewal_gaps+=1
            context=f'renewal:{slot}'
            activated=store.get('shadow',f'activation:{slot}')
            require(isinstance(activated,dict) and type(activated.get('attempted')) is bool,
                    'missing renewal activation')
            finished=activated['finished_at']
            require(isfinite(finished) and finished>=closing-plan['interval'],'invalid renewal time')
            attempted=activated['attempted']
            refreshed={}
            reasons={}
            receipt=store.get('shadow',context)
            if attempted:
                renewal_waves+=1
                require(receipt is not None,'missing renewal inputs')
                refreshed=runtimes(plan,receipt,store,finished,approvals=approvals,cfg=cfg)
                reasons=receipt['admission']
            else:
                require(receipt is None,'unattempted renewal has input evidence')
            pairs,reasons=renewed_inputs(initial,refreshed,reasons,retired,closing,
                                         finished if attempted else max(finished,closing+1))
            admission={**setup['admission'],**reasons}
            require(admission==activated['admission'],'renewal admission differs from recomputation')
            versions.update({r['snapshot_id']:r for runtime in pairs.values() for r in runtime['constraints'].values()})
        last_slot=slot
        if cadence:
            require(row.get('rule_context')==context,'decision assigned to the wrong renewal')
            if not gap and pair in pairs:
                runtime_slots[slot,pair]=pairs[pair]
        require(abs(epoch(row['close_at'])-closing)<.000001,'slot close differs from plan')
        scheduled,policy=(row['decisions'][name] for name in ('scheduled','policy'))
        require(scheduled['source']=='scheduled','invalid scheduled decision')
        if gap:
            require(policy==scheduled and not scheduled['attempted']
                    and scheduled['status']=='scheduled_renewal_gap','renewal slot counted a quote')
        require(policy==scheduled or policy['source']=='trigger' and policy['attempted'],
                'invalid fallback or trigger')
        for result in [scheduled] if policy==scheduled else [scheduled,policy]:
            snapshots=result.get('book_snapshots',[])
            if not result['attempted']:
                allowed=('scheduled_renewal_gap',) if gap else (admission[pair],'scheduled_capture_gap')
                require(not snapshots and result['status'] in allowed
                        and result['status']!='admitted','unexpected unattempted decision')
                no_book+=1
                continue
            when=result['checked_at']
            if result['source']=='trigger':
                require(closing-plan['interval']<=when<closing,'trigger outside its slot')
            else:
                require(abs(when-closing)<.000001,'scheduled check outside its slot')
            require(pair in pairs,'attempted decision without valid market inputs')
            runtime=pairs[pair]
            legs={record['raw']['asset_id']:record for record in (evidence(store,r) for r in snapshots)}
            require(not snapshots or len(snapshots)==2 and set(legs)==set(runtime['constraints']),
                    'wrong book pair')
            signal=None
            if recapture:
                signal=measured_observation(result,legs,store,runtime,closing-plan['interval'],closing,cfg,pending)
            else:
                require('observation' not in result,'trial did not register capture measurement')
                if result['source']=='trigger':
                    require(eligible_signal(legs,runtime['constraints'],closing-plan['interval'],when,cfg),
                            'recorded trigger is not eligible')
            for reference,record in zip(snapshots,legs.values()):
                pending[ref_key(record['tape_ref'])][reference]=record
            actual=check(pair,runtime,{'records':legs},when,cfg,EvidenceReader(store),result['source'],signal=signal)
            comparable={k:v for k,v in result.items() if k!='observation'}
            require(digest(actual)==digest(comparable),'decision differs from recomputation')
            checked+=bool(snapshots)
            no_book+=not snapshots
    recalculated=summarize(plan,rows)
    require(all(recalculated[k]==summary[k] for k in recalculated),'aggregate differs from ledger')
    if cadence and summary['outcome']=='closed':
        require((renewal_gaps,renewal_waves)==(summary['renewal_gap_slots'],summary['renewal_waves']),
                'renewal counts differ from ledger')
    trace=ReceiptAudit(start,plan['interval'],rows,initial,cfg,
                       runtime_slots=runtime_slots if cadence else None) if depth_attribution else None
    frames=reconcile_tape(directory,pending,constraints,trace,constraint_versions=versions if approvals is not None else None)
    result=dict(outcome=summary['outcome'],planned_pair_intervals=planned,
                pair_intervals=len(rows),missing_pair_intervals=planned-len(rows),
                decisions_recomputed_from_books=checked,
                decisions_without_book_evidence=no_book,distinct_book_records_matched_to_tape=frames,
                totals=recalculated['totals'])
    if cadence:
        result.update(renewal_gap_slots=renewal_gaps,renewal_waves=renewal_waves)
    if recapture:
        result['timing']=recalculated['timing']
    if trace is not None:
        result['depth_attribution']=trace.report()
    return result


class ReceiptAudit:
    def __init__(self,start,interval,rows,pairs,cfg,*,runtime_slots=None):
        self.start,self.interval,self.pairs,self.cfg=start,interval,pairs,cfg
        self.runtime_slots=runtime_slots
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
            if self.runtime_slots is not None:
                runtime=self.runtime_slots.get(key)
            if runtime is None or key not in self.slots or not trace.observe(depth,ref):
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
    parser.add_argument('--approval-source',type=Path,help='trusted registry extracted from a historical reviewed release')
    parser.add_argument('--runner-source',type=Path,help='archived runner source pinned by a historical plan')
    parser.add_argument('--allow-partial',action='store_true',help='audit only the interrupted prefix')
    parser.add_argument('--depth-attribution',action='store_true',
                        help='attribute timing checks to received depth frames in completed windows')
    args=parser.parse_args()
    print(json.dumps(audit(args.directory,args.allow_partial,depth_attribution=args.depth_attribution,runner_source=args.runner_source,
                           approval_source=args.approval_source),indent=2))
