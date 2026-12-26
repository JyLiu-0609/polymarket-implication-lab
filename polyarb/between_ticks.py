"""Counterfactual timing only. No re-pricing, interpolation or trading authority."""
from bisect import bisect_right
from collections import Counter, defaultdict
from itertools import groupby
import math

from .health import coverage_interval
from .observation_window import require, TIMING


def _states(trace,tokens,conn):
    """Treat all changes from one frame as atomic, in recorded acceptance order."""
    current = {}
    last = {}
    for seq,group in groupby(trace,key=lambda k:k[3]):
        frame = [k for k in group if k[0]==conn and k[-1] in tokens]
        if not frame:
            continue
        at = trace[frame[0]][1]
        for key in frame:
            ex,rx = trace[key]
            require(math.isfinite(ex) and math.isfinite(rx) and at==rx and ex-rx<=2
                    and ex>=last.get(key[-1],-math.inf),'invalid_frame_clock')
            current[key[-1]] = key
            last[key[-1]] = ex
        if len(current)==2:
            yield at,tuple(current[t] for t in tokens)


def compare(trace,ticks,pairs,age,skew):
    # Import here so the replay of existing single-tick receipts stays independent.
    from .follow_clocks import classify
    by_connection = defaultdict(dict)
    previous = (0,-math.inf)
    for key,(_,rx) in trace.items():
        require(key[3]>=previous[0] and math.isfinite(rx) and rx>=previous[1],
                'nonchronological_trace')
        by_connection[key[0]][key] = trace[key]
        previous = key[3],rx
    missed = Counter()
    counts = Counter()
    request_rows = []
    # A second of co-observation in two pairs contributes two pair-seconds.
    seconds = 0.
    streams = {tick['stream'].get('connection_session') for tick in ticks}
    rows = [{r['id']:r for r in tick['rows']} for tick in ticks]
    for cid,tokens in pairs.items():
        require(len(set(tokens))==2,'missing_leg')
        timelines = {}
        for conn in streams:
            if conn:
                changes = list(_states(by_connection[conn],tokens,conn))
                timelines[conn] = ([x[0] for x in changes],changes)
        observations = []
        for i,(left,right) in enumerate(zip(ticks,ticks[1:])):
            elapsed,gap = coverage_interval(left,right,2)
            conn = left['stream'].get('connection_session')
            if gap or not conn or not all(t['stream'].get('connection_healthy') is True for t in (left,right)):
                missed[gap or 'unverified_connection']+=1
                continue
            clocks,states = timelines[conn]
            start,end = left['at'],right['at']
            lo,hi = bisect_right(clocks,start),bisect_right(clocks,end)
            # Requiring both original endpoints also rejects a replay which
            # sees an earlier frame that the live poll had not yet processed.
            def valid(k,at):
                return classify([trace[ref] for ref in states[k][1]],at,age,skew)=='within_limits'
            def matched(pos,tick,n):
                row = rows[n][cid]
                if not pos or not (row['synchronized'] or row['status'] in TIMING):
                    return False
                refs = tuple((conn,x['file'],x['tape_session'],x['seq'],tid)
                             for x,tid in zip(row['refs'],tokens,strict=True))
                return refs==states[pos-1][1] and valid(pos-1,tick['at'])==row['synchronized']
            if not matched(lo,left,i) or not matched(hi,right,i+1):
                missed['missing_or_unmatched_endpoint']+=1
                continue
            # Only current state can trigger. No knowledge of future updates or success.
            decision = end
            fired = False
            for k in range(lo,hi):
                at = clocks[k]
                if at<end and valid(k,at):
                    decision = min(at+0.100,end)
                    fired = True
                    break
            periodic = rows[i+1][cid]['synchronized']
            early = valid(bisect_right(clocks,decision)-1,decision)
            observations.append([i+2,periodic,early,fired,decision<end])
            seconds+=elapsed
            counts.update(intervals=1,periodic=int(periodic),earlier=int(early),triggered=int(fired),
                          advanced=int(decision<end),wins=int(early and not periodic),losses=int(periodic and not early))
        if observations:
            base = any(r[1] for r in observations)
            policy = any(r[2] for r in observations)
            counts.update(matched_requests=1,periodic_requests=int(base),earlier_requests=int(policy),
                          added_requests=int(policy and not base),lost_requests=int(base and not policy))
        request_rows.append(dict(id=cid,checks=observations))
    possible = (len(ticks)-1)*len(pairs)
    require(counts['intervals']+sum(missed.values())==possible,'unaccounted_intervals')
    return dict(state='matched' if counts['intervals'] else 'unknown',delay_ms=100,
                possible=possible,intervals=counts['intervals'],matched_requests=counts['matched_requests'],
                excluded=dict(missed),pair_seconds=round(seconds,6),rows=request_rows,
                **{k:counts[k] if counts['intervals'] else None for k in
                   ('periodic','earlier','triggered','advanced','wins','losses',
                    'periodic_requests','earlier_requests','added_requests','lost_requests')})
