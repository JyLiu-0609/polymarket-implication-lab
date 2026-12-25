"""Version-bound comparison of any qualifying result and a selected next result."""
from dataclasses import dataclass

from .certificates import bind, require_checked
from .logic import deterministic_review
from .markets import tradable
from .scopes import Leg
from .util import Blocked, epoch

REVIEWER = 'benchmark-selection-v1'
HLE = 'https://agi.safe.ai/'
ARENA = 'https://arena.ai/leaderboard/text/overall-no-style-control'
HLE_END = '2027-01-01T04:59:00Z'
ARENA_END = '2027-07-01T03:59:00Z'


@dataclass(frozen=True)
class Case:
    strict: Leg
    broad: Leg
    selection: str
    source: str
    operator: str
    levels: tuple[int,int]
    common_value: int
    split_values: tuple[int,int] | None = None

    def labels(self):
        return tuple(f'Top {n}' if self.operator=='<=' else f'{n}%+' for n in self.levels)


CASES = (
    Case(Leg('3072354','740958','5eba24ff129bd65906aa402ad8de27294f5dfcda799d415f7716c54e5b23557a',HLE_END),
         Leg('3072353','740958','569261df67032e6f7757305d7dcbc0e5cd231b8d68a31b9ab8a19084e5bbade3',HLE_END),
         'any',HLE,'>=',(65,60),62),
    Case(Leg('3212720','770183','bbe3f11ed193705087398c8ab4d61d294ab70b44b1fa3688c1655e95e2a42669',HLE_END),
         Leg('3212719','770183','8b77ddbae85c1cb8a050b036cf98dc0d0291844079d3a2ad070f0369bdfebc92',HLE_END),
         'next',HLE,'>=',(45,40),42,(46,39)),
    Case(Leg('7433807','1475439','6c0b40d676b8563c9738b996b571ac2563f78813c950a94a9ab22a8e2b525ec4',ARENA_END),
         Leg('7433808','1475439','ccdab6b94c69493077d83d28519d0f8a585aae16c27cf7ceb896fda6931164b0',ARENA_END),
         'next',ARENA,'<=',(5,10),8,(5,11)),
)
INDEX = {frozenset((case.strict.market,case.broad.market)):case for case in CASES}


def evaluate(case,a,b,at,cfg,base):
    forward=a['id']==case.strict.market
    narrow,broad=(a,b) if forward else (b,a)
    labels=case.labels()
    if (not case.strict.matches(narrow) or not case.broad.matches(broad)
            or narrow['conditionId']==broad['conditionId'] or narrow['description']!=broad['description']
            or any(market.get('resolutionSource')!=case.source or market.get('groupItemTitle')!=label
                   or any(market.get(key) is not None for key in ('missingDataPolicy','voidPolicy','cancellationPolicy'))
                   for market,label in zip((narrow,broad),labels))):
        raise Blocked('benchmark_market_changed')
    for market in (a,b):
        tradable(market,at)
        require_checked(market,at,cfg)
    opening_offsets={field:round(epoch(narrow[field])-epoch(broad[field]),6) for field in ('createdAt','startDate')}
    contained=(all(epoch(narrow[k])>=epoch(broad[k]) for k in opening_offsets)
               and epoch(narrow['endDate'])<=epoch(broad['endDate']))
    if not forward:
        status,reason='rejected','benchmark_reverse_direction'
        explanation=(f'A common qualifying model at {case.common_value} meets only the broad threshold. '
                     'If there is no stricter qualifying result, the reverse basket pays zero.')
    elif case.selection=='next':
        status,reason='needs_evidence','benchmark_shared_selection_unresolved'
        explanation=('If different opening times select different first qualifying models, a stricter numerical '
                     'threshold does not establish implication. The case needs a shared selection or covering history.')
    elif contained:
        status,reason='needs_review','benchmark_threshold_review_pending'
        explanation=('One qualifying high result also meets the lower threshold under either retained opening marker. '
                     'This conditional comparison still needs an independent review of the source and fallback.')
    else:
        status,reason='needs_evidence','benchmark_start_unresolved'
        explanation='A qualifying observation could fall outside the broader contract’s applicable window.'
    split=case.split_values
    measurement=dict(event=case.strict.event, selection=case.selection, source=case.source,operator=case.operator,
                     level_a=str(case.levels[0 if forward else 1]),level_b=str(case.levels[1 if forward else 0]),
                     window_contained=contained, opening_offsets_seconds=opening_offsets,
                     same_model_witness={'value':str(case.common_value),'basket_payout':'0'},
                     split_witness={'strict_value':str(split[0]),'broad_value':str(split[1]),'basket_payout':'0'} if split else None,
                     review_status='independent_business_review_pending')
    return bind({**base,'reviewer':REVIEWER,'status':status,'reason':reason,
                 'measurement':measurement,'counterexample_attempt':explanation},a,b,known_at=at)


def verify_saved(row):
    try:
        a,b=(row['markets'][row[key]] for key in ('a','b'))
        resolved=row['review']['certificate']['as_of']
        if not epoch(row['started_at'])<=resolved<=epoch(row['finished_at']):
            raise ValueError('decision outside study')
        review=evaluate(INDEX[frozenset((a['id'],b['id']))],a,b,resolved,row['config'],
                        deterministic_review(a,b,resolved))
        if (review!=row['review'] or review['reason']!=row['reason'] or row['status']!='blocked'
                or row['records'] or row['result'] is not None or row['requested'] is not None):
            raise ValueError('saved benchmark comparison differs')
    except (Blocked,AttributeError,KeyError,TypeError,ValueError,OverflowError) as exc:
        raise Blocked('benchmark_history_mismatch') from exc
