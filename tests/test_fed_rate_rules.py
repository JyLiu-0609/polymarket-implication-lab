from decimal import Decimal
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from polyarb.certificates import check_binding
from polyarb.util import Blocked, epoch, load_config, utc
from polyarb.workbench import sample
from test_workbench import TestClient


class RuleStudy:
    def setUp(self):
        self.markets=json.loads(Path(__file__).with_name('fed_2027_rule_pair.json').read_text())
        self.now=epoch('2026-12-25T14:10:00Z')
        for m in self.markets:
            m['_fetched_at']=utc(self.now)
        self.cfg=load_config()

    def study(self, left=0, right=1):
        a,b=self.markets[left],self.markets[right]
        client=TestClient(a,b,{})
        with patch('polyarb.certificates.utc',return_value=utc(self.now)):
            row=sample(a['id'],b['id'],Decimal('12'),self.cfg,client,clock=lambda:self.now)
        self.assertEqual(client.book_requests,0)
        self.assertEqual(row['records'],[])
        return row


class FedRuleEvidence(RuleStudy,TestCase):
    def test_fixed_window_nesting_stops_before_any_quote_pending_review(self):
        row=self.study()
        result=row['review']
        self.assertEqual(row['reason'],'fed_threshold_review_pending')
        self.assertEqual(result['status'],'needs_review')
        self.assertEqual(result['measurement']['level_a'],'3.25')
        self.assertEqual(result['measurement']['level_b'],'3.5')
        with self.assertRaisesRegex(Blocked,'certificate'):
            check_binding(result,*[row['markets'][mid] for mid in (row['a'],row['b'])])

    def test_reverse_has_explicit_zero_payout_witness(self):
        row=self.study(1,0)
        self.assertEqual(row['review']['status'],'rejected')
        self.assertEqual(row['review']['measurement']['reverse_witness']['minimum_upper_bound_pct'],'3.5')
        self.assertEqual(row['review']['measurement']['reverse_witness']['basket_payout'],'0')

    def test_changed_fallback_or_new_missing_data_policy_cannot_reuse_fed_assessment(self):
        for field,value in (('description','A different criterion.'),('missingDataPolicy','operator discretion'),
                            ('resolutionSource','https://example.invalid')):
            with self.subTest(field=field):
                original=self.markets[1]
                try:
                    self.markets[1]={**original,field:value}
                    self.assertEqual(self.study()['reason'],'fed_threshold_market_changed')
                finally:
                    self.markets[1]=original

    def test_reopened_record_recomputes_the_public_rule_comparison(self):
        from copy import deepcopy
        from polyarb.fed_rate_rules import verify_saved

        row=self.study()
        verify_saved(row)
        changed=deepcopy(row)
        changed['review']['measurement']['reverse_witness']['basket_payout']='1'
        with self.assertRaisesRegex(Blocked,'fed_threshold_history_mismatch'):
            verify_saved(changed)


class CrossDeadlineEvidence(RuleStudy,TestCase):
    def setUp(self):
        super().setUp()
        self.markets=json.loads(Path(__file__).with_name('arena_cross_event_rules.json').read_text())
        for market in self.markets:
            market['_fetched_at']=utc(self.now)

    def test_different_event_ids_share_measurement_but_not_the_opening(self):
        row=self.study()
        proof=row['review']['measurement']
        self.assertEqual(row['reason'],'manual_deadline_start_unresolved')
        self.assertEqual(proof['events'],['1508457','1508458'])
        self.assertEqual(proof['unmatched_start_seconds'],6.151929)
        self.assertEqual(self.study(1,0)['reason'],'manual_deadline_reverse_direction')
