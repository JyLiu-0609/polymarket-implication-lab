"""Local deterministic validation for the pending daytime budget."""
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts import dispatch, engine_loop as e, workday


class Clock:
    def __init__(self, hour=9):
        self.now=datetime(2026,12,26,hour,tzinfo=ZoneInfo('Asia/Taipei'))
        self.counter=0.0

    def advance(self,seconds):
        self.now += timedelta(seconds=seconds)
        self.counter += seconds


class Workday(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.clock=Clock()
        self.policy=workday.load_policy(e.ROOT)

    def meter(self):
        return workday.Meter(self.home,self.policy,wall=lambda:self.clock.now.timestamp(),
                             elapsed=lambda:self.clock.counter)

    def test_configuration_and_window(self):
        self.assertEqual(self.policy['execution_seconds'],21600)
        self.assertEqual(self.policy['role_calls'],dict(developer=10,review=10,lead=3))
        self.clock.advance(-1)
        with self.assertRaisesRegex(workday.Limit,'outside_daily_window'):
            with self.meter().activity('early','manual'):
                self.fail('started early')
        self.clock.advance(1)
        with self.meter().activity('at-open','manual'):
            pass
        self.clock.advance(9*3600)
        with self.assertRaisesRegex(workday.Limit,'outside_daily_window'):
            self.meter().remaining()
        self.assertEqual(self.meter().next_window(),'2026-12-27T09:00:00+08:00')

    def test_execute_only_and_recover_unused_time(self):
        with (first:=self.meter()).activity('initial','manual'):
            self.clock.advance(3)
            first.pulse()
        self.clock.advance(40*60)
        with (second:=self.meter()).activity('resume','manual'):
            self.clock.advance(2)
            second.pulse()
        self.assertEqual(second.report()['charged_seconds'],5)
        self.assertEqual([d['execution_seconds'] for d in second.report()['dispatches']],[3,2])

    def test_execution_cap_and_end_of_day_deadline(self):
        self.policy['execution_seconds']=7
        first=self.meter()
        with self.assertRaisesRegex(workday.Limit,'execution_budget_spent'):
            with first.activity('limit','manual'):
                self.assertEqual(first.timeout('review'),7)
                self.clock.advance(4.7)
                first.pulse()
                self.clock.advance(2.3)
                first.pulse()
        self.assertEqual(first.report()['execution_seconds'],7)
        self.clock.advance(9*3600-8)
        # Use the following day's closing minute with a fresh ledger.
        self.clock.advance(24*3600)
        meter=self.meter()
        with self.assertRaisesRegex(workday.Limit,'outside_daily_window'):
            with meter.activity('close','manual'):
                self.assertEqual(meter.timeout('review'),1)
                self.clock.advance(1)
                meter.pulse()

    def test_call_limits_usage_and_duplicate_trigger(self):
        first=self.meter()
        with first.activity('first','desktop-scheduled'):
            for role,limit in self.policy['role_calls'].items():
                self.assertEqual(first.timeout(role),self.policy['operation_timeouts'][role])
                for _ in range(limit):
                    call=first.reserve(role,'a'*40)
                    first.record_call(call,status='finished',usage={'input_tokens':1})
                with self.assertRaisesRegex(workday.Limit,'role_budget_spent'):
                    first.reserve(role,'b'*40)
        with self.assertRaisesRegex(workday.Limit,'duplicate_scheduled_dispatch'):
            with self.meter().activity('duplicate','desktop-scheduled'):
                self.fail('second automatic trigger ran')
        self.assertEqual(first.report()['calls'],self.policy['role_calls'])
        self.assertEqual(len(first.report()['usage']),23)
        self.assertFalse((self.home/'2026-12-26.budget.json').exists())

    def test_crash_recovery_keeps_short_reservation_and_call(self):
        # The process exits without executing the activity context's finally block.
        child="""from pathlib import Path
from datetime import datetime
import os,sys
from scripts import engine_loop as e,workday
when=datetime.fromisoformat('2026-12-26T09:00:00+08:00').timestamp()
home=Path(sys.argv[1])
with e.locked(home):
    budget=workday.Meter(home,workday.load_policy(e.ROOT),wall=lambda:when,elapsed=lambda:0)
    with budget.activity('real-child','manual'):
        budget.reserve('review','a'*40)
        os._exit(23)
"""
        process=subprocess.run([sys.executable,'-B','-c',child,str(self.home)],cwd=e.ROOT,
                               capture_output=True,timeout=10)
        self.assertEqual(process.returncode,23,process.stderr.decode())
        self.clock.advance(60*60)
        with e.locked(self.home):
            with (meter:=self.meter()).activity('recovery','manual'):
                meter.reserve('review','b'*40)
                self.clock.advance(1)
        self.assertEqual(meter.report()['charged_seconds'],6)
        self.assertEqual(meter.count('review'),2)
        self.assertEqual(meter.report()['dispatches'][0]['stop_reason'],'prior_process_lost')

    def test_three_failures_persist_until_reassessment(self):
        with (meter:=self.meter()).activity('original','manual'):
            for n in range(3):
                meter.failure('integrity',str(n)*40,'review_blocked')
        self.clock.advance(24*3600)
        with self.assertRaisesRegex(workday.Limit,'engineering_reassessment_required'):
            self.meter().check_retries('integrity')
        self.meter().check_retries('diagnostics')

    def test_pending_policy_rejects_activation_even_with_approval_file(self):
        e.save(self.home/'workday-activation.json',{'candidate':'a'*40})
        with self.assertRaisesRegex(e.Reject,'pending acceptance'):
            workday.activation(e.ROOT,self.home,'a'*40,self.policy)

    def test_overlap_rejected_by_existing_lock(self):
        with e.locked(self.home):
            with self.assertRaisesRegex(e.Reject,'already running'):
                with e.locked(self.home):
                    self.fail('same lock acquired twice')


    def test_dispatch_saves_evidence_and_cannot_enter_twice(self):
        clock=self.clock
        meter_factory=workday.Meter

        def configured_meter(home,policy):
            return meter_factory(home,policy,wall=lambda:clock.now.timestamp(),
                                 elapsed=lambda:clock.counter)

        def execute_without_agent(*args):
            self.assertIsNotNone(e.ACTIVE_BUDGET)
            clock.advance(2)
            e.ACTIVE_BUDGET.pulse()
            return 'screen_required','integrity'

        with (patch.object(e,'HOME',self.home),patch.object(e,'head',return_value='a'*40),
              patch.object(workday,'activation'),patch.object(workday,'Meter',side_effect=configured_meter),
              patch.object(dispatch,'execute',side_effect=execute_without_agent) as run):
            executed=dispatch.dispatch('desktop-scheduled',daytime=True)
            duplicate=dispatch.dispatch('desktop-scheduled',daytime=True)
        self.assertEqual(executed['phase'],'screen_required')
        self.assertEqual(duplicate['stop_reason'],'duplicate_scheduled_dispatch')
        run.assert_called_once()
        saved=e.load(self.home/'dispatches'/executed['key']/'workday-report.json')
        self.assertEqual(saved['execution_seconds'],2)
        self.assertEqual(saved['calls'],dict(developer=0,review=0,lead=0))
        self.assertIsNone(e.ACTIVE_BUDGET)

    def test_pending_mode_preserves_legacy_ledger(self):
        path=self.home/'2026-12-26.budget.json'
        raw=b'{"calls": []}\n'
        path.write_bytes(raw)
        workday.require_legacy_allowed(e.ROOT,self.home)
        with self.assertRaisesRegex(e.Reject,'pending acceptance'):
            workday.activation(e.ROOT,self.home,'a'*40,self.policy)
        with self.meter().activity('offline-validation','manual'):
            self.clock.advance(2)
        self.assertEqual(path.read_bytes(),raw)

    def test_dispatch_timeout_uses_live_execution_budget(self):
        import time
        self.policy['execution_seconds']=1
        meter=workday.Meter(self.home,self.policy,wall=lambda:self.clock.now.timestamp())
        start=time.monotonic()
        with e.locked(self.home) as fd:
            meter.lock_fd=fd
            with patch.object(e,'ACTIVE_BUDGET',meter):
                with self.assertRaisesRegex(workday.Limit,'execution_budget_spent'):
                    with meter.activity('timeout','manual'):
                        e.bounded([sys.executable,'-B','-c','import time; time.sleep(8)'],
                                  self.home,10)
        self.assertLess(time.monotonic()-start,5)
        self.assertEqual(meter.report()['charged_seconds'],1)


    def test_same_day_policy_changes_cannot_replace_usage(self):
        with self.meter().activity('first-policy','manual'):
            self.clock.advance(3)
        path=self.home/'workday/2026-12-26.json'
        original=path.read_bytes()
        self.policy['execution_seconds'] += 1
        with self.assertRaisesRegex(e.Reject,'policy changed during workday'):
            self.meter()
        self.assertEqual(path.read_bytes(),original)

    def test_previously_used_legacy_allowance_blocks_daytime_activation(self):
        self.policy['status']='active'
        day=datetime.now(ZoneInfo(self.policy['timezone'])).date().isoformat()
        path=self.home/(day+'.budget.json')
        e.save(path,{'calls':[{'role':'review'}]})
        original=path.read_bytes()
        with self.assertRaisesRegex(e.Reject,'legacy allowance already used today'):
            workday.activation(e.ROOT,self.home,'a'*40,self.policy)
        self.assertEqual(path.read_bytes(),original)

    def test_activated_daytime_policy_cannot_spend_legacy_allowance(self):
        root=self.home/'source'
        self.policy['status']='active'
        e.save(root/workday.POLICY_PATH,self.policy)
        e.save(self.home/'workday-activation.json',{'candidate':'a'*40})
        with self.assertRaisesRegex(e.Reject,'use active daytime entry point'):
            workday.require_legacy_allowed(root,self.home)
