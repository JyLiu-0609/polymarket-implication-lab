"""Scope a title match to a rule-reading aid. No price authorization."""
import unittest
from polyarb.review_window import deadline_hint, deadline_detail


def case():
    a=dict(id='A',question='Will State enact a policy by December 31, 2026?',
           description='A law is signed between market creation and the specified date, 11:59 PM ET.',
           createdAt='2026-01-01T10:30:00.123450Z',endDate='2027-01-01T04:59:00Z',
           events=[dict(id='G')],resolutionSource='Agency',negRisk=False)
    b=dict(a,id='B',question='Will State enact a policy by June 30, 2027?',
           createdAt='2026-01-01T10:30:00.000100Z',endDate='2027-07-01T03:59:00Z')
    return a,b


class DateInspection(unittest.TestCase):
    def test_directed_overlap_not_a_proof(self):
        a,b=case()
        self.assertEqual(deadline_hint(a['question'],b['question']),'earlier')
        x=deadline_detail(a,b)
        self.assertEqual(x['window'],'contained')
        self.assertNotIn('proven',str(x))
        self.assertEqual(deadline_detail(b,a)['window'],'ends_later')
        b['createdAt']='2026-01-01T10:30:00.123451Z'
        x=deadline_detail(a,b)
        self.assertEqual(x['window'],'earlier_start')
        self.assertEqual(x['gap_us'],1)
        self.assertEqual(deadline_detail(b,a)['window'],'ends_later')

    def test_no_shared_subject_or_invalid_dates(self):
        a,b=case()
        for q in (None,'',a['question'],b['question'].replace('State','Village'),
                  b['question'].replace('by','through'),b['question'].replace('June','February')):
            self.assertIsNone(deadline_hint(a['question'],q))
            self.assertIsNone(deadline_detail(a,dict(b,question=q)))

    def test_evidence_disagreement_and_unknown_starts(self):
        a,b=case()
        for override in (dict(resolutionSource='Other'),dict(events=[{'id':'other'}]),
                dict(clarifications=['changed']),dict(negRisk=True),dict(additionalContext='different'),
                dict(description='not identical'),dict(id='A'),dict(endDate='2027-07-01T04:59:00Z'),
                dict(createdAt='2026-01-01'),dict(createdAt='2026-01-01T10:30:00.123456789Z'),
                dict(createdAt='2029-01-01T10:30:00Z')):
            with self.subTest(override=override):
                self.assertEqual(deadline_detail(a,dict(b,**override))['window'],'check_rules')
        for text in ('by the specified date, 11:59 PM ET.', 'by 11:59 PM EET',
                     a['description']+' Otherwise use the last fair market price.'):
            self.assertNotEqual(deadline_detail(dict(a,description=text),dict(b,description=text))['window'],'contained')

    def test_replay_requires_exact_version_and_deduplicates(self):
        from polyarb.markets import rule_hash
        from polyarb.util import digest,utc
        from scripts.audit_deadline_scope import classify
        a,b=case()
        ha,hb=rule_hash(a),rule_hash(b)
        key=digest(['A','B',ha,hb])
        c=dict(queue_key=key,a='A',b='B',rule_hash_a=ha,rule_hash_b=hb,
               decision='needs_review',status='needs_review',origin='live',family='events:G',
               reason='model_budget_exhausted')
        r=dict(id='one',mode='LIVE_PUBLIC_DATA_PAPER_ONLY',started_at=utc(1),finished_at=utc(2),
               coverage=dict(baselines=0,semantic_pairs_reviewed=1,transient_reviews=0),
               review_counts={'needs_review':1},positive_snapshot_quotes=0,candidates=[c],
               quote_attempts=0,valid_quotes=0)
        x=dict(id='one',started=utc(1),at=utc(2),published=3,checks=[],first=0,
               repeat=0,valid=0,run=r)
        self.assertEqual(classify([x,x],{ha:a,hb:b})['categories'],{'contained':1})
        self.assertEqual(classify([x],{ha:a,hb:dict(b,description='changed')})['categories'],
                         {'unavailable':1})
        c['reason']='live_AI_not_configured'
        self.assertEqual(classify([x],{ha:a,hb:b})['versions'],0)

    def test_containment_cannot_dispose_of_later_confirmation(self):
        a,b=case()
        text=a['description']+' This market may remain open for three calendar days (ET) after the specified date.'
        d=deadline_detail(dict(a,description=text),dict(b,description=text))
        self.assertEqual(d['window'],'contained')
        self.assertTrue(d['late_confirmation'])
        self.assertIsNone(deadline_detail(a,b)['late_confirmation'])
