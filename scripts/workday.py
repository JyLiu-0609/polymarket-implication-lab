"""Pending daytime policy. The existing acceptance runner has its own ledger."""
import contextlib
from datetime import datetime, time, timedelta
import re
from pathlib import Path
from time import monotonic, time as wall_time
from zoneinfo import ZoneInfo

from scripts import engine_loop as e

POLICY_PATH = Path('engineering/workday.json')
CHECKPOINT_SECONDS = 5
CONTEXT_PATHS = ('SPEC.md', 'PLAN.md', 'AGENTS.md', 'STATUS.md')


class Limit(e.Reject):
    """Expected end of a workday dispatch, distinct from failed acceptance."""


def load_policy(root):
    policy = e.load(root/POLICY_PATH)
    e.require(isinstance(policy, dict), 'missing daytime policy')
    e.require(set(policy) == {
        'id', 'status', 'timezone', 'opens', 'closes', 'execution_seconds',
        'role_calls', 'operation_timeouts',
    }, 'invalid daytime policy keys')
    e.require(policy['status'] in ('pending_acceptance', 'active')
              and policy['timezone'] == 'Asia/Taipei', 'invalid daytime policy')
    opens = time.fromisoformat(policy['opens'])
    closes = time.fromisoformat(policy['closes'])
    e.require(opens.tzinfo is None and closes.tzinfo is None and opens < closes, 'invalid daily window')
    e.require(set(policy['role_calls']) == {'review', 'developer', 'lead'}
              and set(policy['operation_timeouts']) == {'review', 'developer', 'lead', 'check'},
              'invalid role budgets')
    values = [policy['execution_seconds'], *policy['role_calls'].values(),
              *policy['operation_timeouts'].values()]
    e.require(all(type(value) is int and value > 0 for value in values), 'invalid budget value')
    return policy


def require_legacy_allowed(root,state_dir):
    if (root/POLICY_PATH).is_file() and (state_dir/'workday-activation.json').exists():
        e.require(load_policy(root)['status']!='active','use active daytime entry point')


def activation(root, state_dir, candidate, policy):
    """Activation requires real Harness acceptance at the candidate and explicit rollout."""
    e.require(policy['status'] == 'active', 'daytime policy pending acceptance')
    local_day = datetime.now(ZoneInfo(policy['timezone'])).date().isoformat()
    legacy = e.load(state_dir/(local_day+'.budget.json'),{})
    e.require(not legacy.get('calls'), 'legacy allowance already used today')
    approval = e.load(state_dir/'workday-activation.json', {})
    approved = approval.get('candidate','')
    dispatch = approval.get('dispatch','')
    e.require(re.fullmatch('[0-9a-f]{40}',approved)
              and re.fullmatch('[0-9]+',dispatch)
              and approval.get('policy') == e.fingerprint(policy), 'unapproved daytime policy')
    e.require(e.git('merge-base',approved,candidate) == approved, 'unrelated daytime candidate')
    controls = {'scripts/workday.py','scripts/engine_loop.py','scripts/dispatch.py',
                'scripts/review_case.py','engineering/isolated.sb',str(POLICY_PATH)}
    e.require(not controls.intersection(e.changed(approved,candidate)), 'daytime controls changed')
    queue = e.load(root/'engineering/queue.json')
    entry = next(item for item in queue if item['id']=='integrity')
    unit = approval.get('integrity',{})
    e.require(unit.get('phase') == 'accepted_unit' and unit.get('sha') == approved,
              'Harness still awaiting independent acceptance')
    e.check_acceptance(entry,unit)
    claim = e.load(state_dir/'dispatches'/dispatch/'next-claim.json', {})
    e.require(claim.get('candidate') == approved and claim.get('task') in queue
              and claim['task']['id']!='integrity', 'missing verified following task claim')



class Meter:
    """Count dispatch activity, excluding periods between locked execution sessions.

    Persist a short reservation before work. Normal exits reconcile it against the
    monotonic clock. A crash retains only the last reserved slice, so a restart
    cannot erase used time or charge the full time it was offline.
    """

    def __init__(self, home, policy, *, wall=wall_time, elapsed=monotonic):
        self.home = home
        self.policy = policy
        self.wall = wall
        self.elapsed = elapsed
        self.zone = ZoneInfo(policy['timezone'])
        self.local_date = self.local_now().date()
        self.ledger_path = home/'workday'/(self.local_date.isoformat()+'.json')
        self.ledger = e.load(self.ledger_path)
        if self.ledger is None:
            self.ledger = dict(policy=e.fingerprint(policy), charged_seconds=0,
                               calls=[], dispatches=[], automatic_claimed=False)
        e.require(self.ledger['policy'] == e.fingerprint(policy), 'policy changed during workday')
        e.require(0 <= self.ledger['charged_seconds'] <= policy['execution_seconds'],
                  'invalid recorded execution time')
        self.started = None
        self.base = 0
        self.dispatch = None
        self.lock_fd = None

    def local_now(self):
        return datetime.fromtimestamp(self.wall(), self.zone)

    def boundary(self, name, day=None):
        return datetime.combine(day or self.local_date, time.fromisoformat(self.policy[name]), self.zone)

    def next_window(self):
        today = self.local_now()
        day = today.date()
        start = self.boundary('opens', day)
        if today >= start:
            start = self.boundary('opens', day+timedelta(days=1))
        return start.isoformat()

    def save(self):
        e.save(self.ledger_path, self.ledger)

    def current_usage(self):
        if self.started is None:
            return self.ledger['charged_seconds']
        return self.base+max(0, self.elapsed()-self.started)

    def remaining(self):
        now = self.local_now()
        if now.date() != self.local_date or not (
            self.boundary('opens') <= now < self.boundary('closes')
        ):
            raise Limit('outside_daily_window')
        if (self.home/'STOP').exists():
            raise Limit('stop_requested')
        left = min(self.policy['execution_seconds']-self.current_usage(),
                   (self.boundary('closes')-now).total_seconds())
        if left <= 0:
            raise Limit('execution_budget_spent')
        return left

    def pulse(self):
        e.require(self.started is not None, 'no active execution checkpoint')
        left = self.remaining()
        usage = self.current_usage()
        if self.ledger['charged_seconds']-usage < min(1.0, left):
            self.ledger['charged_seconds'] = min(self.policy['execution_seconds'],
                                                  usage+min(CHECKPOINT_SECONDS, left))
            self.save()
        return left

    @contextlib.contextmanager
    def activity(self, dispatch_id, trigger):
        self.remaining()
        if trigger == 'desktop-scheduled':
            if self.ledger['automatic_claimed']:
                raise Limit('duplicate_scheduled_dispatch')
            self.ledger['automatic_claimed'] = True
        for prior in self.ledger['dispatches']:
            if prior['status'] == 'running':
                prior.update(status='interrupted', stop_reason='prior_process_lost',
                             accounting='retained_last_reservation')
        self.base = self.ledger['charged_seconds']
        self.started = self.elapsed()
        self.dispatch = dict(id=dispatch_id, trigger=trigger, started_at=self.local_now().isoformat(),
                             status='running', base_seconds=self.base)
        self.ledger['dispatches'].append(self.dispatch)
        try:
            self.pulse()
            yield self.dispatch
        except BaseException as exc:
            self.finish('stopped' if isinstance(exc, Limit) else 'interrupted',
                        str(exc) if isinstance(exc, e.Reject) else type(exc).__name__)
            raise
        finally:
            if self.started is not None:
                self.finish('finished', 'dispatch_returned')

    def finish(self, status, reason):
        used = max(self.base, min(self.current_usage(), self.policy['execution_seconds']))
        self.ledger['charged_seconds'] = used
        self.dispatch.update(status=status, stop_reason=reason, ended_at=self.local_now().isoformat(),
                             execution_seconds=used-self.base)
        self.save()
        self.started = None

    def count(self, role):
        return sum(call['role'] == role for call in self.ledger['calls'])

    def available(self, role):
        try:
            self.remaining()
        except Limit:
            return False
        return self.count(role) < self.policy['role_calls'][role]

    def reserve(self, role, candidate):
        self.pulse()
        if not self.available(role):
            raise Limit('role_budget_spent:'+role)
        call = dict(role=role, candidate=candidate, at=self.local_now().isoformat(),
                    dispatch=self.dispatch['id'], status='reserved')
        self.ledger['calls'].append(call)
        self.save()
        return call

    def record_call(self, call, *, status, usage=None):
        call.update(status=status, finished_at=self.local_now().isoformat())
        if usage is not None:
            call['usage'] = usage
        self.save()

    def timeout(self, operation, maximum=None):
        limit = self.policy['operation_timeouts'][operation]
        if maximum is not None:
            limit = min(maximum, limit)
        return min(limit, self.pulse())

    def check_retries(self, task):
        record = e.load(self.home/'workday'/'retries.json',{}).get(task,[])
        if len(record)>=3:
            raise Limit('engineering_reassessment_required:'+task)

    def failure(self, task, candidate, reason):
        path = self.home/'workday'/'retries.json'
        data = e.load(path,{})
        data.setdefault(task,[]).append(dict(candidate=candidate,reason=reason,
                                             at=self.local_now().isoformat(),dispatch=self.dispatch['id']))
        e.save(path,data)

    def success(self, task):
        path = self.home/'workday'/'retries.json'
        data = e.load(path,{})
        if task in data:
            self.dispatch['resolved_failures'] = data.pop(task)
            self.save()
            e.save(path,data)

    def report(self):
        return dict(date=self.local_date.isoformat(), timezone=self.policy['timezone'],
                    policy=self.policy['id'], execution_seconds=self.current_usage(),
                    charged_seconds=self.ledger['charged_seconds'],
                    calls={role:self.count(role) for role in self.policy['role_calls']},
                    usage=[call for call in self.ledger['calls'] if 'usage' in call],
                    unresolved_calls=[call for call in self.ledger['calls'] if call['status']!='finished'],
                    dispatches=self.ledger['dispatches'])
