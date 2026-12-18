"""Daily snapshot ledger. The same unordered pair contributes at most once per metric."""
from collections import Counter,defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo
import json
import re
import time

from .rotation import identity
from .util import dec, epoch

TAIPEI=ZoneInfo('Asia/Taipei')
TYPES={'sports','rates','politics','geopolitics','earnings','equities'}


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


def record(store,r):
    trades=[t for t in store.trades() if t['id'] in r['trades_this_run']]
    filled={t['plan']['candidate_id'] for t in trades if paired(t,r['config'])}
    rows=[]
    held=set()
    for c in r['candidates']:
        if c.get('review',{}).get('reason')=='discretionary_replacement_source':
            held.add(identity(c))
        if 'first_quote' not in c:
            continue
        rows.append([*identity(c),topic(c),c['family'],c['first_quote'],bool(c.get('curve')),
                     c['status']=='positive_conditional_quote',c['id'] in filled])
    return dict(day=day(r['finished_at']),rows=rows,held_compute=sorted(held),
                started=r.get('started_at',r['finished_at']),
                eligible=r.get('eligible_count'),retrieved=r['coverage'].get('semantic_pairs_retrieved'),
                indexed=r['discovery']['catalog'].get('frontier',{}))


def report(store, date=None):
    date=date or day(time.time())
    if datetime.strptime(date,'%Y-%m-%d').date().isoformat()!=date:
        raise ValueError('expected YYYY-MM-DD')
    topics=defaultdict(Counter)
    unique=set()
    events=set()
    positive=set()
    valid=set()
    paired_ids=set()
    held=set()
    fresh_priced=set();fresh_positive=set();fresh_pairs=set()
    attempts=0
    blocks=Counter()
    with store.connect() as db:
        db.execute('BEGIN')
        rounds=[json.loads(row[0]) for row in db.execute("""SELECT body FROM objects
            WHERE kind='scout_round' AND json_extract(body,'$.survey.day')=? ORDER BY updated""",(date,))]
        calls=[json.loads(row[0]) for row in db.execute("SELECT body FROM objects WHERE kind='codex_attempt'")]
    for r in rounds:
        blocks.update(r.get('blocked',{}))
        held.update(tuple(key) for key in r['survey'].get('held_compute',[]))
        for a,b,sector,family,fresh,priced,edge,filled in r['survey']['rows']:
            key=(a,b)
            attempts+=1
            if family!='unclassified':
                events.add(family)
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
    return dict(date=date,timezone='Asia/Taipei',rounds=len(rounds),attempts=attempts,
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
                codex_calls=sum(not c.get('cache_hit') and c.get('state')!='started' for c in calls),codex_verdicts=dict(Counter(c.get('verdict') or c.get('state') for c in calls)),
                codex_errors=sum(bool(c.get('error')) for c in calls),
                last_index=rounds[-1]['survey']['indexed'] if rounds else {},
                scope='Completed survey-enabled background rounds by snapshot date. No uptime extrapolation. Stream-only signals excluded.')
