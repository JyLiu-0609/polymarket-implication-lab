"""Evidence-only timeline for a measurement. Never infer a user action from a gap."""
import argparse
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.store import Store
from polyarb.util import Blocked, epoch, utc
from polyarb.worker import score
from polyarb.supervision import failure_class, classify


def power_intervals(lines):
    """Match completed system sleep/wake spans. Wake Requests are not wakes."""
    start = None
    spans = []
    for line in lines:
        parts = line.split()
        if len(parts)<6 or parts[3] not in ('Sleep','Wake','DarkWake'):
            continue
        try:
            at = datetime.strptime(' '.join(parts[:3]),'%Y-%m-%d %H:%M:%S %z').timestamp()
        except ValueError:
            continue
        if parts[3]=='Sleep' and 'Entering Sleep state' in line:
            start = at
        elif start is not None and parts[4]!='Requests' and re.match(r'(Dark)?Wake (from|to) ', ' '.join(parts[4:])):
            if start < at:
                spans.append((start,at))
            start = None
    return spans


def overlap(lo,hi,spans):
    if spans is None:
        return None
    length = 0
    for a,b in sorted(spans):
        if a>=hi:
            break
        length += max(0,min(b,hi)-max(lo,a))
        lo = max(lo,b)
    return round(length,3)


def audit(directory, spans=None):
    with Store.readonly(directory).snapshot() as s:
        plan = s.get('worker','plan')
        if not plan:
            raise Blocked('unknown_measurement')
        pulse = s.get('worker','pulse',{})
        rows = sorted(s.all('measurement_slot',plan['slots']+1),key=lambda r:r['slot'])
        now = time.time()
        r = score(plan,rows,pulse,now)
        clocks = s.all('clock_anomaly',plan['scheduled_seconds'])
        issues = []
        phases = Counter()
        errors = Counter()
        unknown_transport_slots = []
        for v in rows:
            stream = v.get('stream',{})
            phases[stream.get('state','no_publication')]+=1
            if 'transport_errors' in v:
                errors.update(v['transport_errors'])
            else:
                events = s.timeline(v['run']) if v.get('run') else []
                if not events:
                    unknown_transport_slots.append(v['slot'])
                errors.update(failure_class(e['body'].get('error','')) for e in events if e['stage']=='http_error')
            if v.get('failure') or v['slot'] in r['late_publications'] or stream.get('state')!='completed':
                issues.append(dict(slot=v['slot'], delay=round(v['at']-plan['start']-v['slot']*plan['period'],3),
                                   evidence=failure_class(v['failure']) if v.get('failure') else None,
                                   last_phase=v.get('last_phase'), stream=stream.get('state'),
                                   exit_code=v.get('exit_code'), published=bool(v.get('published'))))
    gaps=[]
    for g in r['gaps_over_15_minutes']:
        gaps.append(dict(start=g['start'],end=g['end'],seconds=round(g['seconds'],3),
                         sleep_overlap_seconds=overlap(epoch(g['start']),epoch(g['end']),spans),
                         errors=sorted({failure_class(f) for f in g['observations']})))
    keys=('state','worker_alive','scheduled_wall_seconds','elapsed_wall_seconds','actual_runtime_seconds',
          'requested_observation_seconds','verified_observation_seconds','priceable_seconds',
          'coverage_of_request','coverage_of_full_wall','complete_rounds','unpublished_slots',
          'late_publications','failure_classes','clock_anomalies','permanent_blockers','counts',
          'launch_delay_max_seconds','max_remaining_coverage','last_valid_pair_at','last_book_success')
    elapsed_slots = int(r['elapsed_wall_seconds']//plan['period'])
    return dict(as_of=utc(now), start=utc(plan['start']),end=utc(plan['end']),
                cutoff_reached=now>=plan['end'],original_code=plan['code_id'],
                transport_errors_retained=errors, transport_unknown_slots=unknown_transport_slots,
                results={k:r[k] for k in keys}, streams=phases, slot_findings=issues, gaps=gaps,
                elapsed_missing_slots=[i for i in r['missing_slots'] if i<elapsed_slots],
                clock_without_deltas=r['clock_anomalies']-len(clocks),
                delta_evidence=Counter(classify(c['wall_delta'], c['monotonic_delta'],
                    ['sleep_overlap'] if overlap(c['start'],c['end'],spans) else []) for c in clocks),
                matched_sleep_seconds=overlap(plan['start'], min(plan['end'],now),spans))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('directory',type=Path)
    p.add_argument('--mac-power',action='store_true',help='read only matched spans, discard raw log')
    args=p.parse_args()
    spans=None
    if args.mac_power:
        logs=subprocess.run(['pmset','-g','log'],capture_output=True,text=True,timeout=45,check=True)
        spans=power_intervals(logs.stdout.splitlines()) or None
        del logs
    print(json.dumps(audit(args.directory,spans),indent=2,sort_keys=True))
