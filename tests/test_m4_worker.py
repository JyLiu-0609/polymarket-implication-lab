import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from polyarb.worker import schedule, score, elapsed_credit, run
from polyarb.store import Store
from polyarb.util import Blocked, load_config


class Worker(unittest.TestCase):
    def test_no_denominator_shrink_and_gaps(self):
        plan=schedule(0,86400,300,60)
        pulse=dict(state='finished',at=86400,runtime=300)
        r=score(plan,[dict(slot=0,at=0,published=200,stream=dict(
            state='no_frames_retry_next_scan',verified_intervals=[[1,3],[1,3],[3,5],[5,60]],
            priceable_intervals=[[3,5],[10,12]])),dict(slot=1,at=300,failure='HTTP 429')],pulse,86400)
        self.assertEqual(r['scheduled_wall_seconds'],86400)
        self.assertEqual(r['actual_runtime_seconds'],300)
        self.assertEqual(r['requested_observation_seconds'],17280)
        self.assertEqual(r['verified_observation_seconds'],4)
        self.assertEqual(r['priceable_seconds'],2)
        self.assertEqual(len(r['missing_slots']),286)
        self.assertEqual(len(r['gaps_over_15_minutes']),1)
        self.assertFalse(r['meets_duration_and_coverage'])
        early=score(plan,[],pulse,15)
        self.assertEqual(early['requested_observation_seconds'],17280)
        self.assertEqual(early['elapsed_wall_seconds'],15)
        self.assertFalse(early['accepted'])

    def test_clock_sleep_and_reversal(self):
        for wall,mono in ((-2,3),(800,3),(800,800),(5,0)):
            self.assertEqual(elapsed_credit(wall,mono),(0,1))
        self.assertEqual(elapsed_credit(3,3),(3,0))

    def test_full_fake_day_counts_each_slot_once_but_never_certifies(self):
        plan=schedule(100,86400,300,60)
        rows=[]
        for i in range(288):
            a=100+300*i
            windows=[[a+k,a+k+2] for k in range(0,56,2)]
            rows.append(dict(slot=i,at=a,published=a+100,
                        stream=dict(state='completed',verified_intervals=windows,priceable_intervals=windows[:2])))
        r=score(plan,rows,dict(state='finished',runtime=86400),86500)
        self.assertTrue(r['meets_duration_and_coverage'])
        self.assertFalse(r['accepted'])
        self.assertEqual(r['priceable_seconds'],4*288)
        with self.assertRaises(Blocked):
            score(plan,rows+rows[:1],{},86500)

    def test_storage_full_no_scan_and_no_restart(self):
        with tempfile.TemporaryDirectory() as d, patch('polyarb.worker.Scout.cycle') as cycle:
            cfg=dict(load_config(),discovery_storage_limit_bytes=1)
            self.assertEqual(run(d,cfg,60,60,30)['result']['state'],'storage_limit')
            cycle.assert_not_called()
            self.assertFalse(Store(d).get('control','watch'))
            with self.assertRaisesRegex(Blocked,'new_empty'):
                run(d,cfg,60,60,30)

    def test_pause_and_emergency_never_resume(self):
        for key in ('emergency_stop','watch'):
            with tempfile.TemporaryDirectory() as d:
                def disable(scout):
                    Store(d).put('control',key,key!='watch')
                    raise Blocked('simulated_failure')
                with patch('polyarb.worker.Scout.cycle',autospec=True,side_effect=disable) as cycle:
                    report=run(d,load_config(),60,60,30)
                    self.assertEqual(cycle.call_count,1)
                    self.assertEqual(report['result']['state'],'stopped')
                    self.assertFalse(Store(d).get('control','watch'))
