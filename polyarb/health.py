"""Connection liveness is distinct from depth freshness and process liveness."""
from __future__ import annotations
import json
import math
from collections import Counter
from .util import Blocked,epoch

HEARTBEAT_MAX_AGE=35


def stream_live(status,now):
    if status.get('state')!='connected':
        return False
    try:
        age=float(now)-epoch(status.get('updated_at'))
        return math.isfinite(age) and -2<=age<=HEARTBEAT_MAX_AGE
    except (Blocked,TypeError,ValueError):
        return False


def stream_status(status,now):
    """Derive health without advancing a recorded receipt or exchange timestamp."""
    result=dict(status);result['connection_healthy']=stream_live(status,now)
    if status.get('state')=='connected':
        if status.get('error'):
            result.setdefault('last_error',status['error'])
        if result['connection_healthy']:
            result['error']=None
        else:
            result.update(state='heartbeat_stale',transport_state='connected',error='stream_heartbeat_stale')
    return result


def coverage_interval(previous,current,interval=10):
    """Credit only adjacent, live endpoints within the same evidenced connection."""
    if previous is None:
        return 0.,'first_sample'
    delta=current['at']-previous['at']
    if previous['session']!=current['session']:
        return 0.,'process_session_changed'
    if not math.isfinite(delta) or not 0<delta<=2*interval:
        return 0.,'sampling_gap_or_clock_change'
    a,b=previous['stream'],current['stream']
    if not stream_live(a,previous['at']) or not stream_live(b,current['at']):
        return 0.,'stale_stream_heartbeat'
    if a.get('connection_session') and b.get('connection_session'):
        same=a['connection_session']==b['connection_session']
    elif all(k in x for x in (a,b) for k in ('connections','reconnects')):
        same=(a['connections'],a['reconnects'])==(b['connections'],b['reconnects'])
    else:
        return 0.,'connection_identity_unknown'
    return (delta,None) if same else (0.,'connection_changed_between_samples')


def audit_coverage(rows,interval=10):
    """Recompute from immutable ticks; never rewrite or increase legacy credit."""
    previous=None;legacy=validated=0.;deductions=Counter();rejected=0
    for raw in rows:
        row=dict(raw);body=row.get('body',{})
        current={'at':row['at'],'session':row['session'],
                 'stream':json.loads(body) if isinstance(body,str) else body}
        recorded=float(row['covered'])
        if not math.isfinite(recorded) or recorded<0:
            deductions['invalid_legacy_credit']+=0;rejected+=1;previous=current;continue
        allowed,reason=coverage_interval(previous,current,interval)
        credit=min(recorded,allowed)
        legacy+=recorded;validated+=credit
        if recorded>credit:
            deductions[reason or 'legacy_credit_exceeds_elapsed']+=recorded-credit
            rejected+=1
        previous=current
    return {'legacy_seconds':legacy,'validated_seconds':validated,
            'excluded_seconds':legacy-validated,'excluded_intervals':rejected,
            'deductions_seconds':dict(deductions),'method':'wall_clock_heartbeat_at_both_endpoints_and_same_connection_v2'}
