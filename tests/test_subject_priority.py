"""Synthetic cases for the offline selector. No online claims."""
import unittest
from unittest.mock import patch

from scripts.check_subject_priority import allocate, choose, score, history_index, direction_audit


class SubjectPriorityTests(unittest.TestCase):
    def test_no_partial_events_reuse_and_soft_defer(self):
        rows=[[1,2,[1]],[2,1,[1]],[3,4,[]],[5,6,[3,4]],[7,8,[4]],
              [9,10,[3]],[11,12,[5]],[13,14,[6]]]
        data=dict(rows=rows,prior=[4])
        x=allocate(data,{3,5},2,1)
        self.assertEqual(x['control']['selected'],[5,6])
        self.assertEqual(x['deferred']['selected'],[6,7])
        self.assertEqual(x['pool_flags'],[5])
        self.assertEqual(x['overlap'],1)
        self.assertEqual(allocate(data,{5},3,1)['deferred']['selected'],[6,7,5])
        self.assertEqual(choose(rows,[3,4,5,6],[],2),[3,6])

    def test_exclude_both_previous_arms_and_all_members(self):
        rows=[[1,2,[1]],[2,1,[1]],[3,4,[2,3]],[3,5,[3]],[6,7,[4]]]
        x=allocate(dict(rows=rows,prior=[]),set(),1,2)
        self.assertEqual(x['excluded_event_ids'],3)
        self.assertEqual(x['control']['selected'],[4])

    def test_different_capacity_is_not_an_improvement(self):
        rows=[[0,1,[9]],[1,2,[1,2]],[1,3,[1]],[2,4,[2]]]
        with self.assertRaisesRegex(ValueError,'unequal'):
            allocate(dict(rows=rows,prior=[]),{1},2,1)

    @patch('scripts.check_subject_priority.deterministic_review')
    def test_missed_proof_reported_separately(self,review):
        review.side_effect=lambda a,b,at:dict(status='proven' if a==0 else 'needs_review',reason='fixture')
        data=dict(rows=[[0,1,[1]],[2,3,[2]]],prior=[])
        source=dict(universe=list(range(4)),at=30,rows=[dict(a=0,b=1),dict(a=2,b=3)])
        x=score(data,dict(control=dict(selected=[0]),deferred=dict(selected=[1]),pool_flags=[0]),source)
        self.assertEqual(x['lost'][0]['status'],'proven')
        self.assertEqual(x['lost'],x['flag_audit'])
        self.assertEqual(x['deferred'][0]['count'],1)

    def test_prior_evidence_needs_finished_study_and_actual_attempt(self):
        plan=dict(cases=[dict(pair=['A','B'],event='1',rules=['x','y']),
                         dict(pair=['C','D'],event='2',rules=['z','w'])])
        result=dict(ended_at='2026-01-01T00:00:00Z',pairs={
            'A:B':dict(scheduled_attempts=7),'C:D':dict(scheduled_attempts=0)})
        self.assertEqual(history_index(plan,result,1800000000),{('A','B'):('1',['x','y'],7)})
        with self.assertRaises(ValueError):
            history_index(plan,result,1700000000)

    @patch('scripts.check_subject_priority.rule_hash',lambda m:m['id'])
    @patch('scripts.check_subject_priority.retrieve')
    @patch('scripts.check_subject_priority.deterministic_review')
    def test_reverse_templates_and_event_overlap_are_not_new_proofs(self,review,retrieve):
        review.side_effect=lambda a,b,at:dict(status='proven' if a['id']=='B' else 'rejected')
        retrieve.return_value=([dict(a='B',b='A',retrieval='existing',priority=-2)],[])
        src=dict(universe={k:dict(id=k,events=[dict(id='1')]) for k in 'AB'},
                 at=42,rows=[dict(a='A',b='B')],prior=[])
        x=direction_audit(src,{('A','B'):('1',['A','B'],7)})
        self.assertEqual(x['template_proofs'],{'existing':1})
        self.assertEqual(x['outside_group_index'],1)
        self.assertEqual(x['outside_both'],0)
        self.assertEqual(x['exact_prior_directions'],[])
        x=direction_audit(src,{('B','A'):('1',['A','changed'],7)})
        self.assertEqual(x['exact_prior_directions'],[])
        x=direction_audit(src,{('B','A'):('1',['B','A'],7)})
        self.assertEqual(x['exact_prior_directions'][0]['attempts'],7)
