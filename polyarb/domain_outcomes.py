"""Link a fixed six-domain comparison to the local catalog. Read-only and reference-only."""
from collections import Counter
from hashlib import sha256
import json

from .market_catalog import market_body, unpack
from .rule_comparison import fields
from .util import Blocked, RESOURCES, digest, utc

ARMS=('ordinary','portfolio')


def pin(m):
    # Titles, complete rule text, event labels, fallback terms and original read.
    return digest([fields(m),m.get('_fetched_at'),m.get('_event_target')])


def linked(db,mid,expected):
    row=db.execute('SELECT body FROM markets WHERE id=?',(mid,)).fetchone()
    if row is None:
        return 'missing',None
    m=unpack(row)
    if m['id']!=mid or not m.get('description') or pin(m)!=expected:
        return 'different',None
    return 'exact',market_body(m)


def counts(rows):
    if len({tuple(sorted([r['a'],r['b']])) for r in rows})!=len(rows):
        raise Blocked('duplicate_domain_pair')
    verdicts=Counter(r['verdict'] for r in rows)
    return dict(slots=len(rows),groups=len({tuple(r['events']) for r in rows}),
                subjects=len({r['subject'] for r in rows}),
                outside_prior=len({r['subject'] for r in rows if not r['known']}),
                topics=len({r['topic'] for r in rows}-{'unknown'}),
                proven=verdicts['proven'],rejected=verdicts['rejected'],
                unknown=len(rows)-verdicts['proven']-verdicts['rejected'],
                without_checks=sum(not r['clarifications'] for r in rows),
                requested=0,priced=None)


def study(db):
    """Same two original placement lists. No selection, backfill or book access."""
    data=(RESOURCES/'domain_outcomes.json').read_text()
    if sha256(data.encode()).hexdigest()!='7cdaf0cc366695d3945b43aa21ec9f8ba0438cd1f07ba9e0a6fccadeda1c4383':
        raise Blocked('domain_receipt_mismatch')
    receipt=json.loads(data)
    groups={arm:[r for r in receipt['rows'] if arm in r['slots']] for arm in ARMS}
    if any(len(rows)!=12 or sorted(r['slots'][arm] for r in rows)!=list(range(1,13))
           or counts(rows)!=receipt['arms'][arm] for arm,rows in groups.items()):
        raise Blocked('domain_receipt_mismatch')
    for row in receipt['rows']:
        pair=[linked(db,row[leg],ref) for leg,ref in zip(('a','b'),row['pins'],strict=True)]
        row['states']=[state for state,_ in pair]
        if row['states']==['exact','exact']:
            row['markets']=[m for _,m in pair]
    return dict(receipt,read_at=utc())
