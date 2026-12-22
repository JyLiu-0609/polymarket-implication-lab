"""Rotate public event directories independently of market liquidity order."""
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
import json
import time

from .expanded import predicate,registry
from .markets import rule_hash, tradable, GAMMA
from .util import Blocked, dec, epoch, utc

TAGS=('stocks','commodities','economy','science','ai','inflation','fed','geopolitics',
      'movies','tech','politics','weather','music','finance','world')


def event_ids(family):
    return set(family[7:].split(',')) if family.startswith('events:') else set()


def quoted_events(store):
    with store.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='quoted_groups'").fetchone():
            return set()
        return {eid for row in db.execute('SELECT family FROM quoted_groups') for eid in event_ids(row[0])}


def leads(events,quoted,cfg,now):
    """Only select IDs. Require canonical fresh /markets data for all decisions."""
    groups={}
    for e in events:
        eid=str(e.get('id') or '')
        if not eid or eid in quoted or e.get('closed'):
            continue
        buckets=defaultdict(list)
        generic=[]
        for m in e.get('markets') or []:
            try:
                if m.get('sportsMarketType'):
                    continue
                tradable(m,now)
                if dec(m.get('liquidityNum') or 0)<dec(cfg['min_liquidity']):
                    continue
                p=predicate(m)
                if p:
                    buckets[p.group].append((p.rank,str(m['id'])))
                else:
                    generic.append(str(m['id']))
            except (ValueError,KeyError,TypeError):
                continue
        pairs=[]
        for items in buckets.values():
            seq=sorted(items,reverse=True)
            pairs.extend((a,b) for (x,a),(y,b) in zip(seq,seq[1:]) if x>y)
        if pairs or len(generic)>1:
            groups[eid]=(bool(pairs),pairs[:4] or list(zip(generic,generic[1:]))[:2])
    return groups


def standalone(events,skip,cfg,now):
    """Include subjects without a ladder. The canonical endpoint supplies all rules."""
    from .bridge_index import domain
    from .breadth import eligible
    result=[]
    for event in events:
        eid=str(event.get('id') or '')
        if not eid or eid in skip or event.get('closed'):
            continue
        for m in event.get('markets') or []:
            try:
                tradable(m,now)
                if cfg.get('comparison_events'):
                    if not eligible(dict(m,events=[{'id':eid}]),cfg,now):
                        continue
                elif not domain(m) or dec(m.get('liquidityNum') or 0)<dec(cfg['min_liquidity']):
                    continue
                if m.get('id'):
                    result.append(str(m['id']))
                    break
            except (ValueError,KeyError,TypeError):
                continue
        if len(result)>=6:
            break
    return result


def archived_film_ids(store,cfg,quoted,now,limit=16):
    """Revisit unquoted films after pool eviction. Only emit IDs for a new Gamma lookup."""
    from .thresholds import film_event, observation
    cursor=store.get('rotation','film_archive',{})
    if limit<2 or now-cursor.get('at',0)<3600:
        return []
    groups=defaultdict(dict)
    with store.connect() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='discovery_rules'").fetchone():
            return []
        for h,body in db.execute("""SELECT r.hash,r.body FROM discovery_rules r
                JOIN discovery_seen s ON s.rule_hash=r.hash AND s.id=json_extract(r.body,'$.id')
                WHERE r.body LIKE '%Tomatometer%'"""):
            m=json.loads(body)
            eid=film_event(m)
            if not eid or eid in quoted or m.get('version') not in cfg['versions'] or rule_hash(m)!=h:
                continue
            spec=observation(m)
            if not spec or not spec[0].startswith('Tomatometer:'):
                continue
            try:
                tradable(m,now)
                if (dec(m.get('liquidityNum',0))<dec(cfg['min_liquidity'])
                        or dec(m.get('volume24hr',0))<dec(cfg['min_volume_24h'])):
                    continue
            except Blocked:
                continue
            text=m['question']+' '+(m['events'][0].get('title') or '')
            if cfg['topics'] and not any(t.lower() in text.lower() for t in cfg['topics']):
                continue
            groups[eid,spec[0],m['version']][spec[1]]=str(m['id'])
    # Give each film a pair before spending spare slots on additional thresholds.
    films=deque(deque(levels[k] for k in sorted(levels,reverse=True))
                for _,levels in sorted(groups.items()) if len(levels)>1)
    turn=cursor.get('turn',0)
    films.rotate(-turn)
    selected=list(films)[:limit//2]
    ids=[q.popleft() for q in selected for _ in range(2)]
    while len(ids)<limit and any(selected):
        for q in selected:
            if q and len(ids)<limit:
                ids.append(q.popleft())
    store.put('rotation','film_archive',dict(at=now,turn=turn+len(selected)))
    return ids


def discover_events(http,store,cfg):
    tags=cfg.get('event_tags',TAGS)
    if cfg.get('comparison_events') and cfg.get('cross_discovery') and 'event_tags' not in cfg:
        from .breadth import TAGS as more
        tags=tuple(dict.fromkeys(TAGS+more))
    if not tags:
        return [],{}
    turn=store.get('rotation','sector_turn',0)
    count=min(2,len(tags))
    selected=[tags[(turn+i)%len(tags)] for i in range(count)]
    store.put('rotation','sector_turn',(turn+count)%len(tags))
    quoted=quoted_events(store)
    ids=[]
    # A newly reviewed template should not have to wait for a complete
    # catalog sweep. These IDs only schedule a fresh canonical lookup.
    now=time.time()
    from .scopes import refresh_ids
    scopes=refresh_ids(store,now) if cfg.get('cross_discovery') else []
    ids.extend(scopes)
    templates=[]
    for spec in registry().values():
        probe=spec.get('probe')
        if not probe or probe['event'] in quoted or epoch(probe['expires'])<=now:
            continue
        if now-store.get('template_probe',spec['signature'],0)<3600:
            continue
        templates.append(probe['event'])
        ids.extend(probe['ids'])
        store.put('template_probe',spec['signature'],now)
        if len(ids)>=24:
            break
    # Include promising earlier Codex nominations even after catalog eviction.
    for v in store.all('codex_attempt',80):
        if len(ids)>=40:
            break
        if v.get('kind')=='bridge_review':
            if v.get('verdict')=='supported' or v.get('state')=='proven':
                ids.extend([v['a'],v['b']])
        elif v.get('verdict')=='supported' and event_ids(v.get('family',''))-quoted:
            ids.extend([v['a'],v['b']])
    films=archived_film_ids(store,cfg,quoted,now) if cfg.get('cross_discovery') else []
    ids.extend(films)
    def page(tag):
        params=dict(tag_slug=tag,active='true',closed='false',limit=20,order='liquidity',ascending='false')
        cursor=store.get('sector_cursor',tag,{}).get('cursor')
        if cursor:
            params['after_cursor']=cursor
        try:
            result=http.get(GAMMA+'/events/keyset',params)
            events=result.get('events') if isinstance(result,dict) else None
            if not isinstance(events,list):
                raise Blocked('invalid_event_page')
            nxt=result.get('next_cursor')
            if nxt and cursor==nxt:
                raise Blocked('stuck_event_cursor')
            choices=leads(events,quoted,cfg,time.time())
            store.put('sector_cursor',tag,dict(cursor=nxt,at=utc()))
            singles=standalone(events,quoted|set(choices),cfg,now) if cfg.get('cross_discovery') else []
            return choices,dict(events=len(events),unquoted_ladders=len(choices),more=bool(nxt),
                                standalone_ids=singles)
        except Blocked as e:
            if cursor and ('HTTP 422' in str(e) or 'HTTP 400' in str(e) or str(e)=='stuck_event_cursor'):
                store.put('sector_cursor',tag,dict(cursor=None,reason='invalid_cursor'))
            return {},dict(error=str(e)[:140])
    with ThreadPoolExecutor(max_workers=count) as pool:
        results=dict(zip(selected,pool.map(page,selected)))
    # One pair per event before additional lines. Rotate both subjects.
    groups={}
    for _,stats in results.values():
        ids.extend(stats.get('standalone_ids',[]))
    for priority in (True,False):
        for tag,(items,_) in results.items():
            for eid,(strict,choices) in items.items():
                if strict==priority:
                    groups.setdefault(eid,deque(choices))
    ids=list(dict.fromkeys(ids))
    while groups and len(ids)<=98:
        for eid in list(groups):
            a,b=groups[eid].popleft()
            for mid in (a,b):
                if mid not in ids:
                    ids.append(mid)
            if not groups[eid]:
                del groups[eid]
            if len(ids)>98:
                break
    return ids,dict(tags={k:stats for k,(_,stats) in results.items()},requested=len(ids),
                    template_events=templates,scope_refresh_ids=scopes,film_refresh_ids=films)
