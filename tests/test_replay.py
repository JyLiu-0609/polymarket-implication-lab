import unittest
from polyarb.replay import replay

class RealCaptureReplayTests(unittest.TestCase):
    def test_published_captures_reproduce_real_depth_costs(self):
        rows=replay()
        self.assertEqual(len(rows),3)
        self.assertTrue(all(r['reproduced'] for r in rows))
        self.assertTrue(all(r['net_floor']<0 for r in rows))
