import os
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from polyarb.http import Http
from polyarb.store import Store
from polyarb.util import Blocked, load_config
from polyarb import worker


def stuck(conn, path, cfg):
    conn.send(('phase','scan'))
    time.sleep(15)


def lost(conn, path, cfg):
    os._exit(17)


def finished(conn, path, cfg):
    conn.send(('phase','stream'))
    conn.send(('done',None,None))


class Reliability(unittest.TestCase):
    def test_curl_outer_timeout_is_a_transport_failure(self):
        with patch.dict(os.environ, POLYARB_HTTP_TRANSPORT='curl'), \
             patch('polyarb.http.subprocess.run', side_effect=subprocess.TimeoutExpired('curl', 1)):
            with self.assertRaisesRegex(Blocked, 'curl_process_timeout'):
                Http(dict(load_config(), retries=0)).get('https://example.invalid')

    def test_late_and_unpublished_cannot_substitute_for_current_slot(self):
        schedule = worker.schedule(100, 86400, 300, 60)
        row = dict(slot=0, at=100, published=500, stream={'state':'completed'})
        pulse = dict(state='running', at=501, last_book_success=dict(at=501))
        score = worker.score(schedule, [row], pulse, 501)
        self.assertFalse(score['ready'])
        self.assertEqual(score['late_publications'], [0])
        self.assertEqual(score['requested_observation_seconds'], 17280)

    def test_distinct_evidence_not_assumed_causes(self):
        from polyarb.supervision import classify
        self.assertEqual(classify(470, 3, []), 'wall_monotonic_divergence')
        self.assertEqual(classify(-2, 3, []), 'wall_reversed')
        self.assertEqual(classify(45, 45, []), 'heartbeat_gap_unknown')
        self.assertEqual(classify(45, 45, ['sleep_overlap']), 'host_sleep_overlap')
        self.assertEqual(classify(3, 3, []), 'normal')

    def test_timeout_abrupt_exit_and_clean_next_child(self):
        from polyarb.supervision import supervise
        with tempfile.TemporaryDirectory() as path:
            s = Store(path)
            s.put('control','watch',True)
            for func, seconds, expected in ((stuck, 1.2, 'cycle_deadline'),
                                            (lost, 5, 'child_exit'), (finished, 5, None)):
                with self.subTest(func=func):
                    row = {}
                    supervise(s, {}, time.time()+seconds, row, target=func)
                    self.assertEqual(row.get('failure'), expected)
                    if func is stuck:
                        self.assertEqual(row['last_phase'], 'scan')
                    if func is lost:
                        self.assertEqual(row['exit_code'],17)
                    self.assertFalse(row['child_alive'])

    def test_pause_never_spawns(self):
        from polyarb.supervision import supervise
        with tempfile.TemporaryDirectory() as path:
            s = Store(path)
            row = {}
            supervise(s, {}, time.time()+5, row, target=lost)
            self.assertEqual(row['failure'], 'control_stopped')
            self.assertNotIn('exit_code', row)

    def test_missed_slots_and_gaps_preserve_unknown(self):
        plan = worker.schedule(100, 86400, 300, 60)
        rows = [dict(slot=0, at=105, failure='curl_transport_error:28'),
                dict(slot=2, at=735, failure='cycle_deadline', last_phase='scan')]
        r = worker.score(plan, rows, dict(state='running',at=200), 1100)
        self.assertFalse(r['worker_alive'])
        self.assertEqual(r['unpublished_slots'],[0,2])
        self.assertEqual(r['missing_slots'],[1,3])
        self.assertEqual(r['launch_delay_max_seconds'], 35)
        self.assertEqual(r['collector_evidence'], 'heartbeat_stale_cause_unknown')
        self.assertEqual(r['failure_classes'], {'transport_timeout':1,'cycle_deadline':1})


    def test_unfit_late_launch_is_recorded_without_a_child(self):
        from polyarb.supervision import supervise
        with tempfile.TemporaryDirectory() as path:
            s = Store(path)
            s.put('control','watch',True)
            row = {}
            supervise(s, {'discovery_stream_seconds':60}, time.time()+7, row, target=lost)
            self.assertNotIn('exit_code',row)
            self.assertEqual(row['failure'],'late_start_no_full_window')

    def test_power_log_rejects_wake_requests_and_clips_overlaps(self):
        from scripts.reliability_audit import power_intervals, overlap
        spans = power_intervals([
            "2026-12-23 01:27:43 +0800 Sleep Entering Sleep state due to Clamshell",
            "2026-12-23 01:27:44 +0800 Wake Requests [not an actual wake]",
            "2026-12-23 01:35:40 +0800 Wake Wake from Deep Idle",
            "2026-12-23 01:37:00 +0800 Sleep Entering Sleep state due to Maintenance"])
        self.assertEqual(len(spans),1)
        self.assertEqual(spans[0][1]-spans[0][0],477)
        self.assertEqual(overlap(10,40,[(0,20),(15,30),(35,50)]),25)
        self.assertIsNone(overlap(10,40,None))

    def test_exit_after_publication_does_not_drop_or_repost(self):
        from polyarb.supervision import supervise
        with tempfile.TemporaryDirectory() as path:
            s = Store(path)
            s.put('control','watch',True)
            row = {}
            result = supervise(s,{},time.time()+6,row,target=after_commit)
            self.assertEqual(result['id'],'published')
            self.assertTrue(row['recovered_publication'])
            self.assertEqual(row['failure'],'child_exit')
            self.assertEqual(len(s.all('scout_round')),1)


def after_commit(conn, path, cfg):
    s = Store(path)
    s.put('scout_round','published',{'id':'published'})
    s.put('latest','run',{'id':'published'})
    os._exit(19)
