"""Unordered pair history for breadth, separate from directional, versioned proofs."""
from collections import defaultdict, deque
import json
import time
import zlib
from .util import Blocked, dec, epoch, digest
from .ledger import append


def identity(c):
    return tuple(sorted((str(c['a']), str(c['b']))))


def history(store):
    with store.connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS quoted_pairs(
            lo TEXT, hi TEXT, first_run TEXT, last_at REAL, PRIMARY KEY(lo,hi))''')
        db.execute('''CREATE TABLE IF NOT EXISTS quoted_groups(
            family TEXT PRIMARY KEY, first_run TEXT)''')
        if not db.execute("SELECT 1 FROM objects WHERE kind='rotation' AND key='backfilled_groups'").fetchone():
            # Preserve earlier work, even if a prior direction was later withdrawn.
            for row in db.execute("""SELECT body,updated FROM objects WHERE kind='run'
                    UNION ALL SELECT body,updated FROM scout_cache WHERE kind='run' ORDER BY updated"""):
                r=json.loads(zlib.decompress(row[0]) if isinstance(row[0],bytes) else row[0])
                for c in r.get('candidates',[]):
                    if (c['a']==c['b'] or c.get('review',{}).get('status')!='proven'
                        or c.get('status')=='deferred_by_book_budget'
                        or str(c.get('quote_error','')).startswith('metadata_revalidation:')):
                        continue
                    group=c.get('family')
                    if group and group!='unclassified':
                        db.execute('INSERT OR IGNORE INTO quoted_groups VALUES(?,?)',(group,r['id']))
                    db.execute('''INSERT INTO quoted_pairs VALUES(?,?,?,?)
                        ON CONFLICT(lo,hi) DO UPDATE SET last_at=max(last_at,excluded.last_at)''',
                        (*identity(c),r['id'],epoch(r['finished_at'])))
            db.execute("INSERT OR IGNORE INTO objects VALUES('rotation','backfilled_groups','true',?)",(time.time(),))
        return {(lo,hi):at for lo,hi,at in db.execute('SELECT lo,hi,last_at FROM quoted_pairs')}


def mark_requested(store, batch, run):
    """Called only on reaching the book request, never at catalog/review time."""
    with store.connect() as db:
        for c in batch:
            if c['a']==c['b']:
                continue
            key=identity(c)
            group=c.get('family')
            receipt=digest([run,key])
            prior=db.execute("SELECT body FROM objects WHERE kind='request_receipt' AND key=?",(receipt,)).fetchone()
            if prior:
                c.update(first_quote=False,first_group=False,repeat_of=receipt)
                continue
            if group and group!='unclassified':
                c['first_group']=bool(db.execute('INSERT OR IGNORE INTO quoted_groups VALUES(?,?)',
                                                  (group,run)).rowcount)
            cur=db.execute('INSERT OR IGNORE INTO quoted_pairs VALUES(?,?,?,?)',(*key,run,time.time()))
            c['first_quote']=bool(cur.rowcount)
            if not c['first_quote']:
                db.execute('UPDATE quoted_pairs SET last_at=? WHERE lo=? AND hi=?',(time.time(),*key))
            append(db,'request_receipt',receipt,dict(run=run,pair=list(key),family=group,at=time.time(),
                 first_quote=c['first_quote'],first_group=bool(c.get('first_group')),candidate=c.get('id'),
                 review_id=c.get('review',{}).get('certificate_id')))
            if c.get('queue_key'):
                db.execute('INSERT OR REPLACE INTO objects VALUES(?,?,?,?)',
                    ('discovery_quote',c['queue_key'],json.dumps({'at':time.time(),'run':run,'stage':'requested'}),time.time()))


def hint(c, markets):
    # A way to order requests only. Indicative prices never reach the calculator.
    a,b=markets[c['a']],markets[c['b']]
    try:
        x,y=1-dec(a.get('bestBid')),dec(b.get('bestAsk'))
        if not (0<x<1 and 0<y<1):
            return 2,0
        return 0,x+y
    except Blocked:
        return 2,0


def plan(candidates, controls, markets, cfg, past, now, prior_groups=()):
    cap=cfg['max_book_pairs']
    seen=set()
    groups=[defaultdict(deque),defaultdict(deque)]
    def priority(c):
        last=past.get(identity(c),0)
        return (last,c.get('family') in prior_groups,hint(c,markets))
    for c in sorted(candidates,key=priority):
        key=identity(c)
        if key in seen:
            continue
        old=key in past
        if old and now-past[key] < cfg.get('revisit_seconds',600):
            continue
        seen.add(key)
        groups[int(old)][c.get('family','other')].append(c)
    out=[]
    for index,buckets in enumerate(groups):
        # Repeats cannot take any fresh slot. Do not fill an idle scan with repeats.
        available=min(cap-len(out),cfg.get('revisit_limit',12) if index else cap)
        if index and available>=3:
            # One third of *spare* revisits target the lowest indicative costs.
            # Only use recent catalog hints. Preserve at least two thirds for
            # age-based rotation, including markets with no indicative data.
            cheapest=[]
            for fam,bucket in buckets.items():
                ranked=[]
                for c in bucket:
                    missing,cost=hint(c,markets)
                    if missing:
                        continue
                    try:
                        ages=[now-epoch(markets[c[k]].get('_fetched_at')) for k in 'ab']
                    except Blocked:
                        continue
                    if min(ages)>=0 and max(ages)<=cfg['catalog_ttl_seconds']:
                        ranked.append((cost,past[identity(c)],identity(c),c))
                if ranked:
                    cheapest.append(min(ranked))
            for cost,_,_,c in sorted(cheapest)[:available//3]:
                fam=c.get('family','other')
                buckets[fam].remove(c)
                if not buckets[fam]:
                    del buckets[fam]
                c['revisit_hint_cost']=str(cost)
                out.append(c)
                available-=1
                # Give other families a turn before another threshold here.
                if fam in buckets:
                    buckets[fam]=buckets.pop(fam)
        while buckets and available:
            for fam in list(buckets):
                out.append(buckets[fam].popleft())
                available-=1
                if not buckets[fam]:
                    del buckets[fam]
                if not available:
                    break
    return out+controls[:min(cap-len(out),cfg.get('control_quote_limit',2))]
