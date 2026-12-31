"""Small, explicit theorem checker. Parsing recognizes frozen BTC/ETH templates.
Other prose is reviewable but cannot become a deterministic proof by keyword match.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, asdict
from datetime import datetime
from zoneinfo import ZoneInfo
from .util import Blocked, dec, epoch, digest
from .markets import EXCEPTION_FIELDS, rule_hash
from .thresholds import common_threshold

TAIL = '''The resolution source for this market is Binance, specifically the BTC/USDT "High" prices available at https://www.binance.com/en/trade/BTC_USDT, with the chart settings on "1m" for one-minute candles selected on the top bar.

Please note that the outcome of this market depends solely on the price data from the Binance BTC/USDT trading pair. Prices from other exchanges, different trading pairs, or spot markets will not be considered for the resolution of this market.'''
FIRST = re.compile(r'This market will immediately resolve to "Yes" if any Binance 1 minute candle for Bitcoin \(BTC/USDT\) between (.+?) and (.+?) in the ET timezone has a final "High" price equal to or greater than the price specified in the title\. Otherwise, this market will resolve to "No\."')

# Independently checked full ETH annual rules. No title-only or fuzzy matching.
ETH_2026_RULES = '''This market will immediately resolve to “Yes” if any Binance 1-minute candle for Ethereum (ETH/USDT) between November 24, 2025, 14:00 and December 31, 2026, 23:59 in the ET timezone has a final “High” price equal to or greater than the price specified in the title. Otherwise, this market will resolve to “No.”

The resolution source for this market is Binance, specifically the ETH/USDT “High” prices available at:
https://www.binance.com/en/trade/ETH_USDT with the chart set to “1m” (one-minute candles) on the top bar.

Please note that the outcome of this market depends solely on the price data from the Binance ETH/USDT trading pair. Prices from other exchanges, different trading pairs, or spot markets will not be considered for the resolution of this market.'''

@dataclass(frozen=True)
class EventSpec:
    kind: str
    asset: str
    source: str
    metric: str
    start: float
    end: float  # exclusive end, one minute after the final eligible candle's open
    threshold: str
    operator: str = '>='
    timezone: str = 'America/New_York'
    rule_version: str = ''


def norm(s):
    return ' '.join(s.split())

def parse_event(m):
    try:
        parsed = _parse_event(m)
        if parsed and parsed.start < parsed.end:
            return parsed
    except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
        # Unusable external inputs stay outside this template.
        return None
    return None


def _parse_event(m):
    text = m.get('description','')
    if m.get('clarifications') or m.get('additionalContext'):
        return None
    eth=re.fullmatch(r'Will Ethereum reach \$([\d,]+) by December 31, 2026\?',m.get('question') or '')
    if (eth and norm(text)==norm(ETH_2026_RULES)
        and m.get('resolutionSource')=='https://www.binance.com/en/trade/ETH_USDT'):
        tz=ZoneInfo('America/New_York')
        return EventSpec('touch','ETHUSDT','Binance Spot','1m high',
                         datetime(2025,11,24,14,0,tzinfo=tz).timestamp(),
                         datetime(2027,1,1,0,0,tzinfo=tz).timestamp(),
                         str(dec(eth[1].replace(',',''))),rule_version=rule_hash(m))
    parts = text.split('\n\n',1)
    if len(parts)!=2 or norm(parts[1]) != norm(TAIL):
        return None
    f = FIRST.fullmatch(parts[0].strip())
    q = re.fullmatch(r'Will Bitcoin reach \$([\d,]+) by December 31, 2026\?',m.get('question') or '')
    if not f or not q or m.get('resolutionSource') != 'https://www.binance.com/en/trade/BTC_USDT':
        return None
    def date(s):
        return datetime.strptime(s,'%B %d, %Y, %H:%M').replace(tzinfo=ZoneInfo('America/New_York')).timestamp()
    start = epoch(m['createdAt']) if f[1]=='the creation of this market' else date(f[1])
    return EventSpec('touch','BTCUSDT','Binance Spot','1m high',start,date(f[2])+60,
                     str(dec(q[1].replace(',',''))),rule_version=rule_hash(m))


def threshold_implies(a, b):
    x,y=dec(a.threshold),dec(b.threshold)
    if a.operator not in ('>=','>') or b.operator not in ('>=','>'):
        return False
    return x>y or (x==y and (a.operator=='>' or b.operator=='>='))


def historical_no_hit(evidence,a,start,end,known_at):
    # A compact certificate is accepted only after its raw-file hashes were
    # verified by the historical-data command in this installation.
    if not evidence or evidence.get('verified_local_raw') is not True or evidence.get('complete') is not True:
        return False
    return (evidence.get('asset')==a.asset and evidence.get('source')==a.source and evidence.get('metric')==a.metric
            and (not a.rule_version or evidence.get('rule_hash_a')==a.rule_version)
            and evidence.get('start',float('inf'))<=start and evidence.get('end',0)>=end
            and evidence.get('known_at',float('inf'))<=known_at
            and dec(evidence['max_high']) < dec(a.threshold)
            and evidence.get('candle_count',0)>0)


def prove(a:EventSpec,b:EventSpec,known_at,history=None):
    common = (a.kind==b.kind and a.asset==b.asset and a.source==b.source and a.metric==b.metric and threshold_implies(a,b))
    if not common:
        return {'status':'rejected','reason':'predicate_source_metric_or_threshold_mismatch',
                'counterexample':'A touch can be followed by a lower close, instantaneous price, or average; these predicates are distinct.'}
    if a.kind=='touch':
        # The interval of A must be contained in B. Starts need not be equal.
        gaps=[]
        if a.start < b.start:
            gaps.append((a.start,min(a.end,b.start)))
        if a.end>b.end:
            gaps.append((max(a.start,b.end),a.end))
        gaps=[g for g in gaps if g[0]<g[1]]
        if not gaps:
            return {'status':'proven','reason':'A_observation_interval_subset_of_B_and_higher_threshold','conditional_on_history':False}
        if history and history.get('rule_hash_b') not in (None, b.rule_version):
            history=None
        if all(end<=known_at and historical_no_hit(history,a,start,end,known_at) for start,end in gaps):
            return {'status':'proven','reason':'all_extra_A_intervals_are_past_and_certified_no_high_touch',
                    'conditional_on_history':True,'history_id':history.get('id'),'checked_gaps':gaps}
        return {'status':'needs_evidence','reason':'extra_A_interval_requires_complete_original_exchange_history',
                'checked_gaps':gaps,'counterexample':'A reaches its threshold only outside B window, while B never reaches its lower threshold. NO(A)+YES(B) pays 0.'}
    if a.kind in ('instant','close','average'):
        if (a.start,a.end,a.timezone)==(b.start,b.end,b.timezone):
            return {'status':'proven','reason':'same_measurement_function_and_higher_threshold'}
        return {'status':'rejected','reason':'different_measurement_time_or_average_interval'}
    return {'status':'needs_review','reason':'unknown_event_predicate'}


# Independently audited release terms in data/release_deadline_case.json.
# Each digest includes the exact question, full terms, resolution parameters,
# source, IDs and dates. Any new version needs its own review.
RELEASE_CUTOFFS = {
    '24223408d8a539243acd8beeda11472db600b868905b1fd17326d449511e825a': (2027, 3, 31),
    '90c644d2cc60d5c3f7a972c4a8340f0ad5a6e0bbf96e5cba9f7c2a749a1f54c2': (2027, 6, 30),
}


def release_deadline(a, b, base):
    dates = [RELEASE_CUTOFFS.get(base['rule_hash_'+leg]) for leg in 'ab']
    if not all(dates):
        return None
    et = ZoneInfo('America/New_York')
    ends = [datetime(*date, 23, 59, tzinfo=et) for date in dates]
    if any(epoch(m['endDate']) != end.timestamp() for m, end in zip((a, b), ends)):
        return None
    proof = {**base, 'reviewer': 'reviewed-release-deadlines-v1', 'measurement': {
        'family': 'GTA_VI_Windows_release', 'timezone': et.key,
        'metric': 'Official full commercial Windows release available for purchase or download',
        'exclusions': 'Beta, early access, technical tests and unofficial or leaked builds',
        'operator': '<=', 'end_a': ends[0].isoformat(), 'end_b': ends[1].isoformat()}}
    if ends[0] > ends[1]:
        return {**proof, 'status': 'rejected', 'reason': 'later_deadline_does_not_imply_earlier',
                'counterexample_attempt': 'First qualifying release on May 1, 2027 ET. '
                'June YES, March NO. NO(A)+YES(B) pays 0.'}
    if any(epoch(a[k]) < epoch(b[k]) for k in ('startDate', 'createdAt')):
        return None
    return {**proof, 'status': 'proven', 'reason': 'same_official_release_by_earlier_deadline',
            'counterexample_attempt': 'A release at the March cutoff qualifies for June too. '
            'Both resolve immediately, so subsequent removal cannot undo qualification.'}


def deterministic_review(a,b,known_at,history=None):
    from .certificates import bind
    return bind(_review(a,b,known_at,history), a, b, known_at)


def _review(a,b,known_at,history=None):
    base={'a':str(a['id']),'b':str(b['id']),'rule_hash_a':rule_hash(a),'rule_hash_b':rule_hash(b),
          'direction':'A=>B','reviewer':'deterministic-checker-v1','assumptions':[
              'Normal binary resolution follows the frozen rules consistently.',
              'No material external clarification; onchain bulletin-board updates are not ingested.'],
          'evidence_a':a.get('description',''),'evidence_b':b.get('description','')}
    if a['id']==b['id'] and rule_hash(a)!=rule_hash(b):
        return {**base, 'status':'needs_review','reason':'conflicting_versions_same_id'}
    if a['id']==b['id']:
        return {**base,'status':'proven','reason':'same_condition_complement','counterexample_attempt':'The same binary condition cannot be both YES and NO.'}
    if any(m.get('clarifications') or m.get('additionalContext') for m in (a,b)):
        return {**base,'status':'needs_review','reason':'provided_rule_context_requires_independent_review',
                'counterexample_attempt':'A clarification or additional rule context may change one predicate or settlement exception.'}
    if any(a.get(k) != b.get(k) for k in ('fallbackResolutionType','resolutionMechanism',
           'missingDataPolicy','voidPolicy','cancellationPolicy')):
        return {**base, 'status':'needs_review', 'reason':'exception_policies_differ'}
    # Matching prose may itself discriminate between thresholds or outcomes.
    if (a.get('fallbackResolutionType') not in (None, 'none', 'equal_split')
            or a.get('resolutionMechanism') not in (None, 'oracle')
            or any(m.get(k) is not None for m in (a, b) for k in EXCEPTION_FIELDS)):
        return {**base, 'status':'needs_review', 'reason':'exception_policy_requires_review'}
    from .scopes import review as scope_review
    scope=scope_review(a,b)
    if scope:
        return {**base,**scope}
    from .expanded import nested
    extra=nested(a,b)
    if extra:
        return {**base,**extra}
    if any(m.get('sportsMarketType')=='totals' for m in (a,b)):
        return {**base,'status':'needs_review','reason':'incompatible_or_unverified_total_rules',
                'counterexample_attempt':'Different games, scoring periods or nonuniform abandonment prices can break the floor.'}
    release=release_deadline(a,b,base)
    if release:
        return release
    common=common_threshold(a,b)
    if common:
        return {**base,**common,'reviewer':'common-threshold-v1'}
    sa,sb=parse_event(a),parse_event(b)
    if sa and sb:
        p=prove(sa,sb,known_at,history)
        return {**base,**p,'event_a':asdict(sa),'event_b':asdict(sb),
                'counterexample_attempt':p.get('counterexample','Any A witness also satisfies B at the same timestamp and source.')}
    # Only grounded duplicate templates. A blacklist of relative phrases cannot
    # prove absence of implicit references in unrestricted prose.
    text = a.get('description') or ''
    question = a.get('question') or ''
    # Only names grounded by the reviewed team cases. A role or city can
    # name different subjects even when the title and body match verbatim.
    season = re.fullmatch(r'Will the (Boston Celtics|Cleveland Cavaliers) make the ([0-9]{4}) NBA Playoffs\?', question)
    if (season and a.get('resolutionSource')=='NBA' and a.get('endDate')
        and all(m.get('teamName') in (None, season[1]) and m.get('groupItemTitle') in (None, '', season[1])
                for m in (a,b))
        and a.get('teamId') == b.get('teamId')
        and a.get('slug') == b.get('slug')
        and text == ('This market will resolve to "Yes" if the listed team clinches a spot in the '
                     f'{season[2]} NBA Playoffs per the rules of the NBA. Otherwise, the associated market will resolve to "No".')
        and all(a.get(k)==b.get(k) for k in ('question','description','resolutionSource','endDate',
            'startDate','createdAt','events','groupItemTitle','gameStartTime','version','negRisk'))):
        return {**base,'status':'proven','reason':'identical_explicit_full_rules_and_resolution_parameters',
                'counterexample_attempt':'No differing normal binary state under identical grounded predicates.'}
    return {**base,'status':'needs_review','reason':'outside_supported_exact_rule_templates'}


def payoff(q_a,q_b, relation=True):
    qa,qb=dec(q_a),dec(q_b)
    return [{'A':a,'B':b,'admissible':not relation or not(a==1 and b==0),
             'payout':qa*(1-a)+qb*b} for a in (0,1) for b in (0,1)]
