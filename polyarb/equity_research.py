"""Read-only lead generation from retained equity closes. Never supplies a price certificate."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
import json
import sqlite3
import re
import time
from zoneinfo import ZoneInfo
import zlib

from .market_catalog import market_body
from .markets import array, token, tradable
from .observation_window import require
from .util import Blocked, dec, digest, epoch, utc

EASTERN = ZoneInfo('America/New_York')
FEED = re.compile(r'https://pythdata\.app/explore/Equity\.US\.([A-Z]{1,6})%2FUSD')
# Display names and rule subjects must both identify the same declared feed.
NAMES = dict(AAPL=('Apple','Apple'), AMZN=('Amazon','Amazon.com, Inc.'),
             GOOGL=('Google','Alphabet Inc.'), META=('Meta','Meta Platforms, Inc.'),
             MSFT=('Microsoft','Microsoft Corporation'), MU=('Micron','Micron Technology, Inc.'),
             NFLX=('Netflix','Netflix, Inc.'), NVDA=('NVIDIA','NVIDIA'),
             OPEN=('Opendoor','Opendoor Technologies Inc.'), PLTR=('Palantir','Palantir Technologies Inc.'),
             SPCX=('SpaceX','SpaceX'), TSLA=('Tesla','Tesla, Inc.'), SPY=('USA500 ETF','the USA500 ETF'))
# Complete v2 clause fingerprints after exact issuer, URL and period substitution only.
# These are retrieval constraints for development review, not approved adjudication rules.
BODIES = dict(day='8048e3f9be491f7d3067a1efd021b9c037a5087f22032a7d5c6ffe44bc8ccb31',
              etf='be4aded5077dd481a6fba0c5be6d7b1ecf4a5ea6c9dd96b9b39ad452294103c2',
              week='c8f5e2350d73bb7f62e521a151764b3cf5f08e4a48d43f907b2855718fd0564f',
              month='79c2140dced1e0b0661060b79cfb4e6083b14e2f08e6811835ce4520e19cf70d')


def template(m, event, ticker, end):
    """The catalog day is an alignment check. It cannot confirm a trading calendar."""
    require(ticker in NAMES, 'issuer')
    name, issuer = NAMES[ticker]
    if ticker!='SPY':
        name += f' ({ticker})'
        issuer += f' ({ticker})'
    label = m['groupItemTitle']
    require(re.fullmatch(r'\$[0-9]{1,8}(?:\.[0-9]{1,4})?',label) and dec(label[1:])>0, 'threshold')
    q = m['question']
    date = end.strftime('%B ')+str(end.day)
    month = end.strftime('%B')
    monday = end-timedelta(days=end.weekday())
    week = monday.strftime('%B ')+str(monday.day)
    period = f'{date}, {end.year}'
    if ticker=='SPY':
        kind='etf'
        expected=f'{name} closes above ___ on {date}?'
        question=expected.replace('___',label)
    elif q==f'Will {name} finish week of {week} above {label}?':
        kind, period='week',None
        expected=f'Will {name} finish week of {week} above___?'
        question=q
    elif q==f'Will {name} close above {label} end of {month}?':
        kind,period='month',f'{month} {end.year}'
        expected=f'Will {name} close above ___ end of {month}?'
        question=q
    else:
        kind='day'
        expected=f'{name} closes above ___ on {date}?'
        question=f'Will {name} close above {label} on {date}?'
    require(q==question and event.get('title')==expected, 'title_date')
    body=m['description']
    require(event.get('description')==body or
            (kind=='etf' and event.get('description')==expected), 'event_context')
    require('<' not in body and '>' not in body and issuer in body
            and m['resolutionSource'] in body, 'rule_text')
    normalized=body.replace(m['resolutionSource'],'<feed>').replace(issuer,'<issuer>')
    if period:
        require(period in normalized, 'rule_date')
        normalized=normalized.replace(period,'<period>')
    require(sha256(normalized.encode()).hexdigest()==BODIES[kind], 'rule_text')
    return kind,dec(label[1:])


def inspect(row, m, ticker):
    require(row['id']==m['id'] and re.fullmatch(r'[1-9][0-9]{0,15}',m['id'])
            and m['question']==row['title'] and m.get('conditionId'), 'identity')
    require(m['version']=='v2' and m['resolutionMechanism']=='oracle'
            and m['fallbackResolutionType']=='equal_split', 'policy')
    require(isinstance(m['conditionId'],str) and m['conditionId'].strip(), 'incomplete')
    ids=array(m.get('positionIds'))
    require(len(ids)==2 and all(isinstance(v,str) and re.fullmatch(r'[1-9][0-9]{0,77}',v)
                                for v in ids), 'incomplete')
    require(m.get('tradingEligible') is True and m.get('archived') is False, 'state')
    require(len(m['events'])==1, 'event_context')
    event=m['events'][0]
    require(event.get('negRisk') is False and str(event['id']).isdigit()
            and event['resolutionSource']==m['resolutionSource']
            and event['endDate']==m['endDate'], 'event_context')
    for obj in (m,event):
        require(not any(obj.get(k) for k in ('additionalContext','clarifications','_inline_context',
                'sportsMarketType','line','gameStartTime','cancellationPolicy','voidPolicy',
                'missingDataPolicy')), 'extra_context')
    require(not m.get('_clarification_check') and not array(m.get('umaResolutionStatuses') or []),
            'extra_context')
    seen=epoch(m['_fetched_at'])
    require(abs(row['seen']-seen)<=1e-6 and epoch(m['createdAt'])<=epoch(m['startDate'])<=seen,
            'clocks')
    tradable(m,seen)
    end=datetime.fromisoformat(m['endDate'])
    require(end.tzinfo is not None and end.astimezone(EASTERN).hour in (13,16)
            and not any((end.minute,end.second,end.microsecond)), 'clocks')
    day=end.astimezone(EASTERN).date()
    kind,target=template(m,event,ticker,day)
    return dict(m=m,price=target,seen=seen,ticker=ticker,day=day.isoformat(),kind=kind,
                source=row['source'],category=row['category'],event=str(event['id']))


def _select(db):
    """Bound decompression work to a declared slice. Never silently cut a cohort."""
    rows=db.execute('''SELECT id,title,source,category,seen,status,
                      CASE WHEN length(body)<=262144 THEN body END AS body
                      FROM markets WHERE title LIKE '% above $%' ORDER BY id LIMIT 1501''')
    excluded=Counter()
    groups=defaultdict(list)
    categories=Counter()
    events=set()
    seen=[]
    eligible=0
    for index,row in enumerate(rows):
        require(index<1500,'equity_slice_limit')
        try:
            inflater=zlib.decompressobj()
            raw=inflater.decompress(row['body'],256*1024+1)
            require(len(raw)<=256*1024 and inflater.eof and not inflater.unused_data,
                    'equity_invalid_catalog')
            m=json.loads(raw)
            matched=FEED.fullmatch(m.get('resolutionSource') or '')
        except (ValueError,TypeError,zlib.error,AttributeError,RecursionError) as error:
            raise Blocked('equity_invalid_catalog') from error
        if not matched:
            continue
        categories[row['category']]+=1
        entries=m.get('events')
        valid=isinstance(entries,list) and len(entries)==1 and isinstance(entries[0],dict)
        if valid and str(entries[0].get('id')).isascii() and str(entries[0].get('id')).isdigit():
            events.add(str(m['events'][0]['id']))
        seen.append(row['seen'])
        if row['status']!='eligible':
            excluded[row['status']]+=1
            continue
        eligible+=1
        try:
            require(valid, 'incomplete')
            obs=inspect(row,m,matched[1])
        except Blocked as error:
            excluded[str(error)]+=1
        except (KeyError,ValueError,AttributeError,ArithmeticError,IndexError,TypeError,OverflowError):
            excluded['incomplete']+=1
        else:
            groups[obs['event']].append(obs)
    selected={}
    consistent={}
    for group,members in groups.items():
        unique={(v['ticker'],v['kind'],v['m']['description'],v['m']['endDate']) for v in members}
        conditions={v['m']['conditionId'] for v in members}
        tokens={token(v['m'],side) for v in members for side in ('yes','no')}
        if (len(unique)!=1 or len(conditions)!=len(members) or len(tokens)!=2*len(members)
                or len({v['price'] for v in members})!=len(members)):
            excluded['conflicting_group']+=len(members)
            continue
        consistent[group]=members
        if len(members)<2:
            excluded['single']+=len(members)
            continue
        # Narrowest adjacent distance first, then smaller lower target and stable IDs.
        ordered=sorted(members,key=lambda v:v['price'])
        for low,high in zip(ordered,ordered[1:]):
            key=high['ticker'],high['day']
            rank=high['price']-low['price'],low['price'],group,high['m']['id'],low['m']['id']
            if key not in selected or rank<selected[key][0]:
                selected[key]=(rank,high,low)
    chosen=sorted(selected.values(),key=lambda p:(p[1]['day'],p[1]['ticker']))
    stats=dict(markets=len(seen),events=len(events),eligible=eligible,categories=dict(categories),
               old_unknown=categories['unknown'],exclusions=dict(excluded),representatives=len(chosen),
               other_levels=len(seen)-sum(excluded.values())-2*len(chosen),
               symbols=len({v['ticker'] for _,v,_ in chosen}),
               first_seen=utc(min(seen)) if seen else None,last_seen=utc(max(seen)) if seen else None)
    stats['periods'],extra=_period_candidates(consistent,chosen)
    stats['start_mismatch']=sum(epoch(hi['m']['startDate'])!=epoch(lo['m']['startDate']) for _,hi,lo in chosen)
    stats['period_counts']=dict(Counter(v['kind'] for _,v,_ in chosen))
    return stats,chosen,extra


def _period_candidates(groups, ordinary):
    """One day/week comparison per ticker and local date, never a proof."""
    by_day=defaultdict(lambda: defaultdict(set))
    for event,members in groups.items():
        v=members[0]
        if v['kind'] in ('day','week'):
            by_day[v['ticker'],v['day']][v['kind']].add(event)
    rejected=Counter()
    pairs=[]
    overlap={(hi['ticker'],hi['day']) for _,hi,_ in ordinary}
    for key,kinds in sorted(by_day.items()):
        if len(kinds)!=2:
            continue
        if any(len(events)!=1 for events in kinds.values()):
            rejected['ambiguous']+=1
            continue
        members=[v for events in kinds.values() for event in events for v in groups[event]]
        if len({(v['m']['resolutionSource'],v['m']['endDate']) for v in members})!=1:
            rejected['different_close']+=1
            continue
        if (len({v['m']['conditionId'] for v in members})!=len(members) or
                len({token(v['m'],side) for v in members for side in ('yes','no')})!=2*len(members)):
            rejected['identity']+=1
            continue
        # At most 1,500 rows in this slice. No cross-product is materialised.
        # The nearest price might have been sampled before the other leg existed.
        days=groups[next(iter(kinds['day']))]
        weeks=groups[next(iter(kinds['week']))]
        starts={v['m']['id']:epoch(v['m']['startDate']) for v in members}
        best=None
        for day in days:
            for week in weeks:
                if (starts[day['m']['id']]>week['seen'] or starts[week['m']['id']]>day['seen']):
                    continue
                # Equal targets have no preferred implication direction. Show weekly first.
                hi,lo=(week,day) if week['price']>=day['price'] else (day,week)
                rank=hi['price']-lo['price'],lo['price'],hi['m']['id'],lo['m']['id']
                if best is None or rank<best[0]:
                    best=rank,hi,lo
        if best is None:
            rejected['disjoint_snapshots']+=1
        else:
            pairs.append(best)
    stats=dict(count=len(pairs),excluded=dict(rejected),
               start_mismatch=sum(epoch(hi['m']['startDate'])!=epoch(lo['m']['startDate']) for _,hi,lo in pairs),
               overlap=sum((hi['ticker'],hi['day']) in overlap for _,hi,_ in pairs),
               equal=sum(hi['price']==lo['price'] for _,hi,lo in pairs))
    return stats,pairs


def _terms(hi,lo):
    """Raw catalog facts and conditional boundary checks, never an actual calendar."""
    a,b=hi['m'],lo['m']
    start=[m['startDate'] for m in (a,b)]
    periods=[v['kind'] for v in (hi,lo)]
    # If the two prices can differ, the higher target can win while the lower loses.
    # The extra cent is an illustrative strict inequality, not a tick assumption.
    independent_a=hi['price']+dec('0.01')
    independent_b=lo['price']
    return dict(periods=periods,events=[hi['event'],lo['event']],
                starts=start,start_gap_seconds=abs(epoch(start[0])-epoch(start[1])),
                observed=[utc(v['seen']) for v in (hi,lo)],
                observation_gap_seconds=abs(hi['seen']-lo['seen']),
                trading_day_verified=None,adjustment_verified=None,clarifications_verified=None,
                equal_targets=hi['price']==lo['price'],
                different_periods=periods[0]!=periods[1],
                shortened_explicit=[k in ('week','month') for k in periods],
                non_session_split_explicit=[k in ('day','etf') for k in periods],
                settlement_sources=[m['resolutionSource'] for m in (a,b)],
                rule_digests=[sha256(m['description'].encode()).hexdigest() for m in (a,b)],
                separate_close=dict(a=str(independent_a),b=str(independent_b),
                                    forward=int(independent_a<=hi['price'])+int(independent_b>lo['price'])))


def select(db):
    stats,chosen,_=_select(db)
    return stats,chosen


def previous_events(db):
    # A membership lookup only. It is not a claim of a prior proof or price.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='nominations'").fetchone():
        return None
    result=set()
    for row in db.execute('''SELECT DISTINCT CAST(json_extract(e.value,'$.id') AS TEXT)
            FROM nominations AS n, json_each(n.body,'$.markets') AS m,
            json_each(m.value,'$.events') AS e'''):
        if row[0]:
            result.add(row[0])
    return result


def explore(db, *, key=None,search='',status='',category='',page=0,observer=None,periods=False):
    from .research_explorer import filters
    filters(status,category,search,page)
    stats,ordinary,extra=_select(db)
    chosen=extra if periods else ordinary
    stats['view']='periods' if periods else 'ordinary'
    now=time.time()
    try:
        prior=previous_events(db)
    except sqlite3.DatabaseError:
        prior=None  # Historical membership is unknown. Never imply a new event.
    stats.update(checked_at=utc(now),past=sum(epoch(v['m']['endDate'])<=now for _,v,_ in chosen),
                 archived_events=None if prior is None else len({z['event'] for _,v,w in chosen for z in (v,w) if z['event'] in prior}))
    rows=[]
    for _,hi,lo in chosen:
        a,b=hi['m'],lo['m']
        identity=digest(['equity-periods/1' if periods else 'equity-close/1',hi,lo])
        event_seen=hi['event'] in prior if prior is not None and not periods else None
        past=epoch(a['endDate'])<=now
        if key is not None:
            if key!=identity:
                continue
            collector=None
            if observer is not None and observer.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quoted_pairs'").fetchone():
                collector=observer.execute('SELECT 1 FROM quoted_pairs WHERE lo=? AND hi=?',
                                           sorted((a['id'],b['id']))).fetchone() is not None
            def payoff(close):
                return int(close<=hi['price'])+int(close>lo['price'])
            def outcome(close):
                forward=payoff(close)
                return dict(forward=forward,reverse=2-forward)
            analysis=dict(ticker=hi['ticker'],day=hi['day'],kind='day_week' if periods else hi['kind'],
                          event=hi['event'],event_seen=event_seen,past=past,
                          high=str(hi['price']),low=str(lo['price']),at_high=outcome(hi['price']),
                          at_low=outcome(lo['price']),sources=[hi['source'],lo['source']],
                          categories=[hi['category'],lo['category']],collector_pair=collector,
                          admission=False,priceable=None,**_terms(hi,lo))
            return dict(scope='equity',id=identity,a=market_body(a),b=market_body(b),
                        status='unreviewed',analysis=analysis,last_request=None)
        if status not in ('','unreviewed') or category not in ('','equity'):
            continue
        if search and not any(search.casefold() in str(x).casefold() for x in
                (hi['ticker'],hi['event'],lo['event'],a['question'],b['question'],a['id'],b['id'])):
            continue
        rows.append(dict(id=identity,category='equity',status='unreviewed',kind='day_week' if periods else hi['kind'],
                         event_seen=event_seen,past=past,
                         ticker=hi['ticker'],day=hi['day'],question_a=a['question'],question_b=b['question']))
    require(key is None,'equity_pair_changed')
    return dict(scope='equity',study=stats,total=len(rows),rows=rows[page*20:page*20+20],
                page=page,size=20,categories=['equity'])
