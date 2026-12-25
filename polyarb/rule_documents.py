"""Document evidence for explicitly pinned IPO comparisons in the manual Workbench."""
import base64
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
import subprocess
from zoneinfo import ZoneInfo

from .certificates import bind, require_checked
from .logic import deterministic_review
from .markets import rule_hash, tradable
from .util import Blocked, epoch, utc


PDF_URL = 'https://polymarket-upload.s3.us-east-2.amazonaws.com/IPO+By+-+Rules.pdf'
PDF_SHA256 = '0090b94e63ecdc5d79b26fff983105a29b9d77e92c9e0071ca8fad06eaae056b'
MAX_BYTES = 96 * 1024
@dataclass(frozen=True)
class OfferingRules:
    issuer: str
    event: str
    early: tuple[str, str]
    late: tuple[str, str]

    @property
    def reviewer(self):
        return self.issuer.casefold()+'-document-rule-v1'


_OFFERINGS = (
    OfferingRules('Anduril','1560708',
        ('7818374','ec319f7a8c93b96275aadac62dbf6eb6c5542af406dd72793fa4e1b4985d528c'),
        ('7818375','3a03c2285b286d50e93a398f97113d8af65ac72cd30a062e5a46f3ae075f009c')),
    OfferingRules('Stripe','1560714',
        ('7818413','ce32ef75fd034ffc1746a22b257f1c76cc7a95dac4f2379765cf2762bb4bbb15'),
        ('7818414','7393384d2498ba5b6eda28de8f371fb5186e52d84176704f72d6c6917f790a00')),
)
DOCUMENT_CASES = {frozenset((case.early[0],case.late[0])):case for case in _OFFERINGS}
DOCUMENT_REVIEWERS = {case.reviewer for case in _OFFERINGS}



def fetch_document():
    """One bounded, uncredentialed HTTPS request to a fixed public source."""
    try:
        proc = subprocess.run(['curl','--disable','--silent','--show-error','--fail',
            '--proto','=https','--max-time','4','--limit-rate','32K','--max-filesize',str(MAX_BYTES),
            '--write-out','\n%{http_code}', PDF_URL], capture_output=True,timeout=5)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise Blocked('rule_document_unavailable') from exc
    payload, _, status = proc.stdout.rpartition(b'\n')
    if proc.returncode or status != b'200':
        raise Blocked('rule_document_unavailable')
    return payload


def require_market_pins(case, a, b):
    tz = ZoneInfo('America/New_York')
    cutoffs = []
    for market in (a,b):
        early=(market['id']==case.early[0])
        mid,pin=case.early if early else case.late
        date=(2027,6,30) if early else (2027,12,31)
        until=datetime(*date,23,59,tzinfo=tz)
        if (market['id'] != mid or rule_hash(market) != pin or not market.get('description','').endswith(PDF_URL)
                or [str(e['id']) for e in (market.get('events') or [])] != [case.event]
                or epoch(market['endDate']) != until.timestamp()):
            raise Blocked('rule_document_market_changed')
        cutoffs.append(until)
    if (a['conditionId']==b['conditionId']
            or any(market.get(key) is not None for market in (a,b)
                   for key in ('missingDataPolicy','voidPolicy','cancellationPolicy'))):
        raise Blocked('rule_document_market_changed')
    return cutoffs


def document_review(case, a, b, body, at, cfg, base):
    at = epoch(utc(at))
    cutoff_a, cutoff_b = require_market_pins(case,a,b)
    for market in (a,b):
        tradable(market,at)
        require_checked(market,at,cfg)
    if not 0 < len(body) <= MAX_BYTES or not body.startswith(b'%PDF-'):
        raise Blocked('rule_document_format')
    if sha256(body).hexdigest() != PDF_SHA256:
        raise Blocked('rule_document_changed')
    doc={'url':PDF_URL,'sha256':PDF_SHA256,'bytes':len(body),'observed_at':utc(at),
         'pdf_base64':base64.b64encode(body).decode('ascii')}
    forward = cutoff_a < cutoff_b
    reason = 'rule_document_review_pending' if forward else 'rule_document_reverse_direction'
    measurement = {
        'event':case.event,'document_url':PDF_URL,'document_sha256':PDF_SHA256,
        'document_observed_at':doc['observed_at'],
        'pricing_cutoff_a':cutoff_a.isoformat(),'pricing_cutoff_b':cutoff_b.isoformat(),
        'document_cutoff_a':(cutoff_a+timedelta(days=4)).isoformat(),
        'document_cutoff_b':(cutoff_b+timedelta(days=4)).isoformat(),
        'criterion':f'Common qualifying {case.issuer} IPO and publication of all required evidence.',
        'analysis':'June pricing and publication deadlines are contained in the December deadlines.',
        'review_status':'independent_business_review_pending',
    }
    verdict = {**base,'reviewer':case.reviewer,'status':'needs_review' if forward else 'rejected',
               'reason':reason,'measurement':measurement,
               'counterexample_attempt':('An eligible August IPO cannot make June YES and December NO.'
                   if forward else 'A qualifying August IPO with timely documents gives December YES and June NO. '
                                   'NO(December) plus YES(June) pays 0.')}
    return doc, bind(verdict,a,b,known_at=at)


def verify_saved_document(row):
    """Rebuild the recorded document decision using the saved bytes and receipt time."""
    doc=row['rule_document']
    try:
        a,b=(row['markets'][row[key]] for key in ('a','b'))
        encoded=doc['pdf_base64']
        if len(encoded)>4*((MAX_BYTES+2)//3):
            raise ValueError('oversized attachment')
        body=base64.b64decode(encoded,validate=True)
        at=epoch(doc['observed_at'])
        if not epoch(row['started_at'])<=at<=epoch(row['finished_at']):
            raise ValueError('attachment time outside study')
        case=DOCUMENT_CASES[frozenset((a['id'],b['id']))]
        rebuilt,review=document_review(case,a,b,body,at,row['config'],deterministic_review(a,b,at))
        if (doc!=rebuilt or review!=row['review'] or review['reason']!=row['reason']
                or row['status']!='blocked' or row['records'] or row['result'] is not None):
            raise ValueError('attachment, relation or outcome mismatch')
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError) as exc:
        raise Blocked('rule_document_history_mismatch') from exc
