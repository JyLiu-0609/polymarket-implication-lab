"""Daily snapshot ledger. The same unordered pair contributes at most once per metric."""
from collections import Counter,defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo
import json
import re
import time

from .revisit_replay import daily_comparison
from .rotation import identity
from .util import dec, epoch, utc

TAIPEI=ZoneInfo('Asia/Taipei')
TYPES={'sports','rates','politics','geopolitics','earnings','equities',
       'stocks','energy','consumer','science','government','institutions','legislation'}


def day(t):
    return datetime.fromtimestamp(epoch(t),TAIPEI).date().isoformat()


def topic(c):
    family=c.get('review',{}).get('measurement',{}).get('family','')
    if family in TYPES:
        return family
    if family=='BLS_CPI_2026':
        return 'rates'
    if family.startswith('Tomatometer:') or family=='GTA_VI_Windows_release':
        return 'entertainment'
    if re.search(r'\b(Bitcoin|Ethereum|Solana|XRP|BTC|ETH)\b',c.get('question_a',''),re.I):
        return 'crypto'
    return 'other'


def paired(t,cfg):
    if t.get('status')!='pending_resolution' or t.get('plan',{}).get('diagnostic'):
        return False
    q=dec(t['paired_shares'])
    reserve=dec(cfg['buffer_per_pair'])*q+dec(cfg['fixed_cost'])
    return (t['scenario']=='conservative' and q>0 and dec(t['unhedged_shares'])==0
            and q-dec(t['cash_spent'])-reserve>=dec(cfg['min_net_profit']))


def price_stages(candidates,cfg):
    """Final saved curve per request, including confirmed stream upgrades.

    Repeated requests are intentional here. Within one request, any feasible
    sampled size may pass each gate, even if another maximizes net profit.
    """
    counts=Counter()
    for c in candidates:
        if 'first_quote' not in c:
            continue
        lane='first' if c['first_quote'] else 'priority' if 'revisit_hint_cost' in c else 'rotation'
        counts['requests']+=1
        counts[lane+'_requests']+=1
        rows=(c.get('curve') or {}).get('rows',[])
        if not rows:
            continue
        counts['priced']+=1
        counts[lane+'_priced']+=1
        if any(dec(q['quantity'])>dec(q['a']['notional'])+dec(q['b']['notional']) for q in rows):
            counts['gross']+=1
            counts[lane+'_gross']+=1
        if any(dec(q['quantity'])>dec(q['spend']) for q in rows):
            counts['after_fees']+=1
        if any(dec(q['net_floor'])>=dec(cfg['min_net_profit']) for q in rows):
            counts['qualified']+=1
    return dict(counts)


def record(store,r):
    trades=[t for t in store.trades() if t['id'] in r['trades_this_run']]
    filled={t['plan']['candidate_id'] for t in trades if paired(t,r['config'])}
    rows=[]
    recovered=[]
    new_events=[]
    held=set()
    for c in r['candidates']:
        if c.get('review',{}).get('reason')=='discretionary_replacement_source':
            held.add(identity(c))
        if 'first_quote' not in c:
            continue
        if c.get('first_group'):
            new_events.append([c['family'],topic(c),c['question_a'][:180]])
        if c.get('initial_quote',{}).get('quote_error'):
            recovered.append([*identity(c),c['initial_quote']['quote_error']])
        rows.append([*identity(c),topic(c),c['family'],c['first_quote'],bool(c.get('curve')),
                     c['status']=='positive_conditional_quote',c['id'] in filled])
    bridges=[(c['queue_key'],bool(c.get('curve')),c['status']=='positive_conditional_quote')
             for c in r['candidates'] if c.get('retrieval')=='validated_bridge'
             and c['review']['status']=='proven']
    return dict(bridges=bridges,day=day(r['finished_at']),recovered=recovered,new_events=new_events,rows=rows,held_compute=sorted(held),
                price_stages=price_stages(r['candidates'],r.get('config',{})),
                started=r.get('started_at',r['finished_at']),
                eligible=r.get('eligible_count'),retrieved=r['coverage'].get('semantic_pairs_retrieved'),
                event_search=r['discovery']['catalog'].get('event_search',{}),
                indexed=r['discovery']['catalog'].get('frontier',{}))


def request_quality(rounds):
    """Compare the same saved requests before and after within-round recovery."""
    if not any(r['survey']['rows'] for r in rounds):
        return None

    def lanes():
        return {name: dict(requests=0, initial=0, recovered=0, priced=0, positive=0, groups=set())
                for name in ('first', 'revisit')}

    totals = lanes()
    topics = defaultdict(lanes)
    new_unpriced = set()
    later_priced = set()
    unmatched = 0
    remaining = Counter()
    rescued = Counter()
    for r in rounds:
        survey = r['survey']
        rows = survey['rows']
        if not rows:
            continue
        priced = {(a,b) for a,b,_,_,_,ok,*_ in rows if ok}
        recovery = survey.get('recovered')
        keys = {(a,b) for a,b,_ in recovery or []}
        counts = r.get('blocked')
        complete = (recovery is not None and len(keys) == len(recovery) and keys <= priced
                    and len({(row[0],row[1]) for row in rows}) == len(rows)
                    and r.get('valid') == len(priced) and isinstance(counts,dict)
                    and all(type(n) is int and n >= 0 for n in counts.values())
                    and sum(counts.values()) == len(rows) - len(priced))
        if complete:
            remaining.update(counts)
            rescued.update(reason for _,_,reason in recovery)
        else:
            unmatched += 1
        for a,b,sector,group,first,ok,positive,_ in rows:
            key = a,b
            if first and not ok:
                new_unpriced.add(key)
            elif not first and ok and key in new_unpriced:
                later_priced.add(key)
            lane = 'first' if first else 'revisit'
            for item in (totals[lane], topics[sector][lane]):
                item['requests'] += 1
                item['priced'] += int(ok)
                item['positive'] += int(positive)
                if group and group != 'unclassified':
                    item['groups'].add(group)
                if not complete:
                    item['initial'] = item['recovered'] = None
                elif item['initial'] is not None:
                    item['initial'] += int(ok and key not in keys)
                    item['recovered'] += int(key in keys)
    for bucket in (totals, *topics.values()):
        for item in bucket.values():
            item['groups'] = len(item['groups'])
    reasons = None if unmatched else {
        k: dict(initial=rescued[k]+remaining[k], recovered=rescued[k], remaining=remaining[k])
        for k in sorted(rescued.keys() | remaining.keys())}
    return dict(**totals, by_topic=dict(topics), later_priced=len(later_priced),
                unknown_rounds=unmatched, reasons=reasons)


def report(store, date=None, *, activity=False):
    date=date or day(time.time())
    if datetime.strptime(date,'%Y-%m-%d').date().isoformat()!=date:
        raise ValueError('expected YYYY-MM-DD')
    observations=[]
    topics=defaultdict(Counter)
    unique=set()
    events=set()
    positive=set()
    valid=set()
    paired_ids=set()
    held=set()
    fresh_priced=set();fresh_positive=set();fresh_pairs=set()
    attempts=0
    new_events={}
    recoveries=Counter()
    recovered=set()
    tags=Counter()
    tag_errors=Counter()
    route_rounds=0
    retry_rounds=0
    initial=0
    scanned=0
    blocks=Counter()
    prices=Counter()
    with store.connect() as db:
        if not db.in_transaction:
            db.execute('BEGIN')
        as_of=utc()
        rows=db.execute("""SELECT body,updated FROM objects
            WHERE kind='scout_round' AND json_extract(body,'$.survey.day')=? ORDER BY updated,key""",(date,))
        rounds, published = [], []
        for body, written in rows:
            rounds.append(json.loads(body))
            published.append(written)
        midnight=datetime.strptime(date,'%Y-%m-%d').replace(tzinfo=TAIPEI).timestamp()
        # Early background rounds recorded counters but no per-pair survey rows.
        # Keep them visible without guessing which first requests were priceable.
        earlier=[json.loads(row[0]) for row in db.execute("""SELECT body FROM objects
            WHERE kind='scout_round' AND json_extract(body,'$.survey') IS NULL
            AND json_extract(body,'$.at')>=? AND json_extract(body,'$.at')<?
            ORDER BY json_extract(body,'$.at')""",(utc(midnight),utc(midnight+86400)))]
        calls=[json.loads(row[0]) for row in db.execute('''SELECT body FROM objects
            WHERE kind='codex_attempt' AND json_extract(body,'$.at')>=?
            AND json_extract(body,'$.at')<? ORDER BY updated''',(utc(midnight),utc(midnight+86400)))]
        skips={row[0] for row in db.execute("SELECT key FROM objects WHERE kind='bridge_skip'")}
        shown=set()
        old=set()
        for row in db.execute("""SELECT json_extract(c.body,'$.at'),json_extract(t.body,'$.events'),
            json_extract(t.body,'$.groups[' || json_extract(c.body,'$.group') || ']')
            FROM objects c JOIN objects t ON t.kind='comparison' AND t.key=json_extract(c.body,'$.trial')
            WHERE c.kind='codex_attempt' AND json_extract(c.body,'$.kind')='breadth_screen'
            AND json_extract(c.body,'$.state')='nominated' AND json_extract(c.body,'$.at')<?""",
            (utc(midnight+86400),)):
            event_ids=json.loads(row[1])
            (shown if row[0]>=utc(midnight) else old).update(event_ids[i] for i in json.loads(row[2]))
        archived_titles={key:json.loads(body) for key,body in db.execute(
            "SELECT key,body FROM objects WHERE kind='event_titles'")}
        # Older sector ledgers predate title snapshots. Reuse the original
        # group-to-run association, never a current rule or mutable title.
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='quoted_groups'").fetchone():
            first_run=dict(db.execute('SELECT family,first_run FROM quoted_groups'))
        else:
            first_run={}
    for r in rounds:
        blocks.update(r.get('blocked',{}))
        survey=r['survey']
        if 'price_stages' in survey:
            prices.update(survey['price_stages'])
            prices['rounds']+=1
            prices['no_stream_interval']+=int(not r['stream'].get('covered_seconds'))
            prices['early_retry']+=int(r['stream'].get('state')=='no_frames_retry_next_scan')
        observations.extend(survey.get('bridges',[]))
        route=survey.get('event_search',{})
        if route:
            route_rounds+=1
        for tag,v in route.get('tags',{}).items():
            if 'error' in v:
                tag_errors[tag]+=1
            else:
                tags[tag]+=v['events']
        if 'recovered' in survey:
            retry_rounds+=1
            initial+=r['valid']-len(survey['recovered'])
            scanned+=len(survey['rows'])
        for a,b,reason in survey.get('recovered',[]):
            recovered.add((a,b))
            recoveries[reason]+=1
        for group,sector,title in survey.get('new_events',archived_titles.get(r.get('id'),[])):
            new_events[group]=dict(group=group,topic=sector,title=title,priced=False,positive=False)
        held.update(tuple(key) for key in r['survey'].get('held_compute',[]))
        for a,b,sector,family,fresh,priced,edge,filled in r['survey']['rows']:
            key=(a,b)
            attempts+=1
            if family!='unclassified':
                events.add(family)
            if first_run.get(family) and first_run[family]==r.get('id') and family not in new_events:
                new_events[family]=dict(group=family,topic=sector,title='',priced=False,positive=False)
            if family in new_events:
                new_events[family]['priced'] |= priced
                new_events[family]['positive'] |= edge
            counts=topics[sector]
            if key not in unique:
                counts['unique']+=1
                unique.add(key)
            if fresh and key not in fresh_pairs:
                counts['first']+=1
                fresh_pairs.add(key)
            for ok,seen,metric in ((priced,valid,'priced'),(edge,positive,'positive'),(filled,paired_ids,'paired')):
                if ok and key not in seen:
                    counts[metric]+=1
                    seen.add(key)
            if key in fresh_pairs and priced:
                fresh_priced.add(key)
            if key in fresh_pairs and edge:
                fresh_positive.add(key)
    calls=[c for c in calls if day(c['at'])==date]
    more={}
    if retry_rounds or route_rounds or new_events:
        more=dict(events_sampled=dict(tags),event_errors=dict(tag_errors),event_rounds=route_rounds,
                  priced_groups=sum(e['priced'] for e in new_events.values()),
                  new_group_topics=dict(Counter(e['topic'] for e in new_events.values())),
                  new_events=list(new_events.values()),recovery_rounds=retry_rounds,
                  recovery_attempts=scanned,initial_priced=initial,recovered_unique=len(recovered),
                  recovered_by_reason=dict(recoveries),recovered_requests=sum(recoveries.values()))
    if prices:
        more['price_stages']=dict(prices)
    if activity:
        more['request_quality']=request_quality(rounds)
        more['revisit_replay']=daily_comparison(rounds,published)
        more['read_at']=as_of
        more['valid_requests']=sum(int(row[5]) for r in rounds for row in r['survey']['rows'])
        more['zero_seconds']=sum(not r.get('stream',{}).get('covered_seconds') for r in rounds+earlier)
    if earlier:
        ids={r['id'] for r in earlier if 'id' in r}
        more['legacy']=dict(rounds=len(earlier),first_snapshot=earlier[0]['at'],last_snapshot=earlier[-1]['at'],
            new_markets=sum(r['new'] for r in earlier),first=sum(r['first'] for r in earlier),
            repeats=sum(r['repeat'] for r in earlier),valid_requests=sum(r['valid'] for r in earlier),
            new_groups=sum(rid in ids for rid in first_run.values()) if first_run else None,
            positive_requests=sum(r['positive'] for r in earlier),trades=sum(r['trades'] for r in earlier),
            covered_seconds=round(sum(r.get('stream',{}).get('covered_seconds',0) for r in earlier),3))
    if observations or any(c.get('kind','').startswith('bridge_') and not c.get('trial') for c in calls):
        from .bridges import report as bridge_report
        more['cross_domain']=bridge_report(calls,skips,observations)
    ids=sorted({v['trial'] for v in calls if v.get('trial')})
    if ids:
        picks=[p for v in calls if v.get('trial') for p in v.get('picks',[])]
        more['disjoint']=dict(trials=ids,events=len(shown),first_in_experiments=len(shown-old),
            nominated=len(picks),outside_baseline=sum(not p['in_baseline'] for p in picks),
            reviewed_outside_baseline=dict(Counter(v['verdict'] for v in calls if v.get('trial')
                                                   and v.get('verdict') and not v.get('in_baseline'))))
    from .util import digest
    revision=digest([rounds,earlier,calls,sorted(skips)])
    late=[r['id'] for r in rounds if r.get('published_at') and day(r['published_at'])!=date]
    if any('revision_id' in r for r in rounds):
        more.update(revision_id=revision,late_rounds=late,as_of=as_of,
                    day_policy='initial finish, provisional until all started attempts resolved')
    return dict(**more,date=date,timezone='Asia/Taipei',rounds=len(rounds),attempts=attempts,
                blocked_requests=dict(blocks),
                start=rounds[0]['survey']['started'] if rounds else None,
                end=rounds[-1]['at'] if rounds else None,
                covered_seconds=round(sum(r['stream'].get('covered_seconds',0) for r in rounds),3),
                new_markets=sum(r['new'] for r in rounds),unique=len(unique),first=len(fresh_pairs),
                held_compute=len(held),repeats=attempts-len(fresh_pairs),groups=len(events),new_groups=sum(r['first_groups'] for r in rounds),
                priced=len(valid),positive=len(positive),paired=len(paired_ids),
                first_priced=len(fresh_priced),first_positive=len(fresh_positive),
                noncrypto_first=sum(c['first'] for k,c in topics.items() if k not in ('crypto','other')),
                by_topic=dict(topics),codex_slots=len(calls),
                codex_nominated=sum(len(c.get('picks',[])) for c in calls),
                codex_reviews=sum(bool(c.get('verdict')) for c in calls),
                codex_calls=sum(c.get('model_called',not c.get('cache_hit') and c.get('state')!='started') for c in calls),codex_verdicts=dict(Counter(c.get('verdict') or c.get('state') for c in calls)),
                codex_errors=sum(bool(c.get('error')) for c in calls),
                last_index=rounds[-1]['survey']['indexed'] if rounds else {},
                scope='Completed rounds by initial snapshot date. Includes explicitly recorded, fully checked stream recoveries.' if retry_rounds else 'Completed survey-enabled background rounds by snapshot date. No uptime extrapolation. Stream-only signals excluded.')
