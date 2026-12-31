"""Bind curated independent rule decisions to a single live trial direction."""
import json
import re

from . import benchmark_rules, fed_rate_rules, manual_deadlines, treasury_rules
from .certificates import bind, leg
from .rule_documents import DOCUMENT_CASES, document_review, require_market_pins
from .util import Blocked, RESOURCES, digest, epoch

SCHEMA = 'orbit-independent-rule-review/1'
REVIEWABLE = {
    'rule_document_review_pending',
    'manual_deadline_review_pending',
    'fed_threshold_review_pending',
    'treasury_threshold_review_pending',
    'benchmark_threshold_review_pending',
}


def assess(a,b,at,cfg,base,*,clock,load_document,stopped):
    """Use the same version-bound evidence in Workbench and public trials."""
    pair=frozenset((a['id'],b['id']))
    if case:=DOCUMENT_CASES.get(pair):
        require_market_pins(case,a,b)
        if stopped():
            raise Blocked('emergency_stop')
        body=load_document()
        if stopped():
            raise Blocked('emergency_stop')
        document,review=document_review(case,a,b,body,clock(),cfg,base)
        return review,document
    if case:=manual_deadlines.INDEX.get(pair):
        return manual_deadlines.evaluate(case,a,b,at,cfg,base),None
    if pair==fed_rate_rules.PAIR:
        return fed_rate_rules.evaluate(a,b,at,cfg,base),None
    if pair==treasury_rules.PAIR:
        return treasury_rules.evaluate(a,b,at,cfg,base),None
    if case:=benchmark_rules.INDEX.get(pair):
        return benchmark_rules.evaluate(case,a,b,at,cfg,base),None
    return base,None


def proposal_id(review):
    """Fingerprint the claim and its semantics while allowing current receipt times."""
    cert=review.get('certificate',{})
    status=review.get('status')
    reason=review.get('reason')
    if (status!='proven' and not (status=='needs_review' and reason in REVIEWABLE)
            or cert.get('verdict')!=status or cert.get('basis')!=reason
            or digest(cert)!=review.get('certificate_id')):
        raise Blocked('rule_not_eligible_for_independent_approval')
    legs=[{**item,'clarifications':{k:v for k,v in item['clarifications'].items() if k!='at'}}
          for item in cert['legs']]
    measurement=cert['measurement']
    if isinstance(measurement,dict):
        measurement={k:v for k,v in measurement.items() if k!='document_observed_at'}
    stable={**cert,'legs':legs,'measurement':measurement}
    stable.pop('as_of')
    return digest(dict(certificate=stable,counterexample=review.get('counterexample_attempt')))


def curated_reviews(path=None):
    data=json.loads((path or RESOURCES/'trial_rule_approvals.json').read_text())
    return {digest(receipt):receipt for receipt in data['approvals']}


def trial_approvals(plan,registry):
    """Select exact, curated review receipts. A plan cannot add to the registry."""
    opened=epoch(plan.get('registered_at'))
    approvals={}
    for case in plan['cases']:
        ref=case.get('business_review')
        record=registry.get(ref) if isinstance(ref,str) else None
        if not record:
            raise Blocked('independent_rule_approval_missing')
        if (not isinstance(record,dict) or digest(record)!=ref or record.get('schema')!=SCHEMA or record.get('decision')!='approve'
                or record.get('pair')!=case['pair'] or record.get('rules')!=case['rules']
                or not re.fullmatch('[0-9a-f]{64}',str(record.get('proposal','')))
                or not re.fullmatch('[0-9a-f]{40}',str(record.get('review_candidate','')))
                or not isinstance(record.get('evidence'),str) or not record['evidence'].strip()
                or epoch(record.get('reviewed_at'))>opened):
            raise Blocked('independent_rule_approval_invalid')
        approvals[':'.join(case['pair'])]=record
    return approvals


def approve_trial_proof(review,a,b,at,record):
    current=proposal_id(review)
    if (current!=record.get('proposal') or epoch(review['certificate']['as_of'])!=at
            or review['certificate']['legs']!=[leg(a),leg(b)]
            or record.get('pair')!=[a['id'],b['id']]
            or record.get('rules')!=[review['rule_hash_a'],review['rule_hash_b']]
            or epoch(record['reviewed_at'])>at):
        raise Blocked('independent_rule_proposal_changed')
    cert=review['certificate']
    return bind({**review,'reviewer':'orbit-independent-rule-v1','status':'proven',
                 'reason':'exact_independent_trial_rule_approval',
                 'measurement':dict(approval_ref=digest(record),proposal=current,
                     basis=cert['basis'],rule_measurement=cert['measurement'])},a,b,known_at=at)
