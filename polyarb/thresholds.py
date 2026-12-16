"""Exact common-observation rule families. No title-only proof or inferred data."""
import re
from .markets import token
from .util import Blocked, dec, epoch

CPI_TEXT = '''This market will resolve to “Yes” if the Consumer Price Index (CPI) increased by greater than the listed percent over the 12 month period ending with any month in 2026 according to the monthly Bureau of Labor Statistics (BLS) reports. Otherwise, this market will resolve to "No".

The resolution source for this market will be the BLS Consumer Price Index reports released for each month of 2026 (https://www.bls.gov/bls/news-release/cpi.htm). Resolution of this market will take place upon release of the aforementioned data.

This market may not resolve to "No" until the December 2026 report is issued. Once the December 2026 report is issued, any revisions to previously released CPI figures will not be counted toward this market's resolution. If the CPI report for December 2026 is not issued by January 31, 2027, 11:59 PM ET, this market will resolve based on CPI figures which have already been made available by the BLS.

Note: the resolution source for this market will be the official monthly BLS CPI news release which reports inflation over 12 month periods to only one decimal point (e.g. 2.9%). Thus, this is the level of precision that will be used when resolving the market.'''

MONTH_TEXT = '''This market will immediately resolve to "Yes" if any Binance 1 minute candle for {symbol}/USDT during the month specified in the title (from 00:00 AM ET on the first day to 11:59 PM ET on the last), has a final High price equal to or greater than the price specified in the title. Otherwise, this market will resolve to "No."

The resolution source for this market is Binance, specifically the {symbol}/USDT High prices available at https://www.binance.com/en/trade/{symbol}_USDT, with the chart settings on "1m" for one-minute candles selected on the top bar.

Please note that the outcome of this market depends solely on the price data from the Binance {symbol}/USDT trading pair. Prices from other exchanges, different trading pairs, or spot markets will not be considered for the resolution of this market.'''

ASSETS = {'Bitcoin': 'BTC', 'Ethereum': 'ETH', 'Solana': 'SOL', 'XRP': 'XRP'}
CPI_QUESTION = re.compile(r'Will inflation reach more than ([0-9]+(?:\.[0-9])?)% in 2026\?')
MONTH_QUESTION = re.compile(
    r'Will (Bitcoin|Ethereum|Solana|XRP) reach \$([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+(?:\.[0-9]+)?) in December\?')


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
    month = MONTH_QUESTION.fullmatch(question)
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
                and body == MONTH_TEXT.format(symbol=symbol).split()):
            return (symbol + 'USDT_Dec2026', dec(month[2].replace(',', '')))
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
