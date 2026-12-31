"""Read-only research on retained quote requests, never a live ranking signal."""
import json
from collections import Counter
from datetime import date, timedelta

from .observation_window import require
from .price_paths import _verified, attribute, verify_publication
from .survey import TYPES, day as taipei_day
from .util import epoch, utc
from .revisit_replay import LIMIT, choose, metrics

TOPICS = TYPES | {'crypto','entertainment','unknown','other'}
STAGES = {'snapshot','follow','miss'}


def project(records):
    """Validate original directions, publication order and recoveries before removing IDs.

    The survey pair is unordered. Only the matching check tells us which side
    was NO. No title, real identifier, clock, account or order book is exported.
    """
    attribute(records)
    return _encode(records)[0]


def _encode(records):
    markets, groups = {}, {}

    def index(table, key):
        return table.setdefault(key,len(table)+1)

    def group_id(g):
        return index(groups,g) if g and g!='unclassified' else 0

    result=[]
    for record,_ in records:
        survey=record['survey']
        rows=[]
        for _,g,topic,x in _verified(record):
            require(topic in TOPICS, 'unknown_topic_code')
            rows.append([index(markets,x['a']),index(markets,x['b']),group_id(g),topic,
                         x['first_request'],x['stage'],x['stage']!='miss' and
                         record['checks'][len(rows)][4]=='positive_conditional_quote'])
        result.append([survey['day'],[group_id(g) for g,_,_ in survey['new_events']],rows])
    return result, groups, markets


def retained_identities(db, before, boundary, issued):
    """Prior identities only. Verify calendar labels against the stored times."""
    pairs, groups = set(), set()
    rows=db.execute("""SELECT key,body,updated FROM objects WHERE kind='scout_round'
                       AND (updated<? OR json_extract(body,'$.at')<?
                            OR json_extract(body,'$.survey.day')<?)""",
                    (boundary,utc(boundary),before))
    for key,body,published in rows:
        r=json.loads(body)
        verify_publication(r,published)
        stamp=taipei_day(r['at'])
        require(r['id']==key and stamp<before and published<issued,'invalid_identity_publication')
        # Some early rounds predate the survey table. Their ordered checks
        # can still disprove novelty. They never supply a price feature.
        checks=r.get('checks',[])
        if 'survey' in r:
            survey=r['survey']
            require(stamp==survey['day'] and len(survey['rows'])==len(checks),
                    'invalid_identity_publication')
        for index,(a,b,label,new,_) in enumerate(checks):
            require(all(isinstance(x,str) and x for x in (a,b)) and a!=b
                    and (label is None or isinstance(label,str))
                    and type(new) is bool,'invalid_retained_identity')
            pair=tuple(sorted((a,b)))
            if 'survey' in r:
                lo,hi,_,group,first,*_=survey['rows'][index]
                require((lo,hi)==pair and group==label and first is new,'invalid_retained_identity')
            pairs.add(pair)
            if label and label!='unclassified':
                groups.add(label)
    return pairs, groups


def _window(data, through, prior=None):
    end=date.fromisoformat(through)
    days=[(end-timedelta(days=i)).isoformat() for i in (3,2,1,0)]
    require(days[-1]==through,'noncanonical_date')
    rows=[r for r in data if days[0]<=r[0]<=through]
    require(sorted({r[0] for r in rows})==days,'missing_history_days')
    previous=''
    pairs, groups = (set(),set()) if prior is None else (set(prior[0]),set(prior[1]))
    # Historical firsts must agree across the supplied prefix, even outside
    # the feature window. Neither choices nor validation use tomorrow's rows.
    for day,new,requests in data:
        if day>through:
            continue
        require(day>=previous and isinstance(new,list) and isinstance(requests,list)
                and all(type(g) is int and g>0 for g in new)
                and len(set(new))==len(new) and not groups.intersection(new),'invalid_new_group')
        previous=day
        current=set()
        introduced=set()
        for a,b,g,topic,first,stage,qualified in requests:
            pair=tuple(sorted((a,b)))
            require(type(a) is type(b) is type(g) is int and a>0 and b>0 and a!=b and g>=0
                    and type(first) is type(qualified) is bool and topic in TOPICS
                    and stage in STAGES and (not qualified or stage!='miss') and pair not in current
                    and not (first and pair in pairs),'invalid_directional_request')
            current.add(pair)
            if g:
                introduced.add(g)
        # Group and pair receipts are independent. A revisit can introduce
        # a fresh group label only when the old pair has a retained witness.
        witnessed={g for a,b,g,_,first,_,_ in requests
                   if first or tuple(sorted((a,b))) in pairs}
        require(set(new)<=witnessed,'unmatched_debut')
        pairs.update(current)
        groups.update(introduced)
    return rows


def _bucket():
    return dict(requests=0,prior=[0,0,0],prior_priced=[0,0,0],priced_by_prior=[0,0,0],
                snapshot=0,follow=0,miss=0,qualified=0)


def _add(bucket,seen,supported,stage,positive):
    bucket['requests']+=1
    bucket['prior'][seen]+=1
    bucket['prior_priced'][supported]+=1
    bucket['priced_by_prior'][seen]+=int(stage!='miss')
    bucket[stage]+=1
    bucket['qualified']+=int(positive)


def analyze(data, through, *, labels=None, prior=None):
    """Three prior calendar dates plus strictly earlier publications on the target date."""
    rows=_window(data,through,prior)
    lanes={key:_bucket() for key in ('debut','other_first','unknown_first','revisit')}
    topics={}
    seen,priced=set(),set()
    new_groups=set()
    arrival={}
    later_first=earlier_group_first=0
    per_group=Counter()
    prior_rounds=0
    rounds=[]
    for day,new,requests in rows:
        # All requests in a round have the same information set. A sibling
        # result cannot stand in for information available before this scan.
        if day==through:
            new_groups.update(new)
            rounds.append(requests)
            winners={}
            for a,b,g,topic,first,stage,positive in requests:
                lane=('revisit' if not first else 'unknown_first' if not g else
                      'debut' if g in new else 'other_first')
                if first and g:
                    per_group[g]+=1
                    later_first+=int(g in new_groups and g not in new)
                    earlier_group_first+=int(g not in new_groups)
                if g in new_groups and g not in arrival and stage!='miss':
                    source = ('debut' if g in new else 'later_pair') if first else 'revisit'
                    winners.setdefault(g,set()).add(source)
                previous=int((a,'no') in seen)+int((b,'yes') in seen)
                supported=int((a,'no') in priced)+int((b,'yes') in priced)
                _add(lanes[lane],previous,supported,stage,positive)
                by_topic=topics.setdefault(topic,{})
                _add(by_topic.setdefault(lane,_bucket()),previous,supported,stage,positive)
            for g,origins in winners.items():
                arrival[g]='tied' if len(origins)>1 else next(iter(origins))
        else:
            prior_rounds+=1
        for a,b,_,_,_,stage,_ in requests:
            seen.update(((a,'no'),(b,'yes')))
            if stage!='miss':
                priced.update(((a,'no'),(b,'yes')))
    outcomes=Counter(arrival.get(g,'never') for g in new_groups)
    detail = {}
    if labels is not None:
        detail['arrival_groups'] = {name: arrival.get(g,'never')
                                    for name,g in labels.items() if g in new_groups}
        require(len(detail['arrival_groups'])==len(new_groups),'unmatched_debut_label')
    return dict(through=through,prefix_from=rows[0][0],prior_rounds=prior_rounds,rounds=len(rounds),
                first=sum(r['requests'] for k,r in lanes.items() if k!='revisit'),
                new_groups=len(new_groups),new_groups_priced=len(arrival),
                later_first=later_first,earlier_group_first=earlier_group_first,
                first_groups_touched=len(per_group),maximum_first_in_group=max(per_group.values(),default=0),
                arrival={k:outcomes[k] for k in ('debut','later_pair','revisit','tied','never')},
                lanes=lanes,topics=topics,version_matched_updates=None,
                comparison=compare_day(rounds),**detail)


def _explore(rows, groups, pairs, sides):
    """Use only proposal identities and prices from earlier selected requests."""
    picked = rows[:2]
    remaining = rows[2:]
    represented = {r['group'] for r in picked}

    def rank(row):
        group = row['group']
        return (bool(group and group not in represented),
                bool(group and group not in groups), row['pair'] not in pairs,
                all(side in sides for side in row['sides']))

    while remaining and len(picked) < LIMIT:
        # max returns the first maximum, preserving the logged tiebreak.
        at = max(range(len(remaining)), key=lambda i: rank(remaining[i]))
        selected = remaining.pop(at)
        picked.append(selected)
        represented.add(selected['group'])
    return picked


def compare_day(rounds):
    """Three replay arms. No outcome, stage or topic is visible to the selector."""
    firsts = []
    pool = []
    for batch in rounds:
        proposals, outcomes = [], {}
        for a, b, group, topic, first, stage, positive in batch:
            pair = tuple(sorted((a, b)))
            public = dict(pair=pair, group=group, sides=((a, 'no'), (b, 'yes')))
            if not first:
                proposals.append(public)
            outcomes[pair] = dict(public, first=first, topic=topic, priced=stage != 'miss',
                                  positive=positive, stage=stage)
        fixed = [r for r in outcomes.values() if r['first']]
        firsts.extend(fixed)
        pool.append((fixed, proposals, outcomes))

    baseline_pairs, baseline_groups = set(), set()
    comparison = {}
    for policy in ('recorded', 'recent', 'explore'):
        last, pairs, groups, sides, chosen = {}, set(), set(), set(), []
        for index, (fixed, proposals, outcomes) in enumerate(pool):
            if policy == 'recorded':
                picks = proposals[:LIMIT]
            elif policy == 'recent':
                picks = choose(proposals, last)
            else:
                picks = _explore(proposals, groups, pairs, sides)
            require(len(picks) == len({r['pair'] for r in picks}) == min(len(proposals), LIMIT),
                    'unequal_revisit_budget')
            selected = [outcomes[r['pair']] for r in picks]
            chosen.extend(selected)
            for row in fixed + selected:
                pair = row['pair']
                if row['priced']:
                    pairs.add(pair)
                    if row['group']:
                        groups.add(row['group'])
                    sides.update(row['sides'])
                    last[pair] = index
                else:
                    last.pop(pair, None)
        if policy == 'recorded':
            baseline_pairs, baseline_groups = pairs, groups
        comparison[policy] = dict(metrics(chosen), including_first=len(firsts) + len(chosen),
                                  day_priced_pairs=len(pairs), day_priced_groups=len(groups),
                                  gain=len(pairs - baseline_pairs), loss=len(baseline_pairs - pairs),
                                  groups_gained=len(groups - baseline_groups),
                                  groups_lost=len(baseline_groups - groups),
                                  snapshot=sum(x['stage'] == 'snapshot' for x in chosen),
                                  follow=sum(x['stage'] == 'follow' for x in chosen))
    return comparison


def day_report(records, through, *, earlier=None):
    """Map only validated debut labels to the date's first pricing paths."""
    attribute(records)
    return _validated_day(records, through, earlier=earlier)


def _validated_day(records, through, *, earlier):
    # Both entry points already verified these exact records with attribute().
    data, labels, markets = _encode(records)
    prior=None
    if earlier is not None:
        pairs, groups = earlier
        prior=({tuple(sorted((markets[a],markets[b]))) for a,b in pairs
                if a in markets and b in markets},
               {labels[g] for g in groups if g in labels})
    result = analyze(data, through, labels=labels, prior=prior)
    return dict(state='recorded', **result)


def decision(days):
    """Each day's unique memberships count once per day. This cannot enable a policy."""
    require(bool(days), 'missing_comparison')
    fields = ('requests','priced','day_priced_pairs','day_priced_groups','other_classified_priced')
    totals = {}
    for policy in ('recorded','recent','explore'):
        rows = [day['comparison'][policy] for day in days]
        require(all(r['requests'] == day['comparison']['recorded']['requests']
                    for r, day in zip(rows,days)), 'unequal_revisit_budget')
        totals[policy] = {key:sum(r[key] for r in rows) for key in fields}
    result = {}
    for policy, summary in totals.items():
        delta = {key:summary[key]-totals['recorded'][key] for key in fields}
        result[policy] = dict(totals=summary, delta=delta,
            meets_rule=None if policy=='recorded' else
            delta['priced']>0 and all(delta[key]>=0 for key in fields[2:]))
    return result
