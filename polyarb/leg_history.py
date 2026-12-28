"""Read-only research on retained quote requests, never a live ranking signal."""
from collections import Counter
from datetime import date, timedelta

from .observation_window import require
from .price_paths import _verified, attribute
from .survey import TYPES

TOPICS = TYPES | {'crypto','entertainment','unknown','other'}
STAGES = {'snapshot','follow','miss'}


def project(records):
    """Validate original directions, publication order and recoveries before removing IDs.

    The survey pair is unordered. Only the matching check tells us which side
    was NO. No title, real identifier, clock, account or order book is exported.
    """
    attribute(records)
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
    return result


def _window(data, through):
    end=date.fromisoformat(through)
    days=[(end-timedelta(days=i)).isoformat() for i in (3,2,1,0)]
    require(days[-1]==through,'noncanonical_date')
    rows=[r for r in data if days[0]<=r[0]<=through]
    require(sorted({r[0] for r in rows})==days,'missing_history_days')
    previous=''
    pairs=set()
    groups=set()
    for day,new,requests in rows:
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
        require(set(new)<=introduced,'unmatched_debut')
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


def analyze(data, through):
    """Three prior calendar dates plus strictly earlier publications on the target date."""
    rows=_window(data,through)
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
                    winners.setdefault(g,set()).add('later_pair' if first else 'revisit')
                previous=int((a,'no') in seen)+int((b,'yes') in seen)
                supported=int((a,'no') in priced)+int((b,'yes') in priced)
                _add(lanes[lane],previous,supported,stage,positive)
                by_topic=topics.setdefault(topic,{})
                _add(by_topic.setdefault(lane,_bucket()),previous,supported,stage,positive)
            for g,origins in winners.items():
                arrival[g]='debut' if g in new else 'tied' if len(origins)>1 else next(iter(origins))
        else:
            prior_rounds+=1
        for a,b,_,_,_,stage,_ in requests:
            seen.update(((a,'no'),(b,'yes')))
            if stage!='miss':
                priced.update(((a,'no'),(b,'yes')))
    outcomes=Counter(arrival.get(g,'never') for g in new_groups)
    return dict(through=through,prefix_from=rows[0][0],prior_rounds=prior_rounds,rounds=len(rounds),
                first=sum(r['requests'] for k,r in lanes.items() if k!='revisit'),
                new_groups=len(new_groups),new_groups_priced=len(arrival),
                later_first=later_first,earlier_group_first=earlier_group_first,
                first_groups_touched=len(per_group),maximum_first_in_group=max(per_group.values(),default=0),
                arrival={k:outcomes[k] for k in ('debut','later_pair','revisit','tied','never')},
                lanes=lanes,topics=topics,version_matched_updates=None)
