from copy import deepcopy
import unittest

from polyarb.certificates import check_binding
from polyarb.util import Blocked, digest, epoch, utc
from test_fed_rate_rules import RuleStudy


class TrialRuleApproval(RuleStudy,unittest.TestCase):
    def make_case(self):
        from polyarb.trial_rule_approval import proposal_id

        row=self.study()
        proof=row['review']
        approval=dict(schema='orbit-independent-rule-review/1',decision='approve',
                      pair=[row['a'],row['b']],
                      rules=[proof['rule_hash_a'],proof['rule_hash_b']],
                      proposal=proposal_id(proof),reviewed_at='2026-12-25T14:09:00Z',
                      review_candidate='a'*40,evidence='synthetic fixture')
        case=dict(pair=approval['pair'],rules=approval['rules'],business_review=digest(approval))
        markets=[row['markets'][mid] for mid in case['pair']]
        return case,approval,markets,proof

    def test_exact_proposal_preserves_fresh_rule_receipts_but_needs_curated_approval(self):
        from polyarb.certificates import bind
        from polyarb.trial_rule_approval import approve_trial_proof, proposal_id, trial_approvals

        case,approval,markets,proof=self.make_case()
        current=deepcopy(markets)
        for m in current:
            m['_fetched_at']=utc(self.now+1)
            m['_clarification_check']['at']=utc(self.now+1)
        fresh=bind(proof,*current,known_at=self.now+1)
        self.assertNotEqual(fresh['certificate_id'],proof['certificate_id'])
        self.assertEqual(proposal_id(fresh),proposal_id(proof))
        plan=dict(cases=[case],registered_at='2026-12-25T14:10:00Z')
        with self.assertRaisesRegex(Blocked,'independent_rule_approval_missing'):
            trial_approvals(plan,{})
        qualified=trial_approvals(plan,{digest(approval):approval})
        sealed=approve_trial_proof(fresh,*current,self.now+1,qualified[':'.join(case['pair'])])
        check_binding(sealed,*current)
        self.assertEqual(sealed['certificate']['measurement']['approval_ref'],digest(approval))
        self.assertEqual(proof['status'],'needs_review')

    def test_changed_logic_or_later_approval_stays_blocked(self):
        from polyarb.certificates import bind
        from polyarb.trial_rule_approval import approve_trial_proof, trial_approvals

        case,approval,(a,b),proof=self.make_case()
        changed=bind(dict(proof,measurement=dict(proof['measurement'],operator='>')),a,b,known_at=self.now)
        with self.assertRaisesRegex(Blocked,'independent_rule_proposal_changed'):
            approve_trial_proof(changed,a,b,self.now,approval)
        future=dict(approval,reviewed_at=utc(self.now+100))
        case=dict(case,business_review=digest(future))
        with self.assertRaisesRegex(Blocked,'independent_rule_approval_invalid'):
            trial_approvals(dict(cases=[case],registered_at=utc(self.now)),{digest(future):future})

    def test_missing_evidence_and_reverse_verdicts_cannot_be_promoted(self):
        from polyarb.certificates import bind
        from polyarb.trial_rule_approval import approve_trial_proof, proposal_id

        _,approval,(a,b),proof=self.make_case()
        for state in ('needs_evidence','rejected','unreviewed'):
            changed=bind(dict(proof,status=state),a,b,known_at=self.now)
            with self.assertRaisesRegex(Blocked,'rule_not_eligible_for_independent_approval'):
                proposal_id(changed)
            with self.assertRaises(Blocked):
                approve_trial_proof(changed,a,b,self.now,approval)

    def test_admission_never_requests_books_when_review_binds_a_different_proposal(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from polyarb.store import Store
        from scripts.observe_orbit_shadow import setup
        from test_workbench import TestClient

        case,approval,markets,_=self.make_case()
        case['event']='1550180'
        key=':'.join(case['pair'])
        invalid_client=TestClient(*markets,{})
        valid_client=TestClient(*markets,{})
        with TemporaryDirectory() as tmp, patch('scripts.observe_orbit_shadow.time.time',return_value=self.now):
            store=Store(Path(tmp))
            with patch('polyarb.certificates.utc',return_value=utc(self.now)):
                _,failed=setup(dict(cases=[case]),self.cfg,invalid_client,store,
                               approvals={key:dict(approval,proposal='f'*64)})
                _,continued=setup(dict(cases=[case]),self.cfg,valid_client,store,approvals={key:approval})
        self.assertEqual(failed[key],'independent_rule_proposal_changed')
        self.assertEqual(invalid_client.book_requests,0)
        self.assertEqual(continued[key],'missing_rest_constraints')
        self.assertEqual(valid_client.book_requests,1)
