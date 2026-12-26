import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts.observe_quote_transports import load_control_plan, sample_guard


class QuoteTransportControl(TestCase):
    def test_control_plan_only_admits_distinct_pinned_single_market_pairs(self):
        with TemporaryDirectory() as folder:
            p=Path(folder)/'plan.json'
            case=dict(anchor='A literal binary complement',market='1234',rule='a'*64,event='45')
            plan=dict(registered_at='2026-12-25T14:40:00Z',seconds=1800,interval=60,cases=[case])
            p.write_text(json.dumps(plan))
            self.assertEqual(load_control_plan(p),plan)
            for invalid in ({**plan,'interval':55},{**plan,'cases':[case,case]},
                            {**plan,'cases':[{**case,'rule':'unversioned'}]}):
                p.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    load_control_plan(p)

    def test_control_classifies_clock_anomalies_stop_and_window_end_separately(self):
        self.assertIsNone(sample_guard(False,100,1000,120,1020,1800))
        self.assertEqual(sample_guard(False,100,1000,120,1030,1800),'clock_discontinuity')
        self.assertEqual(sample_guard(True,100,1000,120,1020,1800),'emergency_stop')
        self.assertEqual(sample_guard(False,100,1000,1900,2800,1800),'window_closed')

    def test_fixed_warmup_does_not_start_early_on_depth_or_wait_beyond_budget(self):
        from scripts.observe_quote_transports import wait_for_warmup

        class Clock:
            now=100.

            def sleep(self, seconds):
                self.now+=seconds

            def monotonic(self):
                return self.now

        for depth_arrives,expected in ((True,'connected'),(False,'connecting')):
            clock=Clock()
            states=[]
            def status():
                state='connected' if depth_arrives and clock.now>=101 else 'connecting'
                states.append(state)
                return {'state':state,'frames':int(state=='connected')}
            observed=wait_for_warmup(8,status,lambda:None,clock.monotonic,clock.sleep)
            self.assertEqual(clock.now,108.)
            self.assertEqual(observed['final_state'],expected)
            self.assertEqual(observed['first_depth_seconds'],1. if depth_arrives else None)

    def test_fixed_warmup_does_not_continue_across_stop_or_clock_jump(self):
        from scripts.observe_quote_transports import wait_for_warmup

        for error in ('emergency_stop','clock_discontinuity'):
            with self.subTest(error=error):
                observed=wait_for_warmup(8,lambda:None,lambda:error)
                self.assertEqual(observed['outcome'],error)
                self.assertIsNone(observed['first_depth_seconds'])
