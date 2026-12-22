"""Exact common-observation rule families. No title-only proof or inferred data."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from .markets import token
from .util import Blocked, dec, epoch

CPI_TEXT = '''This market will resolve to “Yes” if the Consumer Price Index (CPI) increased by greater than the listed percent over the 12 month period ending with any month in 2026 according to the monthly Bureau of Labor Statistics (BLS) reports. Otherwise, this market will resolve to "No".

The resolution source for this market will be the BLS Consumer Price Index reports released for each month of 2026 (https://www.bls.gov/bls/news-release/cpi.htm). Resolution of this market will take place upon release of the aforementioned data.

This market may not resolve to "No" until the December 2026 report is issued. Once the December 2026 report is issued, any revisions to previously released CPI figures will not be counted toward this market's resolution. If the CPI report for December 2026 is not issued by January 31, 2027, 11:59 PM ET, this market will resolve based on CPI figures which have already been made available by the BLS.

Note: the resolution source for this market will be the official monthly BLS CPI news release which reports inflation over 12 month periods to only one decimal point (e.g. 2.9%). Thus, this is the level of precision that will be used when resolving the market.'''

MONTH_TEXT = '''This market will immediately resolve to "Yes" if any Binance 1 minute candle for {symbol}/USDT during the month specified in the title (from 00:00 AM ET on the first day to 11:59 PM ET on the last), has a final High price equal to or greater than the price specified in the title. Otherwise, this market will resolve to "No."

The resolution source for this market is Binance, specifically the {symbol}/USDT High prices available at https://www.binance.com/en/trade/{symbol}_USDT, with the chart settings on "1m" for one-minute candles selected on the top bar.

Please note that the outcome of this market depends solely on the price data from the Binance {symbol}/USDT trading pair. Prices from other exchanges, different trading pairs, or spot markets will not be considered for the resolution of this market.'''

CLOSE_TEXT = '''This market will resolve to "Yes" if the Binance 1 minute candle for {symbol}/USDT closing at 12:00 in the ET timezone (noon) on the date specified in the title has a final "Close" price higher than the price specified in the title. Otherwise, this market will resolve to "No".

The resolution source for this market is Binance, specifically the {symbol}/USDT "Close" prices currently available at https://www.binance.com/en/trade/{symbol}_USDT with "1m" and "Candles" selected on the top bar.

Please note that this market is about the price according to Binance {symbol}/USDT, not according to other exchanges or trading pairs.

Price precision is determined by the number of decimal places in the source.'''

LOW_TEXT = MONTH_TEXT.replace('High', 'Low').replace('or greater than', 'or lower than')

ASSETS = {'Bitcoin': 'BTC', 'Ethereum': 'ETH', 'Solana': 'SOL', 'XRP': 'XRP'}
CPI_QUESTION = re.compile(r'Will inflation reach more than ([0-9]+(?:\.[0-9])?)% in 2026\?')
MONTH_QUESTION = re.compile(
    r'Will (Bitcoin|Ethereum|Solana|XRP) reach \$([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+(?:\.[0-9]+)?) in December\?')


CLOSE_QUESTION = re.compile(
    r'Will the price of (Bitcoin|Ethereum|Solana|XRP) be above \$([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+(?:\.[0-9]+)?) on ([A-Z][a-z]+) ([0-9]{1,2})\?')
LOW_QUESTION = re.compile(MONTH_QUESTION.pattern.replace(' reach ', ' dip to '))
MONTHS = "January February March April May June July August September October November December".split()


SCORE_QUESTION = re.compile(r'Will "([^"\n]{1,120})" score at least (100|[1-9]?[0-9]) on the Rotten Tomatoes Tomatometer\?')
SCORE_TEXT = """This market will resolve to "Yes" if the displayed Rotten Tomatoes "All Critics" Tomatometer score for {film} is at least equal to the specified number at 10:00 AM ET on {check}. Otherwise, this market will resolve to "No".

If, for any reason, the resolution data is unavailable at this market's specified end time, the resolution source will be checked until the relevant data is available. This market will resolve to "No" if no data is available by {cutoff}, 11:59 PM ET."""


def film_event(m):
    events=m.get('events')
    if isinstance(events,list) and len(events)==1 and isinstance(events[0],dict):
        eid=str(events[0].get('id') or '')
        if eid.isascii() and eid.isdecimal():
            return eid
    return None


def movie(m, match, body):
    film, score = match.groups()
    try:
        check = datetime.fromtimestamp(epoch(m.get('endDate')), ZoneInfo('America/New_York'))
        if max(epoch(m.get(k)) for k in ('createdAt','startDate')) >= check.timestamp():
            return None
    except (ValueError, OverflowError, OSError):
        return None
    def label(day):
        return f'{MONTHS[day.month-1]} {day.day}, {day.year}'
    if (check.weekday() != 0 or check.strftime('%H:%M:%S.%f') != '10:00:00.000000'
            or m.get('resolutionSource') != '' or film.strip() != film
            or body != SCORE_TEXT.format(film=film, check=label(check),
                                         cutoff=label(check+timedelta(days=4))).split()):
        return None
    return ('Tomatometer:'+check.date().isoformat()+':'+film, dec(score))


def noon(m, match, body):
    symbol, price, month, day = match.groups()
    symbol = ASSETS[symbol]
    if (m.get('resolutionSource') != f'https://www.binance.com/en/trade/{symbol}_USDT'
            or body != CLOSE_TEXT.format(symbol=symbol).split()):
        return None
    try:
        et = ZoneInfo('America/New_York')
        end = datetime.fromtimestamp(epoch(m.get('endDate')), et)
        start = datetime.fromtimestamp(epoch(m.get('createdAt')), et)
    except (ValueError, OverflowError, OSError):
        return None
    if (end.strftime('%H:%M:%S.%f') != '12:00:00.000000' or day != str(end.day)
            or month != MONTHS[end.month-1] or not 0 < (end-start).total_seconds() <= 32*86400):
        return None
    return (symbol+'USDT_close_'+end.isoformat(), dec(price.replace(',', '')))


def observation(m):
    """Return a common observation identity and its threshold, in source units."""
    if (m.get('clarifications') or m.get('additionalContext') or m.get('negRisk') is not False
            or m.get('resolutionMechanism') != 'oracle'):
        return None
    try:
        token(m, 'yes')  # also verifies a distinct NO outcome
    except Blocked:
        return None
    question = m.get('question') or ''
    body = (m.get('description') or '').split()
    cpi = CPI_QUESTION.fullmatch(question)
    if (cpi and m.get('version') == 'v1' and m.get('fallbackResolutionType') == 'none'
            and m.get('resolutionSource') == 'https://www.bls.gov/bls/news-release/cpi.htm'
            and m.get('endDate') == '2027-01-01T04:59:00Z' and body == CPI_TEXT.split()):
        return ('BLS_CPI_2026', dec(cpi[1]))
    film = SCORE_QUESTION.fullmatch(question)
    if film and m.get('version') in ('v1','v2') and m.get('fallbackResolutionType') == 'equal_split':
        if m.get('sportsMarketType'):
            return None
        if m['version']=='v1' and (not film_event(m) or m.get('groupItemTitle')!=film[2]+'+'):
            return None
        return movie(m, film, body)
    daily = CLOSE_QUESTION.fullmatch(question)
    if daily and m.get('version') == 'v2' and m.get('fallbackResolutionType') == 'equal_split':
        return noon(m, daily, body)
    dip = LOW_QUESTION.fullmatch(question)
    month = dip or MONTH_QUESTION.fullmatch(question)
    # Only the full-month December 2026 issuance. Later creation-relative
    # contracts in the same event explicitly exclude earlier price action.
    if (month and m.get('version') == 'v2' and m.get('fallbackResolutionType') == 'equal_split'
            and m.get('endDate') == '2027-01-01T05:00:00Z'):
        try:
            created = epoch(m.get('createdAt'))
        except Blocked:
            return None
        if not epoch('2026-12-01T05:00:00Z') <= created < epoch('2026-12-02T05:00:00Z'):
            return None
        symbol = ASSETS[month[1]]
        if (m.get('resolutionSource') == f'https://www.binance.com/en/trade/{symbol}_USDT'
                and body == (LOW_TEXT if dip else MONTH_TEXT).format(symbol=symbol).split()):
            return (symbol + ('USDT_low_Dec2026' if dip else 'USDT_Dec2026'), dec(month[2].replace(',', '')))
    return None


def common_threshold(a, b):
    left, right = observation(a), observation(b)
    if not left or not right or left[0] != right[0]:
        return None
    family, high = left
    low = right[1]
    cpi = family == 'BLS_CPI_2026'
    spec = {'family': family, 'source': a['resolutionSource'], 'timezone': 'America/New_York',
            'operator': '>' if cpi else '>=', 'threshold_a': str(high), 'threshold_b': str(low)}
    if family.startswith('Tomatometer:'):
        event=film_event(a)
        if a['version']!=b['version'] or event!=film_event(b):
            return None
        if event:
            spec.update(film_event=event)
        spec.update(source='Rotten Tomatoes All Critics Tomatometer (explicit in both rules)',
                    metric='Displayed score, percentage points', check_at=a['endDate'],
                    fallback='First available score until Friday 23:59 ET, then both resolve No.')
        if high < low:
            return {'status':'rejected','reason':'lower_score_does_not_imply_higher',
                    'measurement':spec,'counterexample_attempt':
                    f'A score of {high} meets A only. NO(A)+YES(B) pays 0.'}
        return {'status':'proven','reason':'same_film_time_critics_and_score_cutoff',
                'measurement':spec,'counterexample_attempt':
                'Any score meeting A meets B. If no score arrives by the shared cutoff both resolve No.'}
    if '_close_' in family:
        spec.update(operator='>', metric='Binance spot final 1m Close, USDT',
                    close_at=family.split('_close_')[1])
        if high < low:
            return {'status':'rejected','reason':'lower_close_does_not_imply_higher',
                    'measurement':spec,'counterexample_attempt':
                    f'Close at {low} is strictly above A only. NO(A)+YES(B) pays 0.'}
        return {'status':'proven','reason':'same_noon_close_and_nested_thresholds',
                'measurement':spec,'counterexample_attempt':
                'The same final one-minute close strictly above A is strictly above B.'}
    if '_low_' in family:
        spec.update(operator='<=', metric='Binance spot final 1m Low, USDT',
                    start='2026-12-01T00:00:00-05:00', end_exclusive='2027-01-01T00:00:00-05:00')
        if high > low:
            return {'status':'rejected','reason':'higher_low_does_not_imply_lower',
                    'measurement':spec,'counterexample_attempt':
                    f'A monthly minimum of {high} meets A only. NO(A)+YES(B) pays 0.'}
        return {'status':'proven','reason':'same_month_low_and_nested_thresholds',
                'measurement':spec,'counterexample_attempt':
                'Any final Low at or below A also satisfies the higher B threshold.'}
    if cpi:
        spec.update(metric='BLS published 12-month CPI change, percentage points, one decimal',
                    observation_months='2026-01 through 2026-12 inclusive',
                    revisions='Ignore subsequent revisions once the December report is issued.',
                    missing_december='Use available BLS reports at 2027-01-31 23:59 ET.')
    else:
        spec.update(metric='Binance spot final 1m High, USDT',
                    start='2026-12-01T00:00:00-05:00', end_exclusive='2027-01-01T00:00:00-05:00')
    if high < low:
        # With strict > and tenths precision, equality at B triggers only A.
        witness = low if cpi else high
        return {'status': 'rejected', 'reason': 'lower_threshold_does_not_imply_higher',
                'measurement': spec, 'counterexample_attempt':
                f'An eligible maximum of {witness} gives A=1 and B=0. NO(A)+YES(B) pays 0.'}
    return {'status': 'proven', 'reason': 'common_observations_and_nested_thresholds',
            'measurement': spec, 'counterexample_attempt':
            'Each qualifying A observation qualifies for B on the same record. '
            'This also holds on the common available-data subset under the CPI cutoff.'
            if cpi else 'The same final one-minute High witnesses both events in the full ET month.'}
