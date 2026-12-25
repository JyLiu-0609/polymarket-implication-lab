import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from polyarb.store import Store
from polyarb.supervision import supervise
from polyarb.util import utc
from polyarb.worker import report, schedule, score


def tick(t):
    return dict(at=t, receipt_at=t, latest_exchange_at=t, pairs=1, priceable_until=t+4)


def leave_tick(conn, path, cfg):
    Store(path).put('connection', 'measurement_tick', tick(time.time()))
    if cfg['exit'] == 'crash':
        os._exit(17)
    if cfg['exit'] == 'deadline':
        time.sleep(10)
    conn.send(('done', None, None))


class TickIntegrity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = Store(tmp.name)
        self.now = time.time()
        self.s.put('worker', 'plan', schedule(self.now-310, 86400, 300, 60))
        self.s.put('worker', 'pulse', dict(state='running', at=self.now))
        self.s.put('control', 'watch', True)
        self.s.put('measurement_slot', '0',
                   dict(slot=0, at=self.now-310, published=self.now-20, stream={}))

    def result(self):
        return report(self.s.directory)['result']

    def test_crash_clean_exit_and_timeout_revoke_live_tick(self):
        for mode in ('crash', 'clean', 'deadline'):
            with self.subTest(mode=mode):
                row = dict(slot=1, at=time.time())
                seconds = 1.2 if mode == 'deadline' else 6
                supervise(self.s, {'exit': mode}, time.time()+seconds, row, target=leave_tick)
                self.assertFalse(row['child_alive'])
                if mode == 'crash':
                    self.assertEqual(row['exit_code'], 17)
                    self.assertEqual(row['failure'], 'child_exit')
                if mode == 'deadline':
                    self.assertEqual(row['failure'], 'cycle_deadline')
                r = self.result()
                self.assertTrue(r['worker_alive'])
                self.assertFalse(r['quote_priceable'])
                self.assertFalse(r['ready'])
                self.assertFalse((r['latest_tick'] or {}).get('pairs'))

    def test_stop_and_pause_apply_immediately_without_faking_parent_exit(self):
        self.s.put('connection', 'measurement_tick', tick(self.now))
        self.s.put('worker', 'pulse', dict(state='running', at=self.now,
                                          last_book_success={'at': self.now}))
        self.assertTrue(self.result()['quote_priceable'])
        for watch, emergency in ((True, True), (False, False)):
            with self.subTest(watch=watch, emergency=emergency):
                self.s.put('control', 'watch', watch)
                self.s.put('control', 'emergency_stop', emergency)
                r = self.result()
                self.assertTrue(r['worker_alive'])
                self.assertFalse(r['quote_priceable'])
                self.assertFalse(r['market_data_ready'])
                self.assertFalse(r['ready'])
                self.assertEqual(self.s.get('connection', 'measurement_tick'), tick(self.now))

    def test_preflight_refusal_revokes_tick(self):
        self.s.put('connection', 'measurement_tick', tick(self.now))
        row = {}
        supervise(self.s, {}, self.now-1, row, target=leave_tick)
        self.assertEqual(row['failure'], 'cycle_deadline')
        self.assertFalse(self.result()['quote_priceable'])

    def test_independent_expiry_after_two_sampling_intervals(self):
        plan = schedule(100, 86400, 300, 60)
        rows = [dict(slot=5, at=1600, published=1700, stream={})]
        for age in (0, 3.999, 4, 4.001, 21):
            with self.subTest(age=age):
                point = dict(tick(1701-age), priceable_until=1710)
                pulse = dict(state='running', at=1701, latest_tick=point)
                r = score(plan, rows, pulse, 1701)
                self.assertEqual(r['quote_priceable'], age < 4)
                self.assertEqual(r['fresh_stream'], age < 4)


class Chronology(unittest.TestCase):
    def setUp(self):
        self.plan = schedule(100, 86400, 300, 60)

    def test_entire_day_before_launch_cannot_pass(self):
        rows = []
        for i in range(288):
            a = 100+i*300
            spans = [[a+j, a+j+2] for j in range(0, 60, 2)]
            rows.append(dict(slot=i, at=a+200, published=a+280, stream=dict(
                state='completed', verified_intervals=spans, priceable_intervals=spans)))
        r = score(self.plan, rows, dict(state='finished', runtime=86400), 86500)
        self.assertEqual(r['requested_observation_seconds'], 17280)
        self.assertEqual(r['verified_observation_seconds'], 0)
        self.assertEqual(r['priceable_seconds'], 0)
        self.assertFalse(r['meets_duration_and_coverage'])
        self.assertIn('invalid_chronology', r['permanent_blockers'])

    def test_partial_intervals_are_not_reconstructed_from_impossible_endpoints(self):
        spans = [[109, 111], [111, 113], [118, 120], [120, 122], [130, 132]]
        row = dict(slot=0, at=110, published=120, stream=dict(
            state='completed', verified_intervals=spans, priceable_intervals=spans))
        r = score(self.plan, [row], {}, 150)
        self.assertEqual(r['verified_observation_seconds'], 4)
        self.assertEqual(r['priceable_seconds'], 4)
        self.assertTrue(r['chronology_issues'])

    def test_future_and_reversed_publications_cannot_supply_counts_or_readiness(self):
        for at, published in ((110, 151), (110, 105), (99, 150), (110, float('nan'))):
            with self.subTest(at=at, published=published):
                row = dict(slot=0, at=at, published=published, first=15, last_valid=utc(112),
                           stream=dict(state='completed', observations={'ok': 7},
                                       verified_intervals=[[110, 112]]))
                r = score(self.plan, [row], dict(state='running', at=150, latest_tick=tick(150)), 150)
                self.assertEqual(r['counts'], {})
                self.assertEqual(r['observations'], {})
                self.assertIsNone(r['last_valid_pair_at'])
                self.assertEqual(r['complete_rounds'], 0)
                self.assertEqual(r['verified_observation_seconds'], 0)
                self.assertFalse(r['ready'])
                self.assertTrue(r['chronology_issues'])

    def test_bad_timing_blocks_a_high_coverage_day(self):
        rows = []
        for i in range(288):
            a = 100+i*300
            spans = [[a+j, a+j+2] for j in range(0, 60, 2)]
            rows.append(dict(slot=i, at=a, published=a+60,
                             stream=dict(state='completed', verified_intervals=spans)))
        pulse = dict(state='finished', runtime=86400)
        self.assertTrue(score(self.plan, rows, pulse, 86500)['meets_duration_and_coverage'])
        rows[0]['at'] += 2
        r = score(self.plan, rows, pulse, 86500)
        self.assertEqual(r['verified_observation_seconds'], 17278)
        self.assertFalse(r['meets_duration_and_coverage'])

    def test_independent_sql_audit_quarantines_bad_timing(self):
        with tempfile.TemporaryDirectory() as path:
            s = Store(path)
            s.put('worker', 'plan', self.plan)
            for i, published in enumerate((120, 450, 90000)):
                a = 100+i*300
                spans = [[a, a+2], [a+10, a+12], [a+20, a+22]] if i == 0 else [[a+10, a+12]]
                rid = str(i)
                shared = dict(first=1, repeat=0, first_groups=1, valid=1, positive=0, trades=0,
                              stream=dict(ticks=1, verified_intervals=spans, priceable_intervals=spans))
                s.put('measurement_slot', rid, dict(slot=i, run=rid, at=a+10, published=published, **shared))
                s.put('scout_round', rid, dict(id=rid, published_at=utc(published), **shared))
                s.put('eviction', rid, {'reason': 'test'})
            script = Path(__file__).resolve().parents[1]/'scripts'/'audit_worker.py'
            proc = subprocess.run([sys.executable, str(script), path], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            r = json.loads(proc.stdout)
            self.assertEqual(r['requested'], 17280)
            self.assertEqual(r['verified'], 4)
            self.assertEqual(r['priceable'], 4)
            self.assertEqual(r['complete_rounds'], 2)
            self.assertEqual(r['totals']['first'], 2)
            self.assertTrue(r['issues'])
