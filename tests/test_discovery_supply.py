import unittest

from polyarb.review_window import supply_record
from polyarb.util import utc


class DiscoverySupply(unittest.TestCase):
    def test_initial_gate_and_post_refresh_are_different(self):
        probe=12340.0
        row=dict(at=utc(probe),minimum=50,available=37,selected=0)
        gate=supply_record(row,probe,12341)
        self.assertEqual(gate['outcome'],'short')
        self.assertEqual(gate['shortfall'],13)
        self.assertEqual(gate['age'],1)
        low=supply_record(dict(row,available=60,selected=42),probe,12341)
        self.assertEqual(low['outcome'],'after_refresh')
        self.assertEqual(low['shortfall'],8)
        # Refresh can replace a representative. Do not infer that inference ran.
        high=supply_record(dict(row,available=50,selected=50),probe,12341)
        self.assertEqual(high['outcome'],'sufficient')
        self.assertEqual(high['shortfall'],0)

    def test_dont_infer_enablement_or_current_state(self):
        self.assertEqual(supply_record(None,None,22222),{'state':'missing'})
        self.assertEqual(supply_record(None,11111,22222)['state'],'unresolved')
        data=dict(at=utc(10000),minimum=50,available=37,selected=0)
        self.assertEqual(supply_record(data,11000,12000)['state'],'unresolved')
        self.assertEqual(supply_record(data,10000,13000)['age'],3000)
        for change in (dict(minimum=0),dict(available=False),dict(selected=-1),
                       dict(selected=1),dict(at=utc(13000))):
            self.assertEqual(supply_record(dict(data,**change),10000,12000)['state'],'unknown')
        self.assertEqual(supply_record(data,None,12000)['state'],'unknown')
        self.assertEqual(supply_record(data,11000,9000)['state'],'unknown')

    def test_frozen_ranking_cannot_clear_the_gate_even_with_extra_catalog(self):
        import json
        from polyarb.util import Blocked
        from scripts.replay_advisor_supply import SAMPLE,replay
        data=json.loads(SAMPLE.read_text())
        results=replay(data)
        self.assertEqual([x['selected'] for x in results.values()],[37,39,40,42])
        self.assertEqual(results['expanded']['upper_bound'],46)
        self.assertTrue(all(r['selected']<=r['upper_bound']<data['minimum'] for r in results.values()))
        data['minimum']=30
        with self.assertRaises(Blocked):
            replay(data)
