"""Version-bound Workbench evidence for the 2027 Fed upper-bound pair."""
import re

from .certificates import bind, require_checked
from .logic import deterministic_review
from .markets import tradable
from .scopes import Leg
from .util import Blocked, dec, epoch

REVIEWER = 'fed-threshold-v1'
SOURCE = 'https://www.federalreserve.gov/monetarypolicy/openmarket.htm'
OPEN = '2027-01-01T00:00:00-05:00'
CLOSE = '2027-12-31T23:59:00-05:00'
DEADLINE = '2028-01-01T04:59:00Z'
NARROW = Leg('7773996','1550180','69e4d2f682778dfdb044a8a29fc432f6a297bc891446f34ec3c2c468cf041a87',DEADLINE)
BROAD = Leg('7773995','1550180','fddcfd7232b6f9d22253c34aea246850f098899bf8e929aa568e9497f0f8390f',DEADLINE)
PAIR = frozenset((NARROW.market,BROAD.market))
TITLE = re.compile(r"Will the Fed's upper bound reach ([0-9]+(?:\.[0-9]+)?)% or lower in 2027\?")


def terms(market):
    match=TITLE.fullmatch(market['question'])
    if (not match or market.get('resolutionSource')!=SOURCE
            or any(market.get(key) is not None for key in ('missingDataPolicy','voidPolicy','cancellationPolicy'))):
        raise Blocked('fed_threshold_market_changed')
    value=match[1]
    normalized,count=re.subn(rf'\bat or below {re.escape(value)}%', 'at or below [threshold]%',
                             market['description'])
    if count!=2:
        raise Blocked('fed_threshold_market_changed')
    return dec(value),normalized


def evaluate(a,b,at,cfg,base):
    forward=a['id']==NARROW.market
    narrow,broad=(a,b) if forward else (b,a)
    if (not NARROW.matches(narrow) or not BROAD.matches(broad)
            or narrow['conditionId']==broad['conditionId']):
        raise Blocked('fed_threshold_market_changed')
    for market in (a,b):
        tradable(market,at)
        require_checked(market,at,cfg)
    lo,rule_a=terms(narrow)
    hi,rule_b=terms(broad)
    if rule_a!=rule_b or not lo<hi or any(epoch(m[key])>epoch(OPEN) for m in (a,b)
                                         for key in ('createdAt','startDate')):
        raise Blocked('fed_threshold_market_changed')
    status,reason=('needs_review','fed_threshold_review_pending') if forward else (
        'rejected','fed_threshold_reverse_direction')
    counterexample=(f'The same effective upper-bound observation at or below {lo}% is also at or below {hi}%.'
                    if forward else
                    f'If the minimum effective upper bound in the window is exactly {hi}%, the {hi}% market is YES '
                    f'and the {lo}% market is NO. NO({hi}%) + YES({lo}%) pays zero per pair.')
    measurement=dict(event=NARROW.event,criterion='FOMC effective upper bound of the federal funds target range',
                     source=SOURCE,start=OPEN,cutoff=CLOSE,operator='<=',
                     level_a=str(lo if forward else hi),level_b=str(hi if forward else lo),
                     reverse_witness={'minimum_upper_bound_pct':str(hi),'basket_payout':'0'},
                     review_status='independent_business_review_pending')
    return bind({**base,'reviewer':REVIEWER,'status':status,'reason':reason,
                 'measurement':measurement,'counterexample_attempt':counterexample},a,b,known_at=at)


def verify_saved(row):
    try:
        a,b=(row['markets'][row[key]] for key in ('a','b'))
        at=row['review']['certificate']['as_of']
        if not epoch(row['started_at'])<=at<=epoch(row['finished_at']):
            raise ValueError('decision time outside study')
        result=evaluate(a,b,at,row['config'],deterministic_review(a,b,at))
        if (result!=row['review'] or result['reason']!=row['reason'] or row['status']!='blocked'
                or row['records'] or row['result'] is not None or row['requested'] is not None):
            raise ValueError('saved Fed rule decision differs')
    except (Blocked,AttributeError,KeyError,TypeError,ValueError,OverflowError) as exc:
        raise Blocked('fed_threshold_history_mismatch') from exc
