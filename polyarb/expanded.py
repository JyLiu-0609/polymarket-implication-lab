"""Exact cross-sector predicates. A model verdict cannot add a predicate."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from functools import lru_cache
from decimal import Decimal
from zoneinfo import ZoneInfo

from .util import Blocked, RESOURCES, dec, digest, epoch

ET = ZoneInfo('America/New_York')
SPORTS = {
    'CBB': 'https://www.ncaa.com/',
    'college football': 'https://www.ncaa.com/',
    'NFL football': 'https://www.nfl.com/scores',
    'NHL': 'https://www.nhl.com/scores',
}
MONTHS = 'January February March April May June July August September October November December'.split()
DAYS = 'Monday Tuesday Wednesday Thursday Friday Saturday Sunday'.split()
TOTAL = re.compile(r'([^\n]+?) vs\. ([^\n]+?): O/U ((?:0|[1-9]\d{0,2})\.5)')
SCHEDULE = re.compile(r'In the upcoming (CBB|NFL football|college football|NHL) game between ')
EXTRA = 'The result will be determined based on the final score including any overtime periods.'
SHOOTOUT = ("The result will be determined based on the final score including any overtime periods and shootouts. "
            "In the event of a shootout, one goal will be added to the winning team's score for the purpose of resolution.")


@dataclass(frozen=True)
class Predicate:
    topic: str
    group: str
    metric: str
    operator: str
    level: Decimal
    window: str
    start: float = 0

    @property
    def rank(self):
        # Greater rank means a stricter condition, including earlier deadlines.
        return self.level if self.operator in ('>', '>=') else -self.level


def date_text(dt):
    return f'{MONTHS[dt.month-1]} {dt.day}, {dt.year}'


def stamp(dt):
    return DAYS[dt.weekday()]+', '+date_text(dt)


def safe(m):
    return (m.get('negRisk') is False and m.get('resolutionMechanism') == 'oracle'
            and not m.get('additionalContext') and not m.get('clarifications'))


def sports(m):
    """Whitelist complete full-game totals. Exclude last-fair-price cancellation."""
    if (m.get('sportsMarketType') != 'totals' or m.get('version') != 'v2' or not safe(m)
            or m.get('fallbackResolutionType') != 'equal_split'):
        return None
    match = TOTAL.fullmatch(m.get('question') or '')
    body = ' '.join((m.get('description') or '').split())
    game = SCHEDULE.match(body)
    events = m.get('events') or []
    if not match or not game or len(events) != 1 or not events[0].get('id'):
        return None
    left, right, line = match.groups()
    name = left+' vs. '+right
    league = game[1]
    if (left == right or events[0].get('title') != name
            or m.get('resolutionSource') != SPORTS[league]):
        return None
    try:
        t = epoch(m.get('gameStartTime'))
        dt = datetime.fromtimestamp(t, ET)
        sides = m.get('outcomes')
        if isinstance(sides, str):
            sides = json.loads(sides)
        if (sides != ['Over','Under'] or t != epoch(m.get('endDate')) or dt.second or dt.microsecond
                or dec(m.get('line')) != dec(line) or m.get('groupItemTitle') != 'O/U '+line):
            return None
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    teams = left+' and '+right
    threshold = int(dec(line))+1
    score = 'goals' if league == 'NHL' else 'points'
    start = f"{stamp(dt)} at {dt.hour%12 or 12}:{dt.minute:02d} {'AM' if dt.hour<12 else 'PM'} ET"
    deadline = stamp(dt+timedelta(days=2))+', 11:59 PM ET'
    expected = (
        f'In the upcoming {league} game between {teams}, originally scheduled for {start} '
        '(as of creation of the first market related to the event): '
        f'This market will resolve to "Over" if the {teams} combine to score {threshold} or more {score} in this game. '
        f'If the combined total is less than {threshold}, this market will resolve to "Under". '
        + (EXTRA+' ' if league=='CBB' else '') +
        "If this market's outcome was definitively determined under its rules by the listed resolution sources "
        "before abandonment, that outcome will stand. Otherwise, the following no-result provisions apply. "
        f'If the game is canceled, does not start by {deadline}, or is abandoned with no official result by '
        'that time, this market will resolve 50-50.' + (' '+SHOOTOUT if league=='NHL' else ''))
    if body != expected:
        return None
    group = digest([league, teams, str(events[0]['id']), t, deadline, m['resolutionSource']])
    return Predicate('sports', group, league+' full-game '+score, '>', dec(line), start+' / '+deadline)


@lru_cache(maxsize=1)
def registry():
    rows = json.loads((RESOURCES/'reviewed_predicates.json').read_text())
    return {row['signature']:row for row in rows}


def signature(m, deadline=False):
    return digest([m.get('description'), m.get('resolutionSource'), m.get('version'),
                   m.get('fallbackResolutionType'), None if deadline else m.get('endDate')])


EQUITY = re.compile(r'Will ([A-Za-z0-9 .,&/-]+) \(([A-Z]{1,6})\) hit \((HIGH|LOW)\) \$([0-9]+(?:\.[0-9]+)?) in December\?')
EQUITY_BODY = '3cbe7ff3ad84b0845594874c00c6ee9fd58f2ba7b81a769756dac9f45e7302b1'


def equity(m,match):
    """The normalized contract must reconstruct the reviewed Pyth text exactly."""
    name,ticker,side,line=match.groups()
    security=f'{name} ({ticker})'
    source='https://pythdata.app/explore/Equity.US.'+ticker+'%2FUSD'
    if (m.get('resolutionSource')!=source or m.get('version')!='v1'
            or m.get('fallbackResolutionType')!='equal_split'
            or m.get('endDate')!='2027-01-01T04:59:59.999Z'):
        return None
    body=m.get('description') or ''
    if '{' in body or '}' in body:
        return None
    normalized=body.replace(security,'{security}').replace('Equity.US.'+ticker+'%','Equity.US.{ticker}%')
    if digest(normalized)!=EQUITY_BODY:
        return None
    # Two listings created before the first December session share that session.
    start=max(epoch(m['createdAt']),epoch(m['startDate']),epoch('2026-12-01T14:30:00Z'))
    if start>=epoch(m['endDate']):
        return None
    return Predicate('stocks',digest([signature(m),security,side]),security+' 1m '+side,
                     '>=' if side=='HIGH' else '<=',dec(line),
                     'December 2026 regular hours. Fixed-rate Pyth, same splits and primary exchange fallback.',start)


def predicate(m):
    if m.get('sportsMarketType') == 'totals':
        return sports(m)
    if not safe(m) or m.get('version') not in ('v1','v2'):
        return None
    question = m.get('question') or ''
    stock=EQUITY.fullmatch(question)
    if stock:
        try:
            return equity(m,stock)
        except (KeyError,ValueError,TypeError):
            return None
    deadline = question.startswith(('Russia x Ukraine ceasefire agreement by ','Will CMI declare a Millennium Prize Problem solved by '))
    sig = signature(m,deadline)
    spec = registry().get(sig)
    if not spec:
        return None
    match = re.fullmatch(spec['question'],question)
    if not match:
        return None
    try:
        if deadline:
            close = datetime.fromtimestamp(epoch(m.get('endDate')), ET)
            if date_text(close) != match[1] or close.strftime('%H:%M:%S.%f') != '23:59:00.000000':
                return None
            value = dec(close.timestamp())
        else:
            value = dec(match[1].replace(',',''))
        start = max(epoch(m.get('createdAt')),epoch(m.get('startDate'))) if spec.get('relative') else 0
        if start >= epoch(m.get('endDate')):
            return None
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    return Predicate(spec['topic'],sig,spec['metric'],spec['operator'],value,spec['window'],start)


def nested(a, b):
    # Identical averages can still diverge under discretionary fallback.
    if 'Ornn ' in (a.get('question') or '') and signature(a)==signature(b):
        pattern = r'Will the average Ornn (.+) rental price in ([A-Za-z]+ 20\d\d) be above \$(\d+\.\d+)[?]'
        ma,mb = (re.fullmatch(pattern,m.get('question') or '') for m in (a,b))
        if (ma and mb and ma.groups()[:2]==mb.groups()[:2]
                and 'another credible source' in (a.get('description') or '')):
            return dict(status='needs_evidence', reason='discretionary_replacement_source',
                        measurement={'family':'compute','metric':ma[1],'window':ma[2]},
                        counterexample_attempt='If the index fails, different replacement sources could '
                        'place A above its line and B below its line. NO(A)+YES(B) pays 0.')
    left, right = predicate(a), predicate(b)
    if not (left and right and left.group==right.group):
        return None
    measure = {**asdict(left),'family':left.topic,'threshold_a':str(left.level),
               'threshold_b':str(right.level),'source':a.get('resolutionSource') or 'Explicit in rule text'}
    measure.pop('level')
    base = {'measurement':measure,'reviewer':'verified-predicates-v1'}
    if left.topic == 'sports':
        measure.update(legs=['Under','Over'], no_result='Common 50-50 payout is 1 per pair.',
                       abandonment='Any already determined Over at the high line also determines Over at the low line.')
    if left.rank < right.rank:
        return {**base,'status':'rejected','reason':'weaker_predicate_does_not_imply_stronger',
                'counterexample_attempt':'A value between the two cutoffs satisfies only A. NO(A)+YES(B) pays 0.'}
    if left.start and (left.start<right.start if left.topic=='stocks' else
                       any(epoch(a[k]) < epoch(b[k]) for k in ('createdAt','startDate'))):
        return {**base,'status':'needs_evidence','reason':'extra_A_interval_requires_history',
                'counterexample_attempt':'The only witness may precede the start of B. The pair can pay 0.'}
    if left.topic=='science':
        witness='Both deadlines include a qualifying CMI declaration by the earlier date. A posted proof alone fails both.'
    elif left.topic=='geopolitics':
        witness='Any qualifying general agreement by A also qualifies by B. Later effectiveness is allowed by both.'
    elif left.topic=='sports':
        witness=('The same final score above A exceeds B. A shared split pays 1. If only the lower '
                 'Over is locked at abandonment, Under(A) plus Over(B) pays 1.5.')
    else:
        witness='The same qualifying measurement satisfies both thresholds, including the common missing-data rule.'
    return {**base,'status':'proven','reason':'verified_shared_predicate_and_nested_cutoffs',
            'counterexample_attempt':witness}
