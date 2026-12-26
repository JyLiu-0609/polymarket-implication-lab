"""Pinned deadline reasoning for the local Workbench, pending independent review."""
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from .certificates import bind, require_checked
from .logic import deterministic_review
from .markets import tradable
from .scopes import Leg
from .util import Blocked, epoch, utc


REVIEWER = 'manual-deadline-v1'


@dataclass(frozen=True)
class DeadlineCase:
    early: Leg
    late: Leg
    criterion: str
    source: str
    eligible_from: str | None
    reverse_at: str
    counterexample_event: str
    text_deadlines: tuple[str,str] | None = None
    deadline_prefix: str = "and"
    creation_window: bool = False


_CASES = (
    DeadlineCase(
        Leg('7836558','1566311','3946be2b44024ff1c3817eb01676e0dac018406d8cab56db15beb2b07148c9c9',
            '2027-04-01T03:59:00Z'),
        Leg('7836559','1566311','7dedc284f6100253c0676e099cabe92718f2b76c8c087c55c1d235a3e4fa7854',
            '2027-07-01T03:59:00Z'),
        'A confirmation vote by the 120th U.S. Senate on a qualifying Article III federal nominee.',
        'https://www.senate.gov/reference/resources/pdf/termofasenator.pdf',
        '2027-01-03T12:00:00-05:00','2027-05-01T12:00:00-04:00',
        'The first qualifying Senate confirmation vote takes place on May 1, 2027.'),
    DeadlineCase(
        Leg('7892366','1579999','281757239657d0cf48a3f7f97ca3089ab287f274eca778ea66a17a7e8d9795d7',
            '2028-01-01T04:59:00Z'),
        Leg('7892367','1579999','89e9ae5458befcd306a8219b702a13bef5feb69ae451d5c47548f89441741a74',
            '2029-01-01T04:59:00Z'),
        'Royal Assent to an Act that meets the full second-chamber replacement conditions.',
        'https://www.parliament.uk/about/how/laws/passage-bill/commons/coms-royal-assent/',
        None,'2028-06-01T12:00:00-04:00',
        'The first qualifying replacement Act receives Royal Assent on June 1, 2028.'),
    DeadlineCase(
        Leg('3231229','774075','765340be93e3666df4301d75a5953791ce25462572e6fc62deba7bbae2103a6c',
            '2027-01-01T04:59:00Z'),
        Leg('3231230','774075','640b57c4df9bf1530c85819868e3544d42b154a2e164a6f272568b0f02a3ffd3',
            '2027-04-01T03:59:00Z'),
        'Bloomberg completes a qualifying first public offering, subject to the acquisition exception.',
        'https://polymarket.com/event/bloomberg-ipo-byptptpt-20260729141424613',None,'2027-02-01T12:00:00-05:00',
        'Bloomberg remains independent and completes its first qualifying IPO on February 1, 2027.'),
    DeadlineCase(
        Leg('7589615','1508457','8a0b9b0eac44889df61a1f06d949ba91642fa450cffacbf83e47245373055953',
            '2027-04-01T03:59:00Z'),
        Leg('7589641','1508458','2cdfc913e447c022aed67f0cda250db8a905daa211b040eef7675c67efe1d982',
            '2028-01-01T04:59:00Z'),
        'At least 1530 displayed in the specified Text Arena Overall Score view by a qualifying Anthropic model.',
        'https://arena.ai/leaderboard/chat/text?scoring=raw',None,'2027-06-01T12:00:00-04:00',
        'The first qualifying score of 1530 is displayed on June 1, 2027.',
        ('March 31, 2027','December 31, 2027')),
    DeadlineCase(
        Leg('7984296','1602483','10bcfffbcf57ef60e576832c306fa5bccdbd7a29ecb3c56afd8a16a4df75345f',
            '2027-07-01T03:59:00Z'),
        Leg('7984297','1602483','699c95cceb49fbfecddb73801ef78f29f55cd56a98c9d393fa2bede0fae8dfbb',
            '2027-10-01T03:59:00Z'),
        'The Artemis III rocket successfully launches from its launch pad. NASA video is primary.',
        'https://www.youtube.com/nasa',None,'2027-08-01T12:00:00-04:00',
        'The first qualifying Artemis III launch takes place on August 1, 2027.',
        ('June 30, 2027','September 30, 2027'),deadline_prefix='by'),
    DeadlineCase(
        Leg('8014134','1179423','3a168c4c1493a22c28ca0e7b0557d76d4d7dec7e647c3285e808ac5e2d85c09b',
            '2027-04-01T03:59:00Z'),
        Leg('8014132','1179423','2a4338e7f76adb0a56ce37d225ba85d87e9f02f20f5aba007a7b86f2da8d21f2',
            '2027-07-01T03:59:00Z'),
        'Physical custody of Rahul Gandhi under at least one qualifying criminal process or transport condition.',
        'https://polymarket.com/event/rahul-gandhi-arrested-byptptpt',
        None,'2027-05-01T12:00:00-04:00',
        'Assume the only qualifying arrest takes place on May 1, 2027.',
        creation_window=True),
)
INDEX = {frozenset((case.early.market,case.late.market)):case for case in _CASES}


def rule_texts(case, early, late):
    descriptions=early['description'],late['description']
    if not case.text_deadlines:
        return descriptions
    normalized=[]
    for body,deadline in zip(descriptions,case.text_deadlines):
        term=f'{case.deadline_prefix} {deadline}, 11:59 PM ET'
        if body.count(term)!=1:
            raise Blocked('manual_deadline_market_changed')
        normalized.append(body.replace(term,f'{case.deadline_prefix} [cutoff], 11:59 PM ET',1))
    return normalized


def evaluate(case, a, b, at, cfg, base):
    at=epoch(utc(at))
    forward = a['id']==case.early.market
    early,late=(a,b) if forward else (b,a)
    if (not case.early.matches(early) or not case.late.matches(late)
            or early['conditionId']==late['conditionId']
            or any(m.get(key) is not None for m in (a,b)
                   for key in ('missingDataPolicy','voidPolicy','cancellationPolicy'))):
        raise Blocked('manual_deadline_market_changed')
    text_a,text_b=rule_texts(case,early,late)
    if text_a!=text_b:
        raise Blocked('manual_deadline_market_changed')
    for market in (a,b):
        tradable(market,at)
        require_checked(market,at,cfg)
    early_end,late_end=(epoch(m['endDate']) for m in (early,late))
    if not early_end<epoch(case.reverse_at)<=late_end:
        raise Blocked('manual_deadline_witness_outside_window')
    common_start=case.eligible_from
    if case.creation_window:
        # Here the rule explicitly names creation. A later trading opening
        # does not move that rule boundary. Check both orderings defensively.
        clause='between market creation and the specified date, 11:59 PM ET'
        if text_a.count(clause)!=1:
            raise Blocked('manual_deadline_market_changed')
        if not all(epoch(late[key])<=epoch(early[key])<=early_end for key in ('createdAt','startDate')):
            raise Blocked('manual_deadline_start_outside_window')
        common_start=early['createdAt']
    elif common_start and not (max(epoch(m[k]) for m in (a,b) for k in ('createdAt','startDate'))
                               <=epoch(common_start)<=early_end):
        raise Blocked('manual_deadline_start_outside_window')
    if not forward:
        status,reason='rejected','manual_deadline_reverse_direction'
        witness=case.counterexample_event+' The late market is YES and the early one is NO. NO(late) + YES(early) pays 0.'
    elif not common_start:
        status,reason='needs_evidence','manual_deadline_start_unresolved'
        witness='An otherwise qualifying early event might predate the later market’s applicable start.'
    else:
        status,reason='needs_review','manual_deadline_review_pending'
        witness='Any common qualifying act by the early cutoff also occurs by the later cutoff.'
    eastern=ZoneInfo('America/New_York')
    cutoff_a,cutoff_b=(datetime.fromtimestamp(epoch(m['endDate']),eastern).isoformat() for m in (a,b))
    measurement=dict(event=case.early.event,criterion=case.criterion,source=case.source,
        eligible_from=common_start,cutoff_a=cutoff_a,cutoff_b=cutoff_b,
        start_a=a['startDate'],start_b=b['startDate'],
        created_a=a['createdAt'],created_b=b['createdAt'],reverse_witness=case.reverse_at,
        review_status='independent_business_review_pending')
    if case.creation_window:
        measurement.update(window_start_basis='market_creation',
            broad_created_before_narrow_seconds=round(epoch(early['createdAt'])-epoch(late['createdAt']),6))
    if case.text_deadlines:
        starts=early['createdAt'],late['createdAt']
        missing=epoch(starts[1])-epoch(starts[0])
        measurement.update(events=[case.early.event,case.late.event],
                           unmatched_start=list(starts) if missing>0 else None,
                           unmatched_start_seconds=round(max(0,missing),6))
    review={**base,'reviewer':REVIEWER,'status':status,'reason':reason,
            'measurement':measurement,'counterexample_attempt':witness}
    return bind(review,a,b,known_at=at)


def verify_saved(row):
    try:
        a,b=(row['markets'][row[key]] for key in ('a','b'))
        at=row['review']['certificate']['as_of']
        if not epoch(row['started_at'])<=at<=epoch(row['finished_at']):
            raise ValueError('decision time outside research window')
        review=evaluate(INDEX[frozenset((a['id'],b['id']))],a,b,at,row['config'],deterministic_review(a,b,at))
        if (review!=row['review'] or review['reason']!=row['reason'] or row['status']!='blocked'
                or row['records'] or row['result'] is not None or row['requested'] is not None):
            raise ValueError('saved deadline decision mismatch')
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError) as exc:
        raise Blocked('manual_deadline_history_mismatch') from exc
