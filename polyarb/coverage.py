"""Read-only funnel for a rolling catalog and a separately frozen research round."""
from collections import Counter, defaultdict
import json
import re
import time

from .markets import eligibility
from .survey import day, request_quality, topic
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
    for m,_ in catalog_items(view,config,now):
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
        rounds=[json.loads(row[0]) for row in rows]
        data['comparison']=compare_requests(rounds)
        data['request_quality']=request_quality(rounds)
        data['survey_day']=day(now)
        data['new_groups']=sum(r['first_groups'] for r in rounds) if rounds else None
    data['catalog']=dict(
        oldest=utc(oldest) if oldest else None,
        markets=sum(row['markets'] for row in buckets.values()),
        eligible=sum(row['eligible'] for row in buckets.values()),
        events=len(all_events),eligible_events=len(eligible_events),
        by_topic={key:{**row,'events':len(row['events']),'eligible_events':len(row['eligible_events'])}
                  for key,row in sorted(buckets.items())},
    )
    return data


def catalog_items(view, config, now, event_id=None):
    oldest=now-config['catalog_ttl_seconds'] if config.get('background') else 0
    with view.connect() as db:
        if event_id is None:
            rows=db.execute('SELECT body,seen FROM discovery_pool WHERE seen>=? AND seen<=? ORDER BY id',(oldest,now))
        else:
            # An event visible on the listing can age out before its detail opens.
            # Retain the trace while the catalog still holds its public rule rows.
            rows=db.execute("""SELECT body,seen FROM discovery_pool WHERE seen<=? AND EXISTS (
                SELECT 1 FROM json_each(body,'$.events') e
                WHERE CAST(json_extract(e.value,'$.id') AS TEXT)=?) ORDER BY id""",(now,event_id))
        yield from ((json.loads(row[0]),row[1]<oldest) for row in rows)


def browse_events(view, run, category, search='', event_id=None):
    """Join recent catalog events to a separately identified frozen round by market ID."""
    if category not in {'sports','unknown',*(key for key,_ in TITLE_TOPICS)}:
        raise Blocked('unrecognized_catalog_sector')
    if len(search)>100 or (event_id is not None and not re.fullmatch(r'[0-9]{1,40}',event_id)):
        raise Blocked('invalid_event_filter')
    now=time.time()
    config=run.get('config') if run else None
    if not config:
        raise Blocked('no_run')
    with view.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='discovery_pool'").fetchone():
            raise Blocked('catalog_pool_unavailable')
    groups={}
    missing=0
    for market,stale in catalog_items(view,config,now,event_id):
        if sector(market)!=category:
            continue
        ids=events(market)
        if not ids:
            missing+=1
        title=market.get('question') or ''
        for e in market.get('events') or []:
            if e.get('id') is None:
                continue
            key=str(e['id'])
            event_title=e.get('title') or title
            if event_id is not None and key!=event_id:
                continue
            if search and search.casefold() not in (event_title+' '+title+' '+key).casefold():
                continue
            group=groups.setdefault(key,dict(id=key,title=event_title,markets={}))
            mid=str(market['id'])
            if mid in group['markets']:
                continue
            error='outside_catalog_freshness_window' if stale else None
            if not stale:
                try:
                    eligibility(market,now,config)
                except Blocked as reason:
                    error=str(reason)
            item=dict(id=mid,title=title,listed_at=market.get('_fetched_at'),end=market.get('endDate'),excluded=error)
            if event_id is not None:
                item.update(rules=market.get('description'),source=market.get('resolutionSource'))
            group['markets'][mid]=item
    if event_id is not None and event_id not in groups:
        raise Blocked('catalog_event_not_retained')

    by_market=defaultdict(list)
    for c in run['candidates']:
        if c['a']==c['b']:
            continue
        for mid in (str(c['a']),str(c['b'])):
            by_market[mid].append(c)
    ranked=[]
    for group in groups.values():
        markets=group.pop('markets')
        saved={c['id']:c for mid in markets for c in by_market.get(mid,())}
        group.update(markets=len(markets),eligible=sum(item['excluded'] is None for item in markets.values()),
            candidates=len(saved),proven=sum(c['review']['status']=='proven' for c in saved.values()),
            priced=sum(bool(c.get('curve')) for c in saved.values()))
        if event_id is not None:
            group['contracts']=list(markets.values())[:40]
            group['relations']=[]
            for c in list(saved.values())[:30]:
                q=(c.get('curve') or {}).get('best') or {}
                group['relations'].append(dict(id=c['id'],a=c['a'],b=c['b'],
                    question_a=c.get('question_a'),question_b=c.get('question_b'),status=c['review']['status'],
                    reason=c['review'].get('reason'),quote_error=c.get('quote_error'),
                    priced=bool(c.get('curve')),net_floor=q.get('net_floor')))
        ranked.append(group)
    # Show eligible event IDs lacking recorded proofs first. This is a research
    # triage view and deliberately makes no claims about economic independence.
    ranked.sort(key=lambda row:(not row['eligible'],bool(row['proven']),-row['eligible'],row['id']))
    return dict(as_of=utc(now),run=run['id'],run_at=run.get('finished_at'),
                total=len(ranked),missing_event_ids=missing,events=ranked[:20])
