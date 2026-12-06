"""One paid always-on service: supervised paper worker + protected read-only UI.
Persistent data stays on one disk; each fixed study keeps its own frozen horizon.
"""
from __future__ import annotations
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from .util import Blocked,atomic_json,utc,epoch,load_env
from .store import Store


def active_directory(root):
    root=Path(root).resolve();status=root/'cloud_status.json'
    if not status.exists():
        return root/'forward'
    value=json.loads(status.read_text()).get('active_study')
    if not value:
        return root/'forward'
    candidate=(root/value/'forward').resolve()
    if not candidate.is_relative_to(root/'studies'):
        raise Blocked('cloud_study_path_outside_persistent_root')
    return candidate


def study_complete(directory,now=None):
    schedule=Store(directory).get('forward','schedule')
    return bool(schedule and schedule['end_epoch'] <= (time.time() if now is None else now))


def new_study(root):
    relative='studies/'+time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'-'+uuid.uuid4().hex[:6]
    path=Path(root)/relative
    path.mkdir(parents=True,exist_ok=False)
    return relative


def main():
    load_env()
    root=Path(os.environ.get('POLYARB_DATA_DIR','/var/data')).resolve()
    if not os.environ.get('DASHBOARD_PASSWORD'):
        raise Blocked('cloud_requires_DASHBOARD_PASSWORD_in_service_environment')
    root.mkdir(parents=True,exist_ok=True)
    hours=float(os.environ.get('POLYARB_STUDY_HOURS','72'))
    interval=float(os.environ.get('POLYARB_INTERVAL_SECONDS','10'))
    import math
    if not all(math.isfinite(x) for x in (hours,interval)) or hours<=0 or interval<1:
        raise Blocked('invalid_cloud_study_duration_or_interval')
    ceiling=int(os.environ.get('POLYARB_STORAGE_LIMIT_BYTES',str(2500*1024*1024)))
    if ceiling<=0:
        raise Blocked('invalid_cloud_storage_limit')
    port=int(os.environ.get('PORT','10000'))
    if not 1<=port<=65535:
        raise Blocked('invalid_cloud_port')
    # Advisory lock prevents accidentally starting two supervisors on one disk.
    import fcntl
    lock=(root/'cloud.lock').open('a')
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise Blocked('another_cloud_supervisor_is_running') from exc
    state_path=root/'cloud_status.json'
    status=json.loads(state_path.read_text()) if state_path.exists() else {}
    state={**status,'state':'starting','heartbeat_at':utc(),'paper_only':True,'source_revision':os.environ.get('RENDER_GIT_COMMIT','unknown')}
    stopped=False;worker=None;web=None;retry_at=0;failures=0
    env=os.environ.copy();env['POLYARB_DEPLOYMENT']='cloud';env['PYTHONUNBUFFERED']='1'
    def publish(**kw):
        nonlocal state
        state={**state,**kw,'heartbeat_at':utc()};atomic_json(state_path,state)
    def stop(signum,frame):
        nonlocal stopped
        stopped=True
    for sig in (signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,stop)
    def launch(args):
        return subprocess.Popen([sys.executable,'-m','polyarb',*args],env=env,stdin=subprocess.DEVNULL)
    try:
        while not stopped:
            if web is None or web.poll() is not None:
                web=launch(['--data-dir',str(root),'serve','--host','0.0.0.0','--port',str(port),'--read-only'])
                publish(web_pid=web.pid)
            if worker and worker.poll() is not None:
                result=worker.returncode;worker=None
                publish(worker_exit_code=result)
                if result:
                    failures+=1;retry_at=time.time()+min(60,2**min(failures,6))
                    detail=Store(active_directory(root)).get('forward','last_error',{})
                    publish(state='restarting_collector',error=detail.get('error') or 'collector_exit_code:'+str(result))
                    if 'storage_limit' in str(detail.get('error','')):
                        publish(state='storage_limit',error=detail['error'])
                        retry_at=float('inf')
                else:
                    failures=0
            if worker is None and time.time()>=retry_at:
                from .forward import directory_bytes
                if directory_bytes(root)>=ceiling:
                    publish(state='storage_limit',error='Persistent disk budget reached; collection paused, history preserved.')
                    retry_at=time.time()+60
                else:
                    current=active_directory(root)
                    if not state.get('active_study') or study_complete(current):
                        relative=new_study(root);publish(active_study=relative,state='preparing_new_study',error=None)
                        current=active_directory(root)
                    base=current.parent
                    if not (current/'cohort.json').exists():
                        publish(state='reviewing_rules')
                        worker=launch(['--data-dir',str(base),'forward','prepare'])
                    else:
                        # An operator stop remains paused; platform restarts send SIGINT instead.
                        if Store(current).get('control','forward_stop',False):
                            publish(state='operator_paused');retry_at=time.time()+30
                        else:
                            publish(state='collecting',error=None)
                            worker=launch(['--data-dir',str(base),'forward','run','--hours',str(hours),'--interval',str(interval)])
            if worker and worker.poll() is None:
                # Global retention protects the whole disk across archived studies.
                from .forward import directory_bytes
                if directory_bytes(root)>=ceiling:
                    worker.send_signal(signal.SIGINT)
                    publish(state='storage_limit',error='Persistent disk budget reached; worker is stopping.')
            publish()
            time.sleep(2)
    finally:
        publish(state='stopping')
        for child in (worker,web):
            if child and child.poll() is None:
                child.send_signal(signal.SIGINT)
        for child in (worker,web):
            if child:
                try:
                    child.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    child.terminate()
        publish(state='stopped')
        lock.close()
    return 0


if __name__=='__main__':
    try:
        raise SystemExit(main())
    except (Blocked,ValueError) as exc:
        print('Cloud service blocked: '+str(exc),file=sys.stderr)
        raise SystemExit(2)
