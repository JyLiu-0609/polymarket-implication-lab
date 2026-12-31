"""Historical proof supply is neither an event count nor a new price."""
import unittest

from polyarb.util import Blocked


def row(a,b,proof=False,stage='unrequested',key=None):
    return key or a+b,tuple(sorted((a,b))),'same',False,proof,stage


class PriorProofSupply(unittest.TestCase):
    def test_previous_round_only_not_same_group_or_future(self):
        from polyarb.review_window import pair_supply
        pool=[[row('1','2',True,'first_blocked'),row('2','1'),row('2','3',True)],
              [row('2','1',True,'repeat_priced'),row('3','2',True),row('1','3')]]
        report,labels=pair_supply({('1','3')},pool,[[1],[]])
        self.assertEqual(labels,[['proof_gap','pending_gap','proof_gap'],['proof_seen','proof_gap','other_seen']])
        self.assertEqual(report['proof_gap'],dict(visits=3,pairs=2,requested=1,versions=3))
        self.assertEqual(report['proof_seen']['requested'],1)
        self.assertEqual(report['pending_gap']['pairs'],1)

    def test_unrequested_repetition_does_not_create_a_prior_request(self):
        from polyarb.review_window import pair_supply
        p=[row('a','b',True)]
        result,_=pair_supply(set(),[p,p],[[],[]])
        self.assertEqual(result['proof_gap'],dict(visits=2,versions=1,pairs=1,requested=0))

    def test_first_conflict_is_unknown_and_repeat_is_not_backfilled(self):
        from polyarb.review_window import pair_supply
        with self.assertRaises(Blocked):
            pair_supply({('a','b')},[[row('a','b',True,'first_priced')]],[[]])
        # Outside this finite prefix the same pair may have already been requested.
        result,_=pair_supply(set(),[[row('a','b',True,'repeat_priced')]],[[]])
        self.assertEqual(result['proof_gap']['visits'],1)

    def test_missing_prior_or_misaligned_visit_is_not_zero(self):
        from polyarb.review_window import pair_supply
        for prior,slots in [(None,[[]]),(set(),[[1]]),(set(),[[0]]),(set(),[])]:
            with self.assertRaises(Blocked):
                pair_supply(prior,[[row('a','b',True)]],slots)

    def test_first_pair_is_not_necessarily_a_first_group(self):
        from polyarb.review_window import group_marks
        rows=[dict(first_quote=True,first_group=False,family='group'),
              dict(first_quote=True,first_group=True,family='new'),
              dict(first_quote=False,first_group=False,family='new'),{}]
        self.assertEqual(group_marks(rows,1),[False,True,None,None])
        for n in (True,None,2):
            self.assertEqual(group_marks(rows,n),[None]*4)
        rows[0].pop('first_group')
        self.assertEqual(group_marks(rows,1),[None]*4)
