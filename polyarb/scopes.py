"""Reviewed special-case -> general-event implications. Never infer a rule from a score."""
from dataclasses import dataclass

from .markets import rule_hash
from .util import Blocked, epoch


@dataclass(frozen=True)
class Leg:
    market: str
    event: str
    version_hash: str
    deadline: str

    def matches(self, m):
        return (str(m['id']) == self.market and rule_hash(m) == self.version_hash
                and m.get('endDate') == self.deadline and not m.get('sportsMarketType')
                and isinstance(m.get('events'),list) and len(m['events']) == 1
                and isinstance(m['events'][0],dict) and str(m['events'][0].get('id')) == self.event)


@dataclass(frozen=True)
class Scope:
    narrow: Leg
    broad: Leg
    topic: str
    witness: str
    reverse: str

    @property
    def ids(self):
        return self.narrow.market, self.broad.market


# Each implication is reviewed against both full rules in data/event_scopes.json.
# The precise wording, creation times, sources, fallbacks and token IDs are pinned.
CASES = (
    Scope(
        Leg('7709431', '1535801', '6f73646b3c27ae2d4eb3d1356acdf342bcc2274ef5911d9e1c708dd13b8b3dc9',
            '2027-07-01T03:59:00Z'),
        Leg('1643703', '284199', '95423dd2d1da028a53aad8fdf5a79e0534cc40c8ad1ccf235e89541976fb1052',
            '2029-01-20T17:00:00Z'),
        'legislation',
        'Both require House approval by simple majority of at least one impeachment article '
        'against the same president. The Nvidia-specific article qualifies under the broader rule '
        'at the same vote. Neither requires Senate action. A preamble alone fails the narrow test.',
        'Only an unrelated article passes by simple majority in May 2027. No qualifying Nvidia '
        'article passes. NO(general) + YES(specific) pays 0.'),
    Scope(
        Leg('7467889', '1481853', 'fb62b9bc8112f997d6aaa97bf38746ef6e0d31690b4237e8d5e1bbf80a4a5ae2',
            '2027-03-01T04:59:00Z'),
        Leg('7134350', '1413728', 'fe817f56b3e0227ab1385aac674b42b45bbb200842105e8d2a9710e8fb282a53',
            '2027-03-01T04:59:00Z'),
        'institutions',
        'A confidence-approved, sworn-in government with Netanyahu as Alternate Prime Minister '
        'satisfies the first branch of the broader rule at the same instant. Both use the same '
        'office definition and source hierarchy. A coalition promise alone cannot trigger A.',
        'A government takes office in January 2027 with someone else as Alternate Prime Minister. '
        'Netanyahu never holds that office by the deadline. NO(general) + YES(specific) pays 0.'),
)
INDEX = {ids: case for case in CASES for ids in (case.ids, case.ids[::-1])}


def review(a, b):
    pair = str(a['id']), str(b['id'])
    case = INDEX.get(pair)
    if case is None:
        return None
    forward = pair == case.ids
    x, y = (a, b) if forward else (b, a)
    if not (case.narrow.matches(x) and case.broad.matches(y)):
        return dict(status='needs_review', reason='scope_rules_changed',
                    counterexample_attempt='An event identity or full rule changed. Re-audit both legs.')
    # Test both plausible start markers. Listing time cannot extend the reviewed rule window.
    if (any(epoch(x[k]) < epoch(y[k]) for k in ('createdAt', 'startDate'))
            or epoch(x['endDate']) > epoch(y['endDate'])):
        return dict(status='needs_evidence', reason='scope_window_not_contained',
                    counterexample_attempt='The sole qualifying event could fall outside the broader window.')
    return dict(status='proven' if forward else 'rejected', reviewer='event-scope-v1',
                reason='specific_event_implies_general' if forward else 'general_does_not_imply_specific',
                measurement=dict(family=case.topic, narrow=x['id'], broad=y['id'],
                                 created_a=a['createdAt'], created_b=b['createdAt'],
                                 deadline_a=a['endDate'], deadline_b=b['endDate']),
                counterexample_attempt=case.witness if forward else case.reverse)


def revalidate(proof, a, b):
    """Generic rule hashes omit non-sports event membership. Recheck on refreshed inputs."""
    if proof.get('reviewer')=='event-scope-v1' and (review(a,b) or {}).get('status')!='proven':
        raise Blocked('scope_rules_changed')
    event=(proof.get('measurement') or {}).get('film_event')
    if event:
        from .thresholds import film_event, observation
        if any(film_event(m)!=event or not observation(m) for m in (a,b)):
            raise Blocked('film_event_or_score_changed')


def refresh_ids(store, now):
    """Request canonical records for an unseen pair at most hourly. Never use fixture prices."""
    with store.connect() as db:
        exists=db.execute("SELECT 1 FROM sqlite_master WHERE name='quoted_pairs'").fetchone()
        requested={case.ids for case in CASES if exists and db.execute(
            'SELECT 1 FROM quoted_pairs WHERE lo=? AND hi=?', sorted(case.ids)).fetchone()}
    ids=[]
    for case in CASES:
        if case.ids in requested or now >= epoch(case.narrow.deadline):
            continue
        if now - store.get('scope_probe',case.narrow.version_hash,0) < 3600:
            continue
        store.put('scope_probe',case.narrow.version_hash,now)
        ids.extend(case.ids)
    return ids
