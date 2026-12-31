import unittest
from unittest.mock import patch

from polyarb.expanded import nested, predicate, registry


class ReviewedFamilyTests(unittest.TestCase):
    def setUp(self):
        self.reviewed = {r['reviewed_event']:r for r in registry().values() if 'reviewed_event' in r}

    def market(self, event, short, listed, ident):
        return dict(id=ident, question=short, groupItemTitle=listed, outcomes=['Yes','No'],
                    clobTokenIds=[ident+'-Y',ident+'-N'], negRisk=False, version='v1',
                    resolutionMechanism='oracle', endDate='2027-05-01T04:00:00Z', events=[{'id':event}])

    def test_same_event_strict_and_inclusive_predicates_keep_their_direction(self):
        for event, question, title, lows, highs, operator in (
            ('138976','Will US unemployment reach at least {}% in 2026?','{}%','5.0','5.5','>='),
            ('1508525','Will NVIDIA guide Q1 FY2028 revenue above ${}B?','Above ${}B','137.5','142.5','>'),
            ('1611853','WTI Crude Oil (WTI) closes above ${} on December 28?','${}','76','77','>'),
        ):
            with self.subTest(event=event), patch('polyarb.expanded.signature',return_value=self.reviewed[event]['signature']):
                a=self.market(event,question.format(highs),title.format(highs),'1')
                b=self.market(event,question.format(lows),title.format(lows),'2')
                self.assertEqual(predicate(a).operator,operator)
                self.assertEqual(nested(a,b)['status'],'proven')
                self.assertEqual(nested(b,a)['status'],'rejected')

    def test_gemini_and_anthropic_promote_only_bound_measurements(self):
        for event,short,label,a,b in (
            ('1360353','Will Gemini Krypton debut at a score of at least {} by June 30, 2027?','{}+','1540','1520'),
            ('1537486','Will Anthropic (ANT) guide 2027 revenue above ${}B?','${} billion','150','140'),
        ):
            with self.subTest(event=event), patch('polyarb.expanded.signature',return_value=self.reviewed[event]['signature']):
                left=self.market(event,short.format(a),label.format(a),'1')
                right=self.market(event,short.format(b),label.format(b),'2')
                self.assertEqual(nested(left,right)['status'],'proven')
                self.assertEqual(nested(right,left)['status'],'rejected')
                self.assertIsNone(nested(left,dict(right,events=[{'id':'another release'}])))

    def test_unmatched_listed_threshold_binary_tokens_and_exception_policy_stop_proof(self):
        case = self.market('138976','Will US unemployment reach at least 5.5% in 2026?','5.5%','1')
        with patch('polyarb.expanded.signature',return_value=self.reviewed['138976']['signature']):
            self.assertIsNotNone(predicate(case))
            for change in (
                {'groupItemTitle':'5.0%'},
                {'events':[{'id':'unreviewed'}]},
                {'events':[{'id':'138976'},{'id':'other'}]},
                {'clobTokenIds':['repeated','repeated']},
                {'outcomes':['Higher','Lower']},
                {'voidPolicy':'allow manual override'},
                {'clarifications':['different series']},
            ):
                with self.subTest(change=change):
                    self.assertIsNone(predicate({**case,**change}))
