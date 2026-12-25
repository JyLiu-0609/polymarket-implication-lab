"""Bound a single CLI measurement slot, without scheduling a second scan writer."""
import multiprocessing as mp
import time
from .store import Store
from .util import Blocked


def classify(wall, mono, evidence):
    if 'sleep_overlap' in evidence:
        return 'host_sleep_overlap'
    if wall < 0:
        return 'wall_reversed'
    if mono < 0 or abs(wall-mono) >= 2:
        return 'wall_monotonic_divergence'
    if max(wall, mono) > 12:
        return 'heartbeat_gap_unknown'
    return 'normal'


def failure_class(message):
    for needle, label in (('curl_transport_error:28', 'transport_timeout'),
                          ('curl_process_timeout', 'transport_timeout'),
                          ('timed out', 'transport_timeout'), ('HTTP 429', 'rate_limited'),
                          ('curl_transport_error:35', 'tls_failure'),
                          ('curl_transport_error:6', 'dns_failure'),
                          ('curl_transport_error:7', 'connect_failure')):
        if needle in message:
            return label
    if message in ('child_exit','cycle_deadline','control_stopped','storage_limit',
                   'clock_reversal','heartbeat_lost','worker_exception','empty_publication','late_start_no_full_window'):
        return message
    return 'unknown'


def stopped(store):
    return (store.get('control','emergency_stop',False)
            or store.get('control','watch',False) is not True)


def child(conn, path, cfg):
    from .scout import Scout
    store = Store(path)
    if stopped(store):
        conn.send(('done', None, 'control_stopped'))
        return

    class ObservedScout(Scout):
        def update(self, **changes):
            if 'stage' in changes:
                conn.send(('phase', changes['stage']))
            super().update(**changes)

    scout = ObservedScout(store, cfg)
    try:
        conn.send(('phase','scan'))
        summary = scout.cycle()
        conn.send(('done',summary['id'],None))
    except (OSError, ValueError) as exc:
        conn.send(('done',getattr(scout.store,'run',None),str(exc)[:160]))
    except Exception as exc:
        conn.send(('done',None,'worker_exception',type(exc).__name__))
    finally:
        scout.close()
        conn.close()


def supervise(store, cfg, deadline, row, *, target=child, heartbeat=None):
    """Only terminate this slot's own child. Always join it before advancing.

    Publication is transactional. Recover a committed pointer if the child exited
    between commit and acknowledgement. An uncommitted attempt is quarantined
    by the next scan lock. There is no automatic same-slot replay.
    """
    # The live witness belongs only to this child. A killed child cannot run
    # follow()'s cleanup. Clear it even on preflight refusal or supervisor error.
    store.put('connection', 'measurement_tick', None)
    try:
        return _supervise(store, cfg, deadline, row, target, heartbeat)
    finally:
        store.put('connection', 'measurement_tick', None)


def _supervise(store, cfg, deadline, row, target, heartbeat):
    if stopped(store):
        row['failure'] = 'control_stopped'
        return None
    start = time.time()
    if start >= deadline:
        row['failure'] = 'cycle_deadline'
        return None
    if deadline-start < cfg.get('discovery_stream_seconds', 0):
        # Record the missed slot at full weight; never shorten or spill into the next one.
        row['failure'] = 'late_start_no_full_window'
        return None
    previous = store.get('latest','run',{}).get('id')
    context = mp.get_context('spawn')
    rx, tx = context.Pipe(duplex=False)
    proc = context.Process(target=target, args=(tx, str(store.directory), cfg))
    began = time.monotonic()
    proc.start()
    tx.close()
    run = None
    done = False
    try:
        while True:
            now = time.time()
            if now < start:
                row['failure'] = 'clock_reversal'
                break
            if now >= deadline or time.monotonic()-began >= deadline-start:
                row['failure'] = 'cycle_deadline'
                break
            if heartbeat and not heartbeat.is_alive():
                row['failure'] = 'heartbeat_lost'
                break
            if stopped(store):
                row['failure'] = 'control_stopped'
                break
            if not rx.poll(min(.3, deadline-now)):
                if not proc.is_alive() and not rx.poll():
                    break
                continue
            try:
                message = rx.recv()
            except EOFError:
                break
            if message[0] == 'phase':
                row.update(last_phase=message[1], phase_at=time.time())
                store.put('worker','phase',dict(slot=row.get('slot'),stage=message[1],at=row['phase_at']))
            elif message[0] == 'done':
                done = True
                run, failure = message[1:3]
                if failure:
                    row['failure'] = failure
                if len(message) > 3:
                    row['exception_type'] = message[3]
                break
    finally:
        rx.close()
        proc.join(timeout=1 if done or 'failure' not in row else 0)
        if proc.is_alive():
            row.setdefault('failure', 'cycle_deadline')
            proc.terminate()
            proc.join(timeout=2)
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=2)
        row.update(child_alive=proc.is_alive(), exit_code=proc.exitcode,
                   elapsed_wall=time.time()-start, elapsed_mono=time.monotonic()-began)
        if row['child_alive']:
            raise Blocked('child_not_reaped_stop_worker')
        proc.close()
    if not done or row['exit_code'] != 0:
        row.setdefault('failure','child_exit')
    current = store.get('latest','run',{}).get('id')
    if current and current != previous and current != run:
        run = current
        row['recovered_publication'] = True
    if run and run != previous:
        from collections import Counter
        events = store.timeline(run)
        row['transport_errors'] = dict(Counter(failure_class(e['body'].get('error',''))
                                           for e in events if e['stage']=='http_error'))
        return store.get('scout_round', run)
    return None
