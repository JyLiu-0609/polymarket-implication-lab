import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from polyarb.util import Blocked, epoch, load_config
from polyarb.workbench import History, sample
from test_workbench import TestClient


AT = '2026-12-25T14:45:00Z'
FIXTURES = Path(__file__).parent / 'fixtures' / 'orbit_treasury_artemis.json'


class NewFamilyReview(TestCase):
    def study(self, indexes, change=None):
        markets=json.loads(FIXTURES.read_text())
        a,b=(markets[i] for i in indexes)
        if change:
            change(a)
        client=TestClient(a,b,{})
        with patch('polyarb.certificates.utc',return_value=AT):
            row=sample(a['id'],b['id'],20,load_config(),client,clock=lambda:epoch(AT))
        self.assertEqual(client.book_requests,0)
        self.assertIsNone(row['result'])
        self.assertIsNone(row['requested'])
        self.assertEqual(row['records'],[])
        with TemporaryDirectory() as tmp:
            history=History(Path(tmp)/'study.sqlite3')
            history.save(row)
            self.assertEqual(history.read(row['id'])['review'],row['review'])
            if row['review']['reviewer']=='treasury-threshold-v1':
                row['id']='9'*32
                row['review']['certificate']['measurement']['operator']='<='
                history.save(row)
                with self.assertRaisesRegex(Blocked,'treasury_threshold_history_mismatch'):
                    history.read(row['id'])
        return row

    def test_common_treasury_observation_and_reverse_counterexample(self):
        row=self.study((0,1))
        self.assertEqual(row['reason'],'treasury_threshold_review_pending')
        measurement=row['review']['certificate']['measurement']
        self.assertEqual((measurement['level_a'],measurement['level_b']),('5.00','4.95'))
        self.assertEqual((measurement['first_date'],measurement['last_date']),('2027-01-01','2027-12-31'))
        row=self.study((1,0))
        self.assertEqual(row['reason'],'treasury_threshold_reverse_direction')
        self.assertEqual(row['review']['certificate']['measurement']['reverse_witness'],
                         {'maximum_yield_pct':'4.95','basket_payout':'0'})

    def test_artemis_preserves_creation_gap_and_refutes_reverse(self):
        row=self.study((2,3))
        self.assertEqual(row['reason'],'manual_deadline_start_unresolved')
        self.assertEqual(row['review']['certificate']['measurement']['unmatched_start_seconds'],0.543525)
        self.assertEqual(row['markets'][row['a']]['startDate'],row['markets'][row['b']]['startDate'])
        row=self.study((3,2))
        self.assertEqual(row['reason'],'manual_deadline_reverse_direction')
        self.assertIn('pays 0',row['review']['counterexample_attempt'])

    def test_rule_change_does_not_inherit_treasury_review(self):
        row=self.study((0,1),lambda leg:leg.update(description=leg['description']+' Extra policy.'))
        self.assertEqual(row['reason'],'treasury_threshold_market_changed')
