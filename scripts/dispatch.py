"""One bounded local engineering dispatch. No OS service, network monitor or production store."""
import argparse
import difflib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import engine_loop as e, workday

order=e.order


def available(home,role,now):
    day=datetime.fromtimestamp(now,e.TZ).date().isoformat()
    budget=e.load(home/(day+'.budget.json'),{})
    key,cap={'review':('reviews',3),'developer':('developer',3),'lead':('lead',1)}[role]
    return 0<=now-budget.get('start',now)<e.BUDGET and budget.get(key,0)<cap


def recover(root):
    previous=e.load(root/'active.json',{})
    if previous.get('phase')=='running':
        event=dict(previous,phase='interrupted',detected=time.time())
        e.save(root/previous['key']/'interrupted.json',event)
        e.save(root/'active.json',event)


def screen(folder,sha,approval):
    """Desktop integration review is required and cannot grant new file permissions."""
    proposal=e.load(folder/'proposal.json')
    e.require(approval==e.fingerprint(proposal) and proposal['parent']==sha,'unscreened repair')
    files=proposal['files']
    e.require(e.tree(folder/'proposal')==files,'proposal bytes changed')
    ticket=e.load(folder/'ticket.json')
    task=ticket['task']
    e.require(ticket['sha']==sha and ticket['requirements']==e.fingerprint(task)
              and task in e.load(e.ROOT/'engineering/queue.json'),'proposal criteria changed')
    receipt=e.load(folder/'developer.execution.json')
    e.require(proposal.get('receipt')==e.fingerprint(receipt) and receipt['candidate']==sha
              and receipt['response_digest']==e.digest((folder/'developer.response.json').read_bytes()),
              'unverified developer receipt')
    tests=set(proposal['tests'])
    e.require(tests and tests<set(files) and set(files)-tests<=set(task['allow']),'proposal outside task')
    for path in files:
        target=e.ROOT/path
        e.require(not target.is_symlink() and target.resolve().is_relative_to(e.ROOT)
                  and target.parent.is_dir() and not target.parent.is_symlink(),'unsafe target')
        if path in tests:
            e.require(not target.exists() and re.fullmatch(r'tests/test_repair_[a-z0-9_]+\.py',path),
                      'test replacement')
        else:
            e.require(target.is_file() and path.startswith(('scripts/','polyarb/')) and path.endswith('.py'),
                      'unexpected implementation path')
        raw=(folder/'proposal'/path).read_bytes()
        e.require(len(raw)<200000 and b'\0' not in raw and raw.endswith(b'\n'),'invalid source')
    return proposal


def isolated(work,argv):
    """macOS-only integration boundary. Refuse fallback to a non-isolated runner."""
    scratch=work.parent.resolve()
    e.require(sys.platform=='darwin' and scratch.parent==Path('/private/tmp') and
              scratch.name.startswith('engine-screen-'),'isolated integration unavailable')
    home=scratch/'home'
    home.mkdir(exist_ok=True)
    python=Path(sys.base_prefix)/'bin'/('python%d.%d'%sys.version_info[:2])
    e.require(python.is_file(),'no standalone Python')
    command=['/usr/bin/env','-i','TMPDIR='+str(home),'HOME='+str(home),
             'PATH=/Library/Developer/CommandLineTools/usr/bin:/usr/bin:/bin:/usr/sbin',
             'GIT_CONFIG_NOSYSTEM=1','PYTHONDONTWRITEBYTECODE=1','/usr/bin/sandbox-exec',
             '-D','SCRATCH='+str(scratch),'-D','PARENT='+str(scratch.parent),
             '-f',str(e.ROOT/'engineering/isolated.sb'),str(python),'-B',*argv]
    code,a,b=e.bounded(command,work,150)
    return dict(command=argv,exit=code,output=(a+b).replace(str(scratch),'[sandbox]')[-3500:])


def preflight(sha,folder,proposal,out):
    for test in sorted(proposal['tests']):
        with tempfile.TemporaryDirectory(prefix='engine-screen-',dir='/private/tmp') as tmp:
            work=Path(tmp)/'tree'
            work.mkdir()
            e.snapshot(sha,work)
            (work/test).write_bytes((folder/'proposal'/test).read_bytes())
            row=isolated(work,[*e.COMMANDS[0].split(),'-p',Path(test).name])
            e.save(out/(Path(test).stem+'.red.json'),row)
            e.require(row['exit']==1 and 'FAIL:' in row['output'],'missing isolated red assertion')
    checks=[]
    for cmd in e.COMMANDS:
        with tempfile.TemporaryDirectory(prefix='engine-screen-',dir='/private/tmp') as tmp:
            work=Path(tmp)/'tree'
            work.mkdir()
            e.snapshot(sha,work)
            for path,h in proposal['files'].items():
                raw=(folder/'proposal'/path).read_bytes()
                e.require(e.digest(raw)==h,'source changed')
                (work/path).write_bytes(raw)
            before=e.tree(work)
            result=isolated(work,cmd.split())
            checks.append(result)
            e.save(out/'isolated.json',checks)
            text=result['output']
            e.require(e.tree(work)==before and result['exit']==0 and
                      (e.SUMMARY.search(text) and 'skipped=' not in text if cmd==e.COMMANDS[0]
                       else any(line.startswith('PASS ') for line in text.splitlines())),
                      'isolated test failure or changed tree')


def integrate(folder,sha,approval,out):
    e.clean(sha)
    proposal=screen(folder,sha,approval)
    preflight(sha,folder,proposal,out)
    e.clean(sha)
    screen(folder,sha,approval)
    patch=[]
    for path,h in sorted(proposal['files'].items()):
        target=e.ROOT/path
        fresh=not target.exists()
        old=[] if fresh else target.read_bytes().decode().splitlines(True)
        raw=(folder/'proposal'/path).read_bytes()
        e.require(e.digest(raw)==h,'changed after checks')
        patch.extend(difflib.unified_diff(old,raw.decode().splitlines(True),
                    fromfile='/dev/null' if fresh else 'a/'+path,tofile='b/'+path))
    data=''.join(patch).encode()
    def git(*args,stdin=None):
        timeout = e.ACTIVE_BUDGET.timeout('check',30) if e.ACTIVE_BUDGET is not None else 30
        subprocess.run(['git','-c','core.hooksPath=/dev/null','-c','commit.gpgsign=false',*args],
                       cwd=e.ROOT,input=stdin,check=True,timeout=timeout)
    git('apply','--check','--index','--whitespace=error','-',stdin=data)
    e.record(out,'integration-prepared',parent=sha,screen=approval,files=proposal['files'])
    e.clean(sha)
    e.require(not (e.HOME/'STOP').exists(),'stopped')
    if e.ACTIVE_BUDGET is not None and e.ACTIVE_BUDGET.pulse()<30:
        raise workday.Limit('insufficient_time_to_integrate')
    git('apply','--index','--whitespace=error','-',stdin=data)
    git('diff','--cached','--check')
    e.require(e.head()==sha and set(e.git('diff','--cached','--name-only').splitlines())==set(proposal['files'])
              and all(e.digest((e.ROOT/p).read_bytes())==h for p,h in proposal['files'].items()),'dirty integration')
    git('commit','--only','-m','Integrate screened review fixes for '+sha[:12],'--',*proposal['files'])
    new=e.head()
    e.clean(new)
    e.require(e.git('rev-parse',new+'^')==sha,'integration parent mismatch')
    e.record(out,'integrated',parent=sha,candidate=new,screen=approval)


def offline(task,current,sha,out):
    """No role call. Run deterministic checks once for a new candidate even when gated."""
    checkpoint=e.HOME/'last-offline.json'
    item=dict(sha=sha,task=e.fingerprint(task))
    if e.load(checkpoint)==item:
        e.record(out,'already-tested',**item)
        return
    if current.get('phase')=='proposal' and current['sha']!=sha:
        base=current['sha']
        e.require(e.git('merge-base',base,sha)==base,'wrong proposal ancestor')
        paths=e.changed(base,sha,'tests')
        e.require(paths and not e.git('diff','--name-only','--no-renames','--diff-filter=DMT',
                                    base,sha,'--','tests'),'unexpected test edit')
        e.red_parents(base,sha,paths,out)
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        e.snapshot(sha,work)
        before=e.tree(work)
        codes=e.check_tests(work,out)
        e.require(e.tree(work)==before,'changed archive')
    e.clean(sha)
    e.record(out,'deterministic-only',candidate=sha,exits=codes)
    e.save(checkpoint,item)


def can_call(role):
    controller = e.ACTIVE_BUDGET
    return (controller.available(role) if controller is not None
            else available(e.HOME,role,time.time()))


def direction_due(state,now):
    # The independent c9fe826 direction review predates the CLI state format.
    last=state.get('lead',{}).get('at')
    if last is None:
        last=int(e.git('log','-1','--format=%ct','--','docs/acceptance/lead-c9fe826.json') or '0')
    if e.ACTIVE_BUDGET is not None:
        return datetime.fromtimestamp(last,e.ACTIVE_BUDGET.zone).date() < e.ACTIVE_BUDGET.local_date
    return now-last>=7*86400


def execute(out,approval,started):
    rounds=0
    previous_task=None
    controller=e.ACTIVE_BUDGET
    while True:
        if controller is not None:
            controller.pulse()
        e.require(not (e.HOME/'STOP').exists(),'stopped')
        sha=e.head()
        e.clean(sha)
        task,state=e.next_job()
        if task is None:
            return 'maintenance',None
        key=task['id']
        current=state.get(key,{})
        e.record(out,'selected',task=key,candidate=sha,previous=current.get('phase'),requirements=e.fingerprint(task))
        if controller is None and (time.monotonic()-started>=e.BUDGET or rounds>=3):
            return 'dispatch_limit',key
        if controller is not None:
            controller.check_retries(key)
            if key!=previous_task:
                rounds=0
            previous_task=key
            if rounds>=3:
                return 'dispatch_limit',key
        if (current.get('phase') not in ('repair','proposal') and
                direction_due(state,time.time()) and can_call('lead')):
            e.run(lead=True)
            e.record(out,'weekly-direction',candidate=sha)
            continue
        if key!='integrity' and (controller is None or not all(
                (e.ROOT/path).is_file() for path in task.get('deliverables',[]))):
            # Legacy acceptance holds the next task, and daytime cannot invent missing work.
            e.save(out/'next-claim.json',dict(task=task,candidate=sha,at=time.time(),
                   hold='harness_only',basis=e.load(e.HOME/'lead-plan.json',{})))
            return 'claimed_held',key
        if current.get('phase')=='proposal' and current['sha']==sha:
            folder=e.HOME/current['folder']
            proposal=e.load(folder/'proposal.json')
            if not approval:
                e.record(out,'screen-required',sha=sha,folder=folder.name,digest=e.fingerprint(proposal))
                print('DESKTOP_SCREEN',folder.name,e.fingerprint(proposal),flush=True)
                return 'screen_required',key
            integrate(folder,sha,approval,out)
            approval=None
            continue
        role='developer' if current.get('phase')=='repair' and current['sha']==sha else 'review'
        if not can_call(role):
            if controller is None:
                offline(task,current,sha,out)
            return 'budget_wait',key
        rounds+=1
        try:
            e.run()
        except (workday.Limit,KeyboardInterrupt):
            raise
        except Exception:
            if controller is not None:
                controller.failure(key,sha,'execution_interrupted')
            raise
        new=e.load(e.HOME/'state.json')[key]
        if controller is not None:
            if new['phase']=='accepted_unit':
                controller.success(key)
            elif new['phase'] in ('repair','proposal'):
                controller.failure(key,sha,'review_blocked')
        e.record(out,'checkpoint',state=new)
        if new['phase']=='accepted_unit':
            e.require(new['sha']==e.head(),'candidate moved')
            after,_=e.next_job()
            if after:
                e.save(out/'next-claim.json',dict(candidate=sha,task=after,at=time.time(),hold='harness_only'))
            if can_call('lead'):
                e.run(lead=True)
                after,_=e.next_job()
                plan=e.load(e.HOME/'lead-plan.json',{})
                e.record(out,'milestone-direction',candidate=sha,priority=plan.get('priority'))
                if after:
                    e.save(out/'next-claim.json',dict(candidate=sha,task=after,at=time.time(),
                           hold='harness_only',basis=plan))
            if controller is None or after is None:
                return 'claimed_held' if after else 'maintenance',after['id'] if after else None


def run_daytime(out,approval,started,controller,trigger,lock_fd):
    previous = signal.getsignal(signal.SIGTERM)
    def interrupted(signum,frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted)
    controller.lock_fd = lock_fd
    e.ACTIVE_BUDGET = controller
    try:
        with controller.activity(out.name,trigger):
            result = execute(out,approval,started)
            controller.finish(result[0],result[0])
            return result
    finally:
        e.ACTIVE_BUDGET = None
        signal.signal(signal.SIGTERM,previous)


def dispatch(trigger,approval=None,delay=0,daytime=False):
    root=e.HOME/'dispatches'
    now=time.time()
    key=str(time.time_ns())
    out=root/key
    due=now+delay
    e.save(out/'trigger.json',dict(trigger=trigger,requested=now,due=due))
    if delay:
        time.sleep(delay)
    with e.locked(e.HOME) as lock_fd:
        recover(root)
        item=dict(key=key,phase='running',trigger=trigger,at=time.time(),due=due,candidate=e.head())
        e.save(root/'active.json',item)
        e.save(out/'started.json',item)
        controller=None
        try:
            e.require(item['at']>=due,'early trigger')
            if daytime:
                policy=workday.load_policy(e.ROOT)
                workday.activation(e.ROOT,e.HOME,item['candidate'],policy)
                controller=workday.Meter(e.HOME,policy)
                e.record(out,'workday-context',policy=e.fingerprint(policy),
                         documents={name:e.digest((e.ROOT/name).read_bytes())
                                    for name in workday.CONTEXT_PATHS})
                try:
                    phase,task=run_daytime(out,approval,time.monotonic(),controller,trigger,lock_fd)
                except workday.Limit as exc:
                    phase,task='budget_wait',None
                    item['stop_reason']=str(exc)
                finally:
                    report=controller.report()
                    state=e.load(e.HOME/'state.json',{})
                    accepted={key:{'candidate':row['sha'],'evidence':row['folder']}
                              for key,row in state.items() if row.get('phase')=='accepted_unit'
                              and datetime.fromtimestamp(row['at'],controller.zone).date()==controller.local_date}
                    lead=state.get('lead',{})
                    direction=e.load(e.HOME/lead['folder']/'lead.response.json') if lead.get('folder') else None
                    report.update(candidate=e.head(), engineering_state=state, dispatch_record=out.name,
                                  accepted_today=accepted, latest_direction=direction,
                                  last_direction_date=datetime.fromtimestamp(lead['at'],controller.zone).date().isoformat()
                                  if 'at' in lead else None,
                                  next_task_claim=e.load(out/'next-claim.json'))
                    e.save(out/'workday-report.json',report)
            else:
                workday.require_legacy_allowed(e.ROOT,e.HOME)
                phase,task=execute(out,approval,time.monotonic())
            result=dict(item,phase=phase,task=task,ended=time.time(),head=e.head())
            if phase in ('budget_wait','dispatch_limit'):
                tomorrow=datetime.now(e.TZ).date()+timedelta(days=1)
                result['next_window']=(controller.next_window() if controller is not None
                                       else str(tomorrow)+'T00:05:00+08:00')
        except BaseException as exc:
            result=dict(item,phase='interrupted',ended=time.time(),error=type(exc).__name__,
                        reason=str(exc) if isinstance(exc,e.Reject) else 'inspect local checks')
            e.save(out/'result.json',result)
            e.save(root/'active.json',result)
            e.save(root/'alert.json',result)
            raise
        e.save(out/'result.json',result)
        e.save(root/'active.json',result)
        if phase in ('budget_wait','dispatch_limit','screen_required'):
            e.save(root/'alert.json',result)
        print(json.dumps(result,sort_keys=True))
        return result


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--after',type=int,choices=range(1,301),metavar='SECONDS')
    cli.add_argument('--screened',help='Desktop integrator-reviewed proposal digest')
    cli.add_argument('--scheduled',action='store_true',help='Only for the real Codex automation')
    cli.add_argument('--workday',action='store_true',
                     help='Start the separately accepted daytime policy')
    args=cli.parse_args()
    try:
        dispatch('timer' if args.after else 'desktop-scheduled' if args.scheduled else 'manual',
                 args.screened,args.after or 0,args.workday)
    except e.Reject as exc:
        sys.exit(str(exc))
