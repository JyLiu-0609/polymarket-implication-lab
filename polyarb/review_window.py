"""Read-only review history and a paired replay on logged candidate sets."""
from collections import Counter
from datetime import datetime, timedelta
import re
import time
from zoneinfo import ZoneInfo

from .observation_window import PRICED, require
from .util import Blocked, digest, epoch, utc

SLOTS = 48
STAGES = ('unrequested','first_priced','first_blocked','repeat_priced','repeat_blocked')


# A title is a search hint. These checks never feed the proof or price pipeline.
_MONTHS = 'January February March April May June July August September October November December'.split()
_BY = re.compile(r'(.+) by ([A-Za-z]+) ([0-9]{1,2}), ([0-9]{4})\?')
_CLOCK = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})')


def _dates(a,b):
    matches=[_BY.fullmatch(q) if isinstance(q,str) else None for q in (a,b)]
    if not all(matches) or matches[0][1]!=matches[1][1]:
        return None
    try:
        dates=[datetime(int(m[4]),_MONTHS.index(m[2])+1,int(m[3]),23,59,
                        tzinfo=ZoneInfo('America/New_York')) for m in matches]
    except ValueError:
        return None
    return dates if dates[0]!=dates[1] else None


def deadline_hint(a,b):
    d=_dates(a,b)
    if d:
        return 'earlier' if d[0]<d[1] else 'later'


def deadline_detail(a,b):
    """Compare only stated creation-to-deadline intervals, never event truth."""
    dates=_dates(a.get('question'),b.get('question'))
    if not dates:
        return None
    def clock(x):
        if not isinstance(x,str) or not _CLOCK.fullmatch(x):
            raise ValueError('unknown_instant')
        return datetime.fromisoformat(x)
    answer=dict(window='check_rules',dates=[d.date().isoformat() for d in dates])
    try:
        text=a['description']
        if (not isinstance(text,str) or not text.strip() or text!=b.get('description')
                or not a['id'] or not b['id'] or str(a['id'])==str(b['id'])
                or any(a.get(k)!=b.get(k) for k in ('resolutionSource','fallbackResolutionType','resolutionMechanism'))
                or any(m.get('negRisk') is not False or m.get('additionalContext') or m.get('clarifications')
                       or len(m['events'])!=1 or not m['events'][0]['id'] for m in (a,b))
                or str(a['events'][0]['id'])!=str(b['events'][0]['id'])):
            return answer
        begins=[clock(m['createdAt']) for m in (a,b)]
        if any(clock(m['endDate'])!=end or start>=end for m,start,end in zip((a,b),begins,dates)):
            return answer
        if re.search(r'fair market price|50/50|cancelled|canceled|\bvoid\b|invalid market',text,re.I):
            return dict(answer,window='exception')
        if not re.search(r'\bbetween market creation and the (?:listed|specified) date, 11:59 PM ET\b',text):
            return dict(answer,window='unbound')
        # A lack of lexical hits is not evidence that no other exception exists.
        answer['late_confirmation']=True if re.search(
            r'\bmay remain open for three calendar days \(ET\) after the specified date\b',text,re.I) else None
        diff=begins[1]-begins[0]
        us=(diff.days*86400+diff.seconds)*1000000+diff.microseconds
        return dict(answer,starts=[a['createdAt'],b['createdAt']],gap_us=max(0,us),
                    window='ends_later' if dates[0]>dates[1] else
                           'earlier_start' if us>0 else 'contained')
    except (KeyError,IndexError,ValueError,TypeError,OverflowError):
        return answer


def compact(run):
    """Keep only the fields used to check and compare the two selections."""
    data={k:run[k] for k in ('id','mode','started_at','finished_at','coverage','quote_attempts',
                            'review_counts','valid_quotes','positive_snapshot_quotes')}
    data['candidates']=[]
    for c in run['candidates']:
        item={k:c[k] for k in ('a','b','queue_key','family','retrieval','rule_hash_a','rule_hash_b',
                'transient','first_quote','status','origin','proof_withdrawn') if k in c}
        item['decision']=c['review']['status']
        item['reason']=c['review']['reason']
        data['candidates'].append(item)
    return data


def checked(record):
    """Reject missing decisions, mixed rounds or incompatible observation units."""
    r=record['run']
    require(r and r['mode']=='LIVE_PUBLIC_DATA_PAPER_ONLY' and r['id']==record['id']
            and r['started_at']==record['started'] and r['finished_at']==record['at']
            and epoch(record['started'])<=epoch(record['at'])<=record['published'],'missing_or_wrong_run')
    cov=r['coverage']
    items=r['candidates']
    require(cov['semantic_pairs_reviewed']==len(items) and cov['baselines']==0
            and len({c['queue_key'] for c in items})==len(items)
            and cov['transient_reviews']==sum(c.get('transient') is True for c in items)
            and dict(Counter(c['decision'] for c in items))==r['review_counts'],'wrong_review_population')
    receipts=[]
    priced=positive=0
    out=[]
    for c in items:
        key=c['queue_key']
        require(c['a']!=c['b'] and c['origin']=='live' and not c.get('proof_withdrawn')
                and key==digest([c[k] for k in ('a','b','rule_hash_a','rule_hash_b')]),'wrong_review_version')
        status=c['status']
        stage='unrequested'
        if 'first_quote' in c:
            first=c['first_quote']
            require(type(first) is bool and c['decision']=='proven'
                    and status in (*PRICED,'quote_blocked'),'invalid_request')
            receipts.append([c['a'],c['b'],c['family'],first,status])
            priced+=int(status in PRICED)
            positive+=int(status=='positive_conditional_quote')
            stage=('first_' if first else 'repeat_')+('priced' if status in PRICED else 'blocked')
        elif c['decision']=='proven':
            require(status in ('deferred_by_book_budget','quote_blocked'),'unbound_price')
        else:
            require(status==c['decision'] and status in ('rejected','needs_review','needs_evidence',
                    'needs_human_review','disproven'),'invalid_review')
        group=c['family'] if c['family'] and c['family']!='unclassified' else None
        out.append((key,tuple(sorted((c['a'],c['b']))),group,
                    c.get('transient') is True,c['decision']=='proven',stage))
    require(receipts==record['checks'] and len(receipts)==r['quote_attempts']==record['first']+record['repeat']
            and sum(x[3] for x in receipts)==record['first']
            and priced==record['valid']==r['valid_quotes']
            and positive==r['positive_snapshot_quotes'],'inconsistent_quote_population')
    return out


def without_slot(run):
    return [i for i,c in enumerate(run['candidates'])
            if c['decision']=='needs_review' and c['reason']=='model_budget_exhausted']


def pending_groups(rounds, positions):
    """A group is wholly pending only if all its observed visits lack a slot."""
    require(len(rounds)==len(positions),'missing_slot_history')
    other=set()
    absent=[]
    for pool,indices in zip(rounds,positions):
        require(all(type(i) is int and 0<=i<len(pool) for i in indices)
                and sorted(set(indices))==indices,'bad_slot_index')
        missing=set(indices)
        for i,row in enumerate(pool):
            if i in missing:
                require(not row[4] and row[5]=='unrequested','contradictory_slot')
                absent.append(row)
            else:
                other.add(row[2])
    groups={r[2] for r in absent if r[2] is not None}
    only=groups-other
    return dict(visits=len(absent),versions=len({r[0] for r in absent}),groups=len(groups),
                only_groups=len(only),only_versions=len({r[0] for r in absent if r[2] in only})),only


def assign(pool, seen_keys, seen_groups, diversify):
    """Only key, group and original order enter the choice."""
    n=min(len(pool),SLOTS)
    if not diversify or n==len(pool):
        return pool[:n]
    chosen=pool[:n//2]
    rest=pool[n//2:]
    used={x[2] for x in chosen}
    while len(chosen)<n:
        def rank(i):
            key,_,group=rest[i][:3]
            return (bool(group and group not in used),bool(group and group not in seen_groups),
                    key not in seen_keys)
        item=rest.pop(max(range(len(rest)),key=rank))
        chosen.append(item)
        used.add(item[2])
    return chosen


def totals(rows):
    proofs=[r for r in rows if r[4]]
    stages=Counter(r[5] for r in rows)
    temporary=[r for r in rows if r[3]]
    unique=lambda a,k:len({r[k] for r in a if r[k] is not None})
    return dict(reviews=len(rows),versions=unique(rows,0),pairs=unique(rows,1),
                groups=unique(rows,2),unknown_groups=sum(r[2] is None for r in rows),
                temporary=len(temporary),temporary_versions=unique(temporary,0),
                proved=len(proofs),proved_versions=unique(proofs,0),proved_groups=unique(proofs,2),
                first=stages['first_priced']+stages['first_blocked'],
                priced=stages['first_priced']+stages['repeat_priced'],
                unrequested=stages['unrequested'])


def compare(rounds, trace=None):
    """Two independent histories. Pricing measures overlap with logged requests."""
    def arm(diversify):
        keys=set()
        groups=set()
        choices=[]
        selected_proofs={}
        for i,pool in enumerate(rounds):
            choice=assign(pool,keys,groups,diversify)
            choices.extend(choice)
            for key,_,group,_,proved,_ in choice:
                if group is not None and proved:
                    selected_proofs[(i,key)]=group
            keys.update(r[0] for r in choice)
            groups.update(r[2] for r in choice if r[2] is not None)
        return totals(choices),selected_proofs
    baseline,old=arm(False)
    alternate,new=arm(True)
    base_groups,alt_groups=set(old.values()),set(new.values())
    if trace is not None:
        trace.update({k:'gain' for k,g in new.items() if g not in base_groups})
        trace.update({k:'lost' for k,g in old.items() if g not in alt_groups})
    return dict(all_logged=totals([r for pool in rounds for r in pool]),
                recorded=baseline,diverse=alternate,proof_groups_gained=len(alt_groups-base_groups),
                proof_groups_lost=len(base_groups-alt_groups))



def event_ids(label):
    """A compound label is a set of participating event IDs, not another event."""
    if not isinstance(label,str) or not re.fullmatch(r'events:[1-9][0-9]*(?:,[1-9][0-9]*)*',label):
        return ()
    parts=label[7:].split(',')
    return tuple(parts) if len(parts)==len(set(parts)) else ()


def earlier_requests(db, cutoff, *, include_pairs=False):
    """Count only published surveys preceding the entire review window."""
    from .price_paths import attribute
    from .survey import TAIPEI
    import json
    try:
        end=datetime.fromtimestamp(epoch(cutoff),TAIPEI)
        start=end.replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=3)
        days=[(start+timedelta(days=i)).date().isoformat() for i in range(4)]
        records=[]
        for key,body,written in db.execute("""SELECT key,body,updated FROM objects
                WHERE kind='scout_round' AND updated>=? AND updated<? ORDER BY updated,key""",
                (start.timestamp(),epoch(cutoff))):
            r=json.loads(body)
            require(r['id']==key,'wrong_prior_key')
            if epoch(r['at'])>=start.timestamp():
                records.append((r,written))
        meta=dict(begin=days[0],cutoff=cutoff,rounds=len(records))
        if not records:
            return dict(meta,state='empty')
        report=attribute(records)
        if include_pairs:
            meta['prior_pairs']={tuple(sorted(check[:2])) for row,_ in records for check in row['checks']}
        prior=[(x['group'],x['kind']!='never') for x in report['items']]
        return dict(meta,state='recorded',prior=prior,unclassified=report['unclassified'],
                    missing_days=[d for d in days if d not in report['rounds_by_day']])
    except (KeyError,ValueError,OverflowError,OSError,TypeError,AttributeError,IndexError):
        return dict(state='unknown')


def group_marks(candidates,count):
    """Report the collector's group flag only on first pairs with reconciled totals."""
    marks=[]
    groups=set()
    for c in candidates:
        if 'first_quote' in c:
            flag=c.get('first_group')
            if type(flag) is not bool or flag and (not c.get('family') or
                    c['family']=='unclassified' or c['family'] in groups):
                return [None]*len(candidates)
            if flag:
                groups.add(c['family'])
        marks.append(c.get('first_group') if c.get('first_quote') is True and
                     c.get('family') not in (None,'','unclassified') else None)
    return marks if type(count) is int and len(groups)==count else [None]*len(candidates)


def pair_supply(prior,rounds,positions):
    """Use earlier published requests only. An unrequested proof cannot age into a revisit."""
    require(isinstance(prior,set) and len(rounds)==len(positions),'missing_prior_request_history')
    seen=prior.copy()
    labels=[]
    stats={key:dict(visits=0,pairs=set(),requested=0,versions=set())
           for key in ('proof_seen','proof_gap','pending_gap','other_gap','other_seen')}
    for pool,missing in zip(rounds,positions):
        waiting=set(missing)
        require(len(waiting)==len(missing) and all(type(i) is int and 0<=i<len(pool)
                and not pool[i][4] for i in waiting),'invalid_missing_slots')
        current=set()
        batch=[]
        for i,(key,pair,group,temporary,proof,stage) in enumerate(pool):
            require(stage in STAGES and (stage=='unrequested' or proof),'invalid_pair_stage')
            require(not (stage.startswith('first_') and pair in seen),'contradictory_first')
            if proof:
                kind='proof_seen' if pair in seen else 'proof_gap'
            elif pair in seen:
                kind='other_seen'
            else:
                kind='pending_gap' if i in waiting else 'other_gap'
            batch.append(kind)
            data=stats[kind]
            data['visits']+=1
            data['versions'].add(key)
            data['pairs'].add(pair)
            if stage!='unrequested':
                data['requested']+=1
                current.add(pair)
        seen.update(current)
        labels.append(batch)
    return {k:dict(v,versions=len(v['versions']),pairs=len(v['pairs'])) for k,v in stats.items()},labels


def event_reach(prior, rounds, positions):
    """Partition unique event IDs by prior visibility and furthest recorded outcome."""
    pending_groups(rounds,positions)
    before={}
    for label,priced in prior:
        require(type(priced) is bool,'invalid_prior_price')
        for eid in event_ids(label):
            if priced or eid not in before:
                before[eid]='priced' if priced else 'attempted'
    stages=('no_slot','other','unquoted','blocked','priced')
    buckets={key:dict.fromkeys(stages,0) for key in ('unseen','attempted','priced')}
    best={}
    unknown=0
    for pool,missing in zip(rounds,positions):
        missing=set(missing)
        for j,(_,_,label,_,proof,status) in enumerate(pool):
            ids=event_ids(label)
            if not ids:
                unknown+=1
                continue
            require(status in STAGES and (proof or status=='unrequested'),'wrong_stage')
            if status=='unrequested':
                rank=2 if proof else 0 if j in missing else 1
            else:
                rank=4 if status.endswith('_priced') else 3
            for eid in ids:
                best[eid]=max(best.get(eid,0),rank)
    by_id={}
    for eid,rank in best.items():
        pre=before.get(eid,'unseen')
        buckets[pre][stages[rank]]+=1
        by_id[eid]=[pre,stages[rank]]
    return dict(events=len(by_id),unknown_visits=unknown,buckets=buckets,by_id=by_id)


def scan_calls(run):
    """Classify a scan's synchronous limit only, never infer advisor quota."""
    ai=run.get('ai')
    cfg=run.get('config')
    if not isinstance(ai,dict) or not isinstance(cfg,dict):
        return 'unknown'
    n,cap=ai.get('calls_this_scan'),ai.get('call_cap')
    if (type(n) is not int or type(cap) is not int or type(ai.get('configured')) is not bool
            or type(cfg.get('model_call_limit')) is not int or cfg['model_call_limit']!=cap
            or not 0<=n<=cap):
        return 'unknown'
    if not ai['configured']:
        return 'unknown' if n else 'unconfigured'
    return 'zero' if not cap else 'used' if n==cap else 'remaining'


def supply_record(row, probe, now):
    """Return only the last matching probe. No model or budget decisions here."""
    if probe is None and row is None:
        return {'state':'missing'}
    if type(probe) not in (int,float) or not 0<probe<=now:
        return {'state':'unknown'}
    if row is None:
        return {'state':'unresolved','probe':probe}
    try:
        at=epoch(row['at'])
        available,minimum,selected=(row[k] for k in ('available','minimum','selected'))
        require(isinstance(row['at'],str) and all(type(k) is int and k>=0
                for k in (available,minimum,selected)) and minimum>0
                and selected<=available and (available>=minimum or selected==0),
                'inconsistent_wide_supply')
        # last_wide_probe is a float. Its companion timestamp is rounded
        # to microseconds by utc(). Only match that exact serialization.
        if row['at']!=utc(probe):
            return {'state':'unresolved','probe':probe} if at<probe else {'state':'unknown'}
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError,OSError):
        return {'state':'unknown'}
    outcome='short' if available<minimum else 'after_refresh' if selected<minimum else 'sufficient'
    return dict(state='recorded',at=row['at'],age=int(now-probe),available=available,minimum=minimum,
                selected=selected,outcome=outcome,
                shortfall=max(0,minimum-(available if outcome=='short' else selected)))


def read_history(store):
    """Join only complete retained summary/run pairs within one read transaction."""
    from .pipeline import latest
    with store.snapshot() as view,view.connect() as db:
        summaries=list(db.execute("""SELECT key,updated FROM objects WHERE kind='scout_round'
                                      ORDER BY updated DESC,key DESC LIMIT 8"""))[::-1]
        if not summaries:
            return dict(state='empty',rounds=0)
        rounds=[]
        positions=[]
        scan_counts=Counter()
        cutoff=None
        details={}
        previous=0
        for rid,published in summaries:
            try:
                s=view.get('scout_round',rid)
                r=latest(view,run_id=rid)
                require(r and rid==s['id'] and previous<epoch(s['survey']['started']),'missing_or_overlapping_round')
                previous=published
                cutoff=cutoff or s['survey']['started']
                scan_counts[scan_calls(r)]+=1
                body=compact(r)
                pool=checked(dict(s,started=s['survey']['started'],published=published,run=body))
                positions.append(without_slot(body))
                rounds.append(pool)
                marks=group_marks(r['candidates'],s.get('first_groups'))
                for item,c,mark in zip(pool,r['candidates'],marks,strict=True):
                    key=item[0]
                    series=details.setdefault(key,dict(key=key,a=c['a'],b=c['b'],group=item[2],
                        title_a=c.get('question_a'),title_b=c.get('question_b'),visits=[]))
                    series['visits'].append(dict(run=rid,id=c['id'],at=s['at'],temporary=item[3],
                        index=len(rounds)-1,group=item[2],first_group=mark,
                        decision=c['review']['status'],stage=item[5],reason=c['review']['reason'],
                        delay_block=item[5] in ('first_blocked','repeat_blocked') and c.get('quote_error')=='request_latency_exceeded'))
            except (KeyError,IndexError,TypeError,ValueError,OverflowError,AttributeError,OSError) as exc:
                return dict(state='unknown',rounds=len(summaries),run=rid,
                            reason=str(exc) if isinstance(exc,Blocked) else 'missing_review_evidence')
        reach=earlier_requests(db,cutoff,include_pairs=True)
        supply=supply_record(view.get('rotation','wide_supply'),view.get('rotation','last_wide_probe'),time.time())
    pair_history=dict(state='unknown')
    by_visit={}
    if reach['state']=='recorded':
        seen=reach.pop('prior_pairs')
        try:
            stats,labels=pair_supply(seen,rounds,positions)
            pair_history=dict(state='recorded',stats=stats)
            by_visit={(i,row[0]):tag for i,batch in enumerate(rounds)
                      for row,tag in zip(batch,labels[i],strict=True)}
        except Blocked as exc:
            pair_history.update(reason=str(exc))
        prior=reach.pop('prior')
        reach['unparsed_prior']=sum(not event_ids(g) for g,_ in prior)
        reach.update(event_reach(prior,rounds,positions))
    trace={}
    results=compare(rounds,trace)
    pending,only=pending_groups(rounds,positions)
    for version in details.values():
        version['deadline_hint']=deadline_hint(version['title_a'],version['title_b'])
        for visit in version['visits']:
            visit['pair_history']=by_visit.get((visit['index'],version['key']))
            visit['pending_group']=visit['group'] in only
            visit['events']=event_ids(visit['group'])
            visit['contribution']=trace.get((visit.pop('index'),version['key']))
    return dict(state='recorded',rounds=len(rounds),slots=SLOTS,from_at=summaries[0][1],
                through=summaries[-1][1],pair_history=pair_history,scan_calls=dict(scan_counts),supply=supply,reach=reach,pending=pending,results=results,versions=list(details.values()))
