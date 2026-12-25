import json
from pathlib import Path
import unittest

from polyarb.util import digest
from scripts.check_orbit_holdout import readiness


class HoldoutReadinessTests(unittest.TestCase):
    def test_prior_event_excludes_sibling_market_pairs_known_only_to_study(self):
        root=Path(__file__).resolve().parents[1]
        b=json.loads((root/'data/v1_rule_cases.json').read_text())['markets'][0]
        a=dict(b,id='8000001',question='Will US unemployment reach at least 5.5% in 2026?',
               groupItemTitle='5.5%')
        data=dict(at=1798190000.,prev=[],excluded=[],rules={m['id']:m for m in (a,b)})
        key=digest(data)
        unrelated=dict(study='control',cases=[dict(event='15515',pair=['12','13'])])
        prior=dict(study='older labor pilot',cases=[dict(event='138976',pair=['18','19'])])
        self.assertEqual(readiness(data,key,[unrelated])['counts']['eligible_to_consider_for_freeze'],1)
        checked=readiness(data,key,[prior])
        self.assertEqual(checked['counts']['eligible_to_consider_for_freeze'],0)
        self.assertEqual(checked['counts']['in_prior_study'],1)
        self.assertEqual(checked['books_requested'],0)
        with self.assertRaisesRegex(ValueError,'frozen input'):
            readiness(data,'0'*64,[prior])
