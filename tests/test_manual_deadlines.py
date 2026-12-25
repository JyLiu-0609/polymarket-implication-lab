"""Compare exact settlement windows before enabling any pricing."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from polyarb.logic import deterministic_review
from polyarb.util import Blocked, epoch, load_config
from polyarb.workbench import History, sample
import test_workbench


STAMP='2026-12-25T13:00:00+00:00'
FIXTURE=Path(__file__).with_name('deadline_study_markets.json')
SENATE=('7836558','7836559')
LORDS=('7892366','7892367')
BLOOMBERG=('3231229','3231230')
STRIPE=('7818413','7818414')


class ManualDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.markets=json.loads(FIXTURE.read_text())
        self.cfg=load_config()
        self.now=epoch(STAMP)
        self.enterContext(patch('polyarb.certificates.utc',return_value=STAMP))

    def study(self,pair):
        a,b=(dict(self.markets[mid],_fetched_at=STAMP) for mid in pair)
        client=test_workbench.TestClient(a,b,{})
        result=sample(*pair,10,self.cfg,client,clock=lambda:self.now)
        self.assertEqual(client.book_requests,0)
        return result

    def test_congress_start_limits_both_outcomes_after_both_creation_times(self):
        row=self.study(SENATE)
        self.assertEqual(row['reason'],'manual_deadline_review_pending')
        self.assertIsNone(row['result'])
        review=row['review']
        self.assertEqual(review['status'],'needs_review')
        measurement=review['certificate']['measurement']
        self.assertEqual(measurement['eligible_from'],'2027-01-03T12:00:00-05:00')
        self.assertTrue(all(epoch(m['createdAt'])<epoch(measurement['eligible_from']) for m in row['markets'].values()))
        self.assertEqual(deterministic_review(*map(self.markets.get,SENATE),self.now)['status'],'needs_review')

    def test_unclear_lower_bound_stays_visible_for_other_event_types(self):
        for pair in (LORDS,BLOOMBERG):
            with self.subTest(pair=pair):
                row=self.study(pair)
                self.assertEqual(row['reason'],'manual_deadline_start_unresolved')
                self.assertEqual(row['review']['status'],'needs_evidence')
                self.assertIsNone(row['review']['measurement']['eligible_from'])

    def test_reverse_witness_lands_strictly_between_both_deadlines(self):
        for pair in (SENATE,LORDS,BLOOMBERG):
            with self.subTest(pair=pair):
                row=self.study(pair[::-1])
                self.assertEqual(row['reason'],'manual_deadline_reverse_direction')
                self.assertEqual(row['review']['status'],'rejected')
                self.assertIn('pays 0',row['review']['counterexample_attempt'])
                m=row['review']['measurement']
                self.assertLess(epoch(m['cutoff_b']),epoch(m['reverse_witness']))
                self.assertLessEqual(epoch(m['reverse_witness']),epoch(m['cutoff_a']))

    def test_changed_event_membership_or_full_rule_cannot_inherit_review(self):
        self.markets[SENATE[0]]['events'][0]['id']='999'
        row=self.study(SENATE)
        self.assertEqual(row['reason'],'manual_deadline_market_changed')
        self.markets[SENATE[0]]['events'][0]['id']='1566311'
        self.markets[SENATE[0]]['description']+=' Changed commission requirement.'
        row=self.study(SENATE)
        self.assertEqual(row['reason'],'manual_deadline_market_changed')
        self.assertNotEqual(row['review']['status'],'proven')

    def test_reopened_study_rejects_result_without_original_conditions(self):
        tmp=Path(self.enterContext(TemporaryDirectory()))
        history=History(tmp/'observations.sqlite3')
        row=self.study(SENATE)
        history.save(row)
        self.assertEqual(history.read(row['id'])['reason'],'manual_deadline_review_pending')
        row['id']='0'*32
        row['review']['measurement']['eligible_from']=datetime(2026,12,15).isoformat()
        history.save(row)
        with self.assertRaisesRegex(Blocked,'manual_deadline_history_mismatch'):
            history.read(row['id'])

    def test_stripe_uses_its_own_contract_pair_and_verified_rulebook(self):
        body=b'%PDF-1.4\nfixture for the common official file\n'
        with patch('polyarb.workbench.fetch_document',return_value=body) as fetch, \
                patch('polyarb.rule_documents.PDF_SHA256',sha256(body).hexdigest()):
            row=self.study(STRIPE)
            self.assertEqual(row['reason'],'rule_document_review_pending')
            self.assertEqual(row['review']['reviewer'],'stripe-document-rule-v1')
            self.assertEqual(row['review']['measurement']['event'],'1560714')
            self.assertIn('Stripe',row['review']['measurement']['criterion'])
            self.assertEqual(row['rule_document']['sha256'],sha256(body).hexdigest())
            fetch.assert_called_once_with()
            fetch.reset_mock()
            foreign=self.study((STRIPE[0],BLOOMBERG[1]))
            self.assertEqual(foreign['reason'],'no_current_independent_proof')
            fetch.assert_not_called()
