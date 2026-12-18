"""Keep lightweight discovery hints across page boundaries. Re-fetch before pricing."""
from collections import defaultdict, deque
from itertools import combinations
import json
import time

from .expanded import predicate
from .markets import tradable
from .rotation import history
from .util import dec, epoch


def init(store):
    with store.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS frontier (
            id TEXT PRIMARY KEY, topic TEXT, grp TEXT, level REAL, created REAL,
            opened REAL, expires REAL, bid REAL, ask REAL, seen REAL)""")


def enroll(store, rows, cfg, now=None):
    """Index scheduling data only. Never store a decision or price certificate here."""
    now = time.time() if now is None else now
    init(store)
    fresh, remove = [], []
    for m in rows:
        mid = str(m['id'])
        remove.append((mid,))
        try:
            p = predicate(m)
            if not p:
                continue
            tradable(m, now)
            if (dec(m.get('liquidityNum',m.get('liquidity',0))) < dec(cfg['min_liquidity'])
                    or dec(m.get('volume24hr',0)) < dec(cfg['min_volume_24h'])):
                continue
            text = m['question']+' '+' '.join(e.get('title','') for e in m.get('events',[]))
            if cfg['topics'] and not any(t.lower() in text.lower() for t in cfg['topics']):
                continue
            fresh.append((mid,p.topic,p.group,float(p.rank),
                          epoch(m['createdAt']) if p.start else 0,epoch(m['startDate']) if p.start else 0,
                          epoch(m['endDate']),float(m.get('bestBid') or 0),float(m.get('bestAsk') or 1),now))
        except (ValueError,KeyError,TypeError,OverflowError):
            continue
    with store.connect() as db:
        db.executemany('DELETE FROM frontier WHERE id=?',remove)
        db.execute('DELETE FROM frontier WHERE expires<=? OR seen<?',(now,now-86400))
        db.executemany('INSERT OR REPLACE INTO frontier VALUES(?,?,?,?,?,?,?,?,?,?)',fresh)
    return len(fresh)


def refresh_ids(store,cfg,rows,limit):
    """Rotate among topics and events, then prefer the closest indicative prices."""
    now=time.time()
    if not store.get('rotation','frontier-v1'):
        with store.connect() as db:
            rows=[json.loads(r[0]) for r in db.execute('SELECT body FROM discovery_pool')]
        store.put('rotation','frontier-v1',enroll(store,rows,cfg,now) or True)
    else:
        enroll(store,rows,cfg,now)
    past=history(store)
    with store.connect() as db:
        groups=defaultdict(list)
        for r in db.execute('SELECT * FROM frontier WHERE expires>? ORDER BY grp,level DESC,id',(now,)):
            groups[r['grp']].append(r)
    by_topic=defaultdict(list)
    count,remaining=0,0
    for group in groups.values():
        candidates=[]
        for a,b in combinations(group,2):
            if a['level']==b['level'] or a['created']<b['created'] or a['opened']<b['opened']:
                continue
            count+=1
            key=tuple(sorted((a['id'],b['id'])))
            if key in past:
                continue
            remaining+=1
            candidates.append((1-a['bid']+b['ask'],a['id'],b['id']))
        if candidates:
            candidates.sort()
            by_topic[group[0]['topic']].append(deque(candidates))
    # Rotate even failed/missing explicit refreshes, which are never counted as quotes.
    turn=store.get('rotation','frontier_turn',0)
    store.put('rotation','frontier_turn',turn+1)
    for k,v in by_topic.items():
        queue=deque(sorted(v,key=lambda pairs:pairs[0]))
        queue.rotate(-turn)
        by_topic[k]=queue
    ids=set()
    while by_topic and len(ids)+1<limit:
        for topic in list(by_topic):
            queue=by_topic[topic]
            pairs=queue.popleft()
            _,a,b=pairs.popleft()
            if len(ids.union((a,b)))<=limit:
                ids.update((a,b))
            if pairs:
                queue.append(pairs)
            if not queue:
                del by_topic[topic]
    return sorted(ids),{'indexed_predicate_groups':len(groups),'possible_directions':count,
                        'unrequested_at_start':remaining,'refresh_ids':len(ids)}
