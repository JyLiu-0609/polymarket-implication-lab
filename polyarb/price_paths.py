"""Observed reach over the same retained requests, without rescheduling them."""
from collections import Counter
from datetime import date, timedelta
import json
import math
import re

from .observation_window import PRICED, require
from .survey import day
from .util import Blocked, digest, epoch, utc


def verify_publication(r, written):
    """Legacy summaries can lack both fields. An explicit claim must agree."""
    at = epoch(r['at'])
    stream = r.get('stream') or {}
    end = epoch(stream.get('finished_at', at))
    require(at <= end <= written and math.isfinite(written), 'inconsistent_round_order')
    if 'started_at' in stream:
        start = epoch(stream['started_at'])
        require(at <= start <= end, 'inconsistent_follow_clock')
        # follow() stores a duration rounded to the nearest millisecond.
        require(stream.get('covered_seconds',0) <= end-start+.000501, 'impossible_duration')
    if 'published_at' in r:
        require(end <= epoch(r['published_at']) <= written, 'inconsistent_publication')
    if 'revision_id' in r:
        require(r['revision_id'] == digest({k:v for k,v in r.items() if k!='revision_id'}),
                'inconsistent_revision')


def _check_recoveries(st, claims):
    """Check the disclosed follow counters. Older summaries may omit them."""
    require(st.get('observation_only',False) is False, 'observation_only_recovery')
    require(st['requested_seconds']>0 and st['state'] not in (
        'no_eligible_pairs','websocket_unavailable','no_frames_retry_next_scan'),
        'impossible_recovery')
    require(all(why in ('stale_book','asynchronous_books','empty_ask_book')
                or why.startswith('no_feasible_size:') for why in claims.values()),
            'impossible_recovery_reason')
    for field in ('ticks','frames','admitted','synchronized_pairs','valid_pairs','positive_pairs'):
        if field in st:
            require(type(st[field]) is int and st[field]>=0,'invalid_follow_count')
    require(st.get('frames',1)>0 and st.get('ticks',2)>=(2 if st['covered_seconds'] else 1),
            'impossible_recovery')
    last=math.inf
    for name in ('admitted','synchronized_pairs','valid_pairs'):
        if name in st:
            require(len(claims)<=st[name]<=last, 'inconsistent_follow_counts')
            last=st[name]
    positive=st.get('positive_pairs',0)
    require(positive<=last,'inconsistent_follow_counts')
    if 'observations' in st:
        counts=st['observations']
        require(isinstance(counts,dict) and all(type(n) is int and n>=0 for n in counts.values()),
                'invalid_follow_observations')
        if 'ticks' in st and 'admitted' in st:
            require(sum(counts.values())==st['ticks']*st['admitted'],'inconsistent_follow_volume')
        priced=sum(counts.get(k,0) for k in PRICED)
        require(priced>=st.get('valid_pairs',len(claims)) and counts.get(PRICED[1],0)>=positive,
                'missing_priced_observation')


def _verified(r):
    s=r['survey']
    rows=s['rows']
    st=r['stream']
    require(isinstance(s.get('recovered'),list),'missing_recovery_history')
    recovered=s['recovered']
    claims={(a,b):reason for a,b,reason in recovered}
    require(len(claims)==len(recovered) and all(isinstance(x,str) and x for x in claims.values()),
            'bad_recoveries')
    require(st['run']==r['id'] and all(type(st[k]) in (int,float) and math.isfinite(st[k])
            for k in ('requested_seconds','covered_seconds'))
            and 0<=st['covered_seconds']<=st['requested_seconds'],'bad_observation')
    if claims:
        _check_recoveries(st,claims)
    if st['state']=='no_eligible_pairs':
        require(not claims and st['covered_seconds']==0 and not st.get('recovered_pairs')
                and not st.get('recovered_by_reason'),'bad_empty_follow')
    else:
        require(type(st['recovered_pairs']) is int and st['recovered_pairs']==len(claims)
                and dict(Counter(claims.values()))==st['recovered_by_reason']
                and st.get('finished_at'),'bad_follow')
    checks=r['checks']
    require(len(rows)==len(checks) and all(type(r[k]) is int for k in ('first','repeat','positive','valid'))
            and r['first']+r['repeat']==len(rows)
            and all(type(n) is int and n>=0 for n in r['blocked'].values())
            and sum(r['blocked'].values())==len(rows)-r['valid'],'bad_request_counts')
    seen=set()
    first=valid=positive=0
    for (lo,hi,topic,group,new,ok,edge,filled),(a,b,label,fresh,status) in zip(rows,checks):
        pair=(lo,hi)
        require(all(isinstance(k,str) and k for k in (a,b,topic)) and a!=b
                and [lo,hi]==sorted((a,b)) and pair not in seen and label==group
                and (group is None or isinstance(group,str))
                and all(type(k) is bool for k in (new,ok,edge,filled,fresh))
                and new==fresh and status in (*PRICED,'quote_blocked')
                and ok==(status in PRICED) and edge==(status==PRICED[1])
                and (ok or pair not in claims),'bad_request')
        seen.add(pair)
        first+=new
        valid+=ok
        positive+=edge
        reason=claims.get(pair)
        stage='miss' if not ok else 'follow' if reason else 'snapshot'
        yield pair,group,topic,dict(a=a,b=b,stage=stage,reason=reason,first_request=new)
    require(claims.keys()<=seen and (first,valid,positive)==(r['first'],r['valid'],r['positive']),
            'unmatched_receipt')


def _kind(snap,follow):
    if snap is None:
        return 'only_follow' if follow is not None else 'never'
    # We do not know the intra-round order of legs across requests. If a snapshot
    # exists in this round, follow-up gets no credit for first reaching this key.
    return 'earlier' if follow is not None and follow<snap else 'snapshot'


def _totals(clocks):
    n=Counter(_kind(*x) for x in clocks.values())
    return {k:n[k] for k in ('snapshot','earlier','only_follow','never')}


_MONTHS='January February March April May June July August September October November December'.split()
_MONEY=r'(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)(?:\.[0-9]+)?'


def _subject(row):
    """Descriptive proxy from the recorded first title. Never used to approve a pair."""
    if not re.fullmatch(r'events:[1-9][0-9]*',row['group']):
        return
    title=row['title']
    if not title or len(title)>=180 or title!=title.strip() or not title.isprintable():
        return
    if row['topic']=='crypto':
        match=re.fullmatch(r'Will the price of (Bitcoin|Solana|Ethereum|XRP) be above \$'+_MONEY+
                           r' on ([A-Za-z]+) ([1-9]|[12][0-9]|3[01])\?',title)
        if match and match[2] in _MONTHS:
            try:
                date(2000,_MONTHS.index(match[2])+1,int(match[3]))
            except ValueError:
                return
            return match[1]
    if row['topic']=='stocks':
        match=re.fullmatch(r'Will (.+ \([A-Z][A-Z0-9.]{0,9}\)) hit \((?:HIGH|LOW)\) \$'+
                           _MONEY+r' in ([A-Za-z]+)\?',title)
        if match and match[2] in _MONTHS:
            return match[1]
    if row['topic']=='sports' and title.count(' vs. ')==1:
        match=re.fullmatch(r'([^:]+) vs\. ([^:]+): O/U [0-9]+(?:\.[0-9]+)?',title)
        if match and match[1]!=match[2] and all(s.strip()==s for s in match.groups()):
            return ' vs. '.join(sorted(match.groups()))


def subject_reach(items):
    """One row per window-first group, not per request, date or observed market pair."""
    groups=classified=0
    buckets={}
    for row in items:
        if not row['new_group']:
            continue
        groups+=1
        subject=_subject(row)
        if not subject:
            continue
        classified+=1
        key=(row['topic'],subject)
        bucket=buckets.setdefault(key,dict(topic=key[0],subject=subject,groups=[],priced=0))
        bucket['groups'].append(row['group'])
        bucket['priced']+=row['kind']!='never'
    order=sorted(buckets.values(),key=lambda v:(-len(v['groups']),v['topic'],v['subject']))
    return dict(groups=groups,classified=classified,buckets=order)


def attribute(records):
    seen=set()
    previous=0
    items={}
    pair_times={}
    group_times={}
    first_sources={}
    stages=Counter()
    states=Counter()
    counts=Counter()
    coverage=requested=0
    unknown=0
    for index,(r,written) in enumerate(records,1):
        s,st=r['survey'],r['stream']
        verify_publication(r,written)
        issued,at=epoch(s['started']),epoch(r['at'])
        require(isinstance(r['id'],str) and r['id'] and r['id'] not in seen and day(at)==s['day']
                and previous<issued<=at,'inconsistent_round_order')
        seen.add(r['id'])
        previous=written
        counts[s['day']]+=1
        states[st['state']]+=1
        coverage+=st['covered_seconds']
        requested+=st['requested_seconds']
        titles={g:title for g,_,title in s['new_events'] if isinstance(title,str)}
        require(type(r['first_groups']) is int and len(titles)==len(s['new_events'])==r['first_groups']
                and not titles.keys() & items.keys() and titles.keys()<={x[2] for x in r['checks']}
                and all(g and g!='unclassified' for g in titles),'invalid_group_receipt')
        for pair,group,topic,receipt in _verified(r):
            stage=receipt['stage']
            stages[stage]+=1
            step=0 if stage=='snapshot' else 1
            clock=pair_times.setdefault(pair,[None,None])
            if stage!='miss' and clock[step] is None:
                clock[step]=index
            if not group or group=='unclassified':
                unknown+=1
                continue
            times=group_times.setdefault(group,[None,None])
            if stage!='miss' and times[step] is None:
                times[step]=index
            item=items.setdefault(group,dict(group=group,title='',title_day=None,topic=topic,attempts=0,
                                   pairs=set(),snapshot=None,follow=None,miss=None,
                                   new_group=group in titles,first_day=s['day'],complete_follow=False))
            if item['topic']!=topic:
                item['topic']='mixed'
            item['attempts']+=1
            item['pairs'].add(pair)
            if not item['title']:
                item['title']=titles.get(group,'')[:180]
                if item['title']:
                    item['title_day']=s['day']
            if stage=='follow' and st['state']=='completed' and st['covered_seconds']>0:
                item['complete_follow']=True
            first_round=stage!='miss' and all(i is None or i==index for i in times)
            if not item[stage] or first_round:
                sample=dict(receipt,run=r['id'],index=index,at=r['at'],published=utc(written),
                            stream_state=st['state'],seconds=st['covered_seconds'])
                if not item[stage]:
                    item[stage]=sample
                if first_round:
                    first_sources.setdefault(group,{}).setdefault(receipt['first_request'],sample)
    for k,x in items.items():
        x['kind']=_kind(*group_times[k])
        x['pairs']=len(x['pairs'])
        x['witness']=x['miss'] if x['kind']=='never' else x['snapshot'] if x['kind']=='snapshot' else x['follow']
        x['first_priced_round']=None if x['kind']=='never' else x['witness']['index']
        if len(first_sources.get(k,{}))==2:
            x['other_source']=first_sources[k][not x['witness']['first_request']]
        del x['miss']
    new={g:group_times[g] for g,i in items.items() if i['new_group']}
    composite={g:v for g,v in group_times.items() if g.startswith('events:') and ',' in g}
    partial=sum(i['kind']=='only_follow' and not i['complete_follow'] for i in items.values())
    return dict(new=_totals(new),subjects=subject_reach(items.values()),
                composite=_totals(composite),incomplete_only=partial,
                rounds=len(seen),requests=sum(stages.values()),initial=stages['snapshot'],
                recovered=stages['follow'],unclassified=unknown,rounds_by_day=dict(counts),
                observed_seconds=round(coverage,3),requested_seconds=requested,states=dict(states),
                groups=_totals(group_times),pairs=_totals(pair_times),items=list(items.values()))


def _indices(db,records):
    """Presence only. Fetch no bodies or account state. Restrict reads to the selected IDs."""
    window={r['id'] for r,_ in records}
    recent=window.intersection(row[0] for row in db.execute(
        "SELECT key FROM objects WHERE kind='scout_round' ORDER BY updated DESC LIMIT 8"))
    def keys(kinds,ids):
        ids=sorted(ids)
        for pos in range(0,len(ids),200):
            chunk=ids[pos:pos+200]
            where='kind IN ('+','.join('?'*len(kinds))+') AND key IN ('+','.join('?'*len(chunk))+')'
            for table in ('objects','scout_cache'):
                yield from db.execute('SELECT kind,key FROM '+table+' WHERE '+where,(*kinds,*chunk))
    kept={(kind,k) for kind,k in keys(('run','run_markets'),window)}
    paired={rid for rid in window if ('run',rid) in kept and ('run_markets',rid) in kept}
    ticks={rid:{f'{rid}/{n}' for n in range(1,31)} for rid in recent&paired}
    found={k for _,k in keys(('discovery_tick',),set().union(*ticks.values()))}
    return paired,{rid for rid,needed in ticks.items() if needed<=found}


def _annotate(report,records,paired,available):
    """Never substitute a different sample for the original observation."""
    links={}
    first_indexed=first_priced=indexed_prices=0
    targets={i['group']:i for i in report['items']}
    for item in report['items']:
        item['inspect']=None
        for field in ('witness','snapshot','follow','other_source'):
            if item.get(field):
                item[field]['indexed']=item[field]['run'] in paired
        if item['kind']!='never':
            first_priced+=1
            first_indexed+=item['witness']['indexed']
    for r,_ in records:
        rid,st=r['id'],r['stream']
        if rid in paired:
            indexed_prices+=r['valid']
        if (rid not in available or st.get('state')!='completed' or st.get('ticks')!=30
                or st.get('requested_seconds')!=60 or st.get('interval_seconds')!=2
                or st.get('observation_only') is not False):
            continue
        for _,group,_,receipt in _verified(r):
            if (group not in targets or receipt['stage']!='follow'
                    or receipt['reason'] not in ('stale_book','asynchronous_books')):
                continue
            first=targets[group]['witness']
            same=all(first[k]==receipt[k] for k in ('a','b'))
            # Prefer the original direction, then the most recent eligible
            # record, breaking same-round ties in archived order.
            rank=(same,rid==first['run'],epoch(r['at']))
            if group not in links or rank>links[group][0]:
                links[group]=(rank,dict(receipt,group=group,run=rid,at=r['at'],same_direction=same))
    for group,(_,link) in links.items():
        targets[group]['inspect']=link
    report['retention']=dict(indexed_rounds=len(paired),indexed_prices=indexed_prices,
                             first_indexed=first_indexed,first_priced=first_priced,inspectable=len(links))


def history(store,through,days):
    try:
        end=date.fromisoformat(through)
        if days not in (1,4) or through!=end.isoformat():
            raise ValueError
        dates=[(end-timedelta(days=i)).isoformat() for i in reversed(range(days))]
    except (ValueError,TypeError,OverflowError):
        raise Blocked('invalid_price_period') from None
    from .survey import TAIPEI
    from datetime import datetime
    start=datetime.fromisoformat(dates[0]).replace(tzinfo=TAIPEI)
    bounds=(utc(start.timestamp()),utc((start+timedelta(days=days)).timestamp()))
    records=[]
    meta=dict(begin=dates[0],through=through,read_at=utc())
    try:
        with store.snapshot() as view,view.connect() as db:
            meta['read_at']=utc()
            rows=db.execute("""SELECT key,body,updated FROM objects WHERE kind='scout_round'
                    AND ((json_extract(body,'$.at')>=? AND json_extract(body,'$.at')<?)
                     OR json_extract(body,'$.survey.day') BETWEEN ? AND ?) ORDER BY updated,key""",
                    (*bounds,dates[0],through))
            for key,body,written in rows:
                r=json.loads(body)
                require(r['id']==key and r.get('survey',{}).get('day') in dates,'missing_survey')
                records.append((r,written))
            earlier=None
            prefix_error=None
            if records and days==4:
                from .leg_history import retained_identities
                try:
                    issued=epoch(records[0][0]['survey']['started'])
                    earlier=retained_identities(db,dates[0],start.timestamp(),issued)
                except (KeyError,IndexError,ValueError,TypeError,AttributeError,OverflowError,OSError):
                    prefix_error='invalid_retained_identity'
            # Earlier examples are display metadata only. Never join a later
            # market description into an earlier sample or change a group flag.
            paired,available=_indices(db,records)
            examples={}
            if records:
                for g,when,title in db.execute("""
                    SELECT json_extract(j.value,'$[0]'),json_extract(o.body,'$.survey.day'),
                           json_extract(j.value,'$[2]')
                    FROM objects o, json_each(o.body,'$.survey.new_events') j
                    WHERE o.kind='scout_round' AND o.updated<?
                      AND json_extract(o.body,'$.survey.day')<? AND j.type='array'
                    ORDER BY o.updated,o.key""",(start.timestamp(),dates[0])):
                    if isinstance(g,str) and isinstance(title,str) and title:
                        examples[g]=(when,title[:180])
        if not records:
            return dict(meta,state='empty')
        report=attribute(records)
        report['revision_receipts']=sum('revision_id' in r and 'published_at' in r for r,_ in records)
        if days == 4:
            from .leg_history import _validated_day
            try:
                if prefix_error:
                    raise Blocked(prefix_error)
                report['leg_history'] = _validated_day(records, through, earlier=earlier)
            except Blocked as exc:
                report['leg_history'] = dict(state='unknown', reason=str(exc))
        _annotate(report,records,paired,available)
        for item in report['items']:
            if not item['new_group'] and item['group'] in examples:
                item['title_day'],item['title']=examples[item['group']]
        return dict(meta,state='recorded',**report,first_start=records[0][0]['survey']['started'],
                    last_publication=utc(records[-1][1]),
                    missing_days=[d for d in dates if d not in report['rounds_by_day']])
    except (KeyError,TypeError,ValueError,AttributeError,IndexError,OverflowError,OSError) as exc:
        return dict(meta,state='unknown',reason=str(exc) if isinstance(exc,Blocked) else 'invalid_price_history')
