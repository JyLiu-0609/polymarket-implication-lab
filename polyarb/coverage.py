"""Read-only funnel for a rolling catalog and a separately frozen research round."""
from collections import Counter, defaultdict
import json
import re
import time

from .markets import eligibility
from .survey import day, topic
from .util import Blocked, utc


# Gamma rows do not consistently carry topic labels. These buckets are diagnostic
# metadata, never eligibility or proof inputs. Unclassified markets stay visible.
TITLE_TOPICS = (
    ('crypto', r'\b(?:bitcoin|ethereum|solana|xrp|dogecoin|crypto|btc|eth|token launch)\b'),
    ('geopolitics', r'\b(?:ceasefire|peace agreement|missile|invasion|military strike|sanctions|hostage)\b'),
    ('politics', r'\b(?:election|governor|parliament|approval rating|senate|congress|prime minister|nominee|supreme court)\b'),
    ('rates', r'\b(?:inflation|cpi|gdp|unemployment|interest rates?|federal reserve|rate cut|fed funds)\b'),
    ('technology', r'\b(?:openai|anthropic|gemini|claude|artificial intelligence|model release|chatgpt|spacex|starship)\b'),
    ('business', r'\b(?:earnings|revenue|valuation|ipo|shares?|market cap|etf|stock|acquisition)\b'),
    ('entertainment', r'\b(?:box office|rotten tomatoes|grammy|oscar|film|video game|gta vi)\b'),
    ('energy', r'\b(?:oil price|crude oil|brent|natural gas)\b'),
)
TITLE_TOPICS=tuple((key,re.compile(pattern,re.I)) for key,pattern in TITLE_TOPICS)


def events(market):
    return {str(row['id']) for row in market.get('events') or [] if row.get('id') is not None}


def sector(market):
    if market.get('sportsMarketType'):
        return 'sports'
    e=market.get('events') or []
    title=' '.join([market.get('question') or '', *(row.get('title') or '' for row in e)])
    matches=[key for key,pattern in TITLE_TOPICS if pattern.search(title)]
    return matches[0] if matches else 'unknown'


def compare_requests(surveys):
    """Compare recorded first and revisit requests at equal counts within each round."""
    matched=strata=0
    arms={name:dict(priced=0,qualified=0,groups=set(),unknown_group=0) for name in ('first','revisit')}
    for item in surveys:
        rows=item['survey']['rows']
        first=[row for row in rows if row[4] is True]
        revisits=[row for row in rows if row[4] is False]
        size=min(len(first),len(revisits))
        if not size:
            continue
        matched+=size
        strata+=1
        for name,group in (('first',first),('revisit',revisits)):
            arm=arms[name]
            for row in group[:size]:
                arm['priced']+=int(row[5])
                arm['qualified']+=int(row[6])
                if row[3]=='unclassified':
                    arm['unknown_group']+=1
                else:
                    arm['groups'].add(row[3])
    return dict(matched_requests_per_arm=matched,matched_rounds=strata,
                arms={key:{**row,'groups':len(row['groups'])} for key,row in arms.items()})


def report(view, run):
    now=time.time()
    data={'as_of':utc(now),'catalog':None,'scan':None}
    if not run or not run.get('config'):
        return data
    config=run['config']
    frozen=view.get('run_markets',run['id'],{})
    outcomes=defaultdict(Counter)
    for c in run['candidates']:
        if c['a']==c['b']:
            outcomes['baseline']['candidates']+=1
            continue
        kind=topic(c)
        if kind=='other':
            a,b=(sector(frozen.get(c[leg],{})) for leg in 'ab')
            kind=a if a==b else 'cross_domain' if 'unknown' not in (a,b) else 'unknown'
        counts=outcomes[kind]
        for key,value in (
            ('candidates',True),('proven',c['review']['status']=='proven'),
            ('requested','first_quote' in c),('priced',bool(c.get('curve'))),
            ('qualified',c['status']=='positive_conditional_quote'),
        ):
            counts[key]+=int(value)
    data['scan']=dict(run=run['id'],at=run.get('finished_at'),catalog=run.get('catalog_count'),
                      eligible=run.get('eligible_count'),excluded=run.get('excluded'),
                      by_topic=dict(outcomes),
                      candidate_groups=len({c['family'] for c in run['candidates']
                          if c.get('family') and c['family']!='unclassified' and c['a']!=c['b']}),
                      retained_market_count=len(frozen))
    buckets=defaultdict(lambda:dict(markets=0,eligible=0,events=set(),eligible_events=set(),excluded=Counter(),missing=0))
    all_events=set()
    eligible_events=set()
    with view.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='discovery_pool'").fetchone():
            return data
        oldest=now-config['catalog_ttl_seconds'] if config.get('background') else 0
        rows=db.execute('SELECT body FROM discovery_pool WHERE seen>=? AND seen<=? ORDER BY id',(oldest,now))
        for row in rows:
            m=json.loads(row[0])
            kind=buckets[sector(m)]
            ids=events(m)
            all_events.update(ids)
            kind['markets']+=1
            kind['events'].update(ids)
            kind['missing']+=not ids
            try:
                eligibility(m,now,config)
            except Blocked as error:
                kind['excluded'][str(error)]+=1
            else:
                kind['eligible']+=1
                eligible_events.update(ids)
                kind['eligible_events'].update(ids)
    with view.connect() as db:
        rows=db.execute("""SELECT body FROM objects WHERE kind='scout_round'
            AND json_extract(body,'$.survey.day')=? ORDER BY updated,key""",(day(now),))
        data['comparison']=compare_requests(json.loads(row[0]) for row in rows)
    data['catalog']=dict(
        oldest=utc(oldest) if oldest else None,
        markets=sum(row['markets'] for row in buckets.values()),
        eligible=sum(row['eligible'] for row in buckets.values()),
        events=len(all_events),eligible_events=len(eligible_events),
        by_topic={key:{**row,'events':len(row['events']),'eligible_events':len(row['eligible_events'])}
                  for key,row in sorted(buckets.items())},
    )
    return data
