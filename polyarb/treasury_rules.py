"""Review of the current, pinned daily U.S. Treasury par yield rules."""
import re

from .certificates import bind, require_checked
from .logic import deterministic_review
from .markets import tradable
from .scopes import Leg
from .util import Blocked, dec, epoch

REVIEWER = 'treasury-threshold-v1'
SOURCE = ('https://home.treasury.gov/resource-center/data-chart-center/interest-rates/'
          'TextView?type=daily_treasury_yield_curve&field_tdr_date_value=2027')
DEADLINE = '2028-01-01T04:59:00Z'
HIGH = Leg('8029977','1613980','98e9485d9b79dbbeb21967882171b14e426d56fedd7a8e5b6e8f2493dec306da',DEADLINE)
LOW = Leg('8029976','1613980','9a11ce18d041c314afdd370d24e1278c656a50f53de6e8db81efbea3468d1dd2',DEADLINE)
PAIR = frozenset((HIGH.market,LOW.market))
TITLE = re.compile(r'Will the 2-year Treasury yield hit (\d+\.\d{2})% in 2027\?')


def terms(market):
    match=TITLE.fullmatch(market['question'])
    if (not match or market.get('resolutionSource')!=SOURCE
            or any(market.get(key) is not None for key in ('missingDataPolicy','voidPolicy','cancellationPolicy'))):
        raise Blocked('treasury_threshold_market_changed')
    value=match[1]
    text=market['description']
    for phrase in (f'daily 2-year Treasury par yield curve rate is greater than or equal to {value}% '
                   'for any date from January 1, 2027 through December 31, 2027',
                   f'Treasury 2-year yield reaches or exceeds {value}%'):
        if text.count(phrase)!=1:
            raise Blocked('treasury_threshold_market_changed')
        text=text.replace(phrase,phrase.replace(f'{value}%','[threshold]%'),1)
    return dec(value),text


def evaluate(a,b,at,cfg,base):
    forward=a['id']==HIGH.market
    high,low=(a,b) if forward else (b,a)
    if (not HIGH.matches(high) or not LOW.matches(low)
            or high['conditionId']==low['conditionId']):
        raise Blocked('treasury_threshold_market_changed')
    for market in (a,b):
        tradable(market,at)
        require_checked(market,at,cfg)
    hi,rule_a=terms(high)
    lo,rule_b=terms(low)
    if rule_a!=rule_b or not lo<hi or any(epoch(m[key])>epoch('2027-01-01T00:00:00-05:00')
                                         for m in (a,b) for key in ('createdAt','startDate')):
        raise Blocked('treasury_threshold_market_changed')
    status,reason=('needs_review','treasury_threshold_review_pending') if forward else (
        'rejected','treasury_threshold_reverse_direction')
    witness=(f'An eligible daily observation at or above {hi}% also meets {lo}%. '
             'Independent review must check the shared correction and early settlement clauses.'
             if forward else
             f'If the highest valid 2027 observation is {lo}%, the lower threshold is YES '
             f'and the higher one is NO. NO({lo}%) + YES({hi}%) pays 0 per pair.')
    measurement=dict(event=HIGH.event,criterion='Published daily two-year Treasury par yield curve rate',
        source=SOURCE,first_date='2027-01-01',last_date='2027-12-31',operator='>=',
        level_a=str(hi if forward else lo),level_b=str(lo if forward else hi),
        reverse_witness={'maximum_yield_pct':str(lo),'basket_payout':'0'},
        review_status='independent_business_review_pending')
    return bind({**base,'reviewer':REVIEWER,'status':status,'reason':reason,
                 'measurement':measurement,'counterexample_attempt':witness},a,b,known_at=at)


def verify_saved(row):
    try:
        a,b=(row['markets'][row[key]] for key in ('a','b'))
        at=row['review']['certificate']['as_of']
        if not epoch(row['started_at'])<=at<=epoch(row['finished_at']):
            raise ValueError('decision time outside study')
        review=evaluate(a,b,at,row['config'],deterministic_review(a,b,at))
        if (review!=row['review'] or row['reason']!=review['reason'] or row['status']!='blocked'
                or row['records'] or row['requested'] is not None or row['result'] is not None):
            raise ValueError('saved Treasury decision mismatch')
    except (Blocked,AttributeError,KeyError,TypeError,ValueError,OverflowError) as exc:
        raise Blocked('treasury_threshold_history_mismatch') from exc
