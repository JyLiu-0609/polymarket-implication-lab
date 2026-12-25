"""Bounded metadata-only catalog. This database is separate from the collector."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time
import zlib

from .coverage import events, sector
from .markets import GAMMA, RULE_FIELDS, eligibility
from .util import Blocked, utc

FILE='market-catalog.sqlite3'
MAX_ROWS=40000
MAX_BYTES=64*1024*1024
RULE_LIMIT=64*1024
QUERY={'closed':'false','limit':100,'order':'id','ascending':'true'}
SCHEMA="""
CREATE TABLE IF NOT EXISTS markets (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, ids TEXT NOT NULL, category TEXT NOT NULL,
 status TEXT NOT NULL, source TEXT NOT NULL, seen REAL NOT NULL, generation INTEGER,
 body BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS markets_category ON markets(category,status,id);
CREATE TABLE IF NOT EXISTS checkpoint (key TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS nominations (
 key TEXT PRIMARY KEY, sector TEXT NOT NULL, status TEXT NOT NULL, at REAL NOT NULL,
 body TEXT NOT NULL);
"""
FIELDS=set(RULE_FIELDS)|{'active','closed','archived','tradingEligible','acceptingOrders',
    'liquidityNum','liquidity','volume24hr','sportsMarketType','gameStartTime','line','groupItemTitle',
    'bestBid','bestAsk','_fetched_at','_source','slug','updatedAt','events'}


@contextmanager
def connection(path, readonly=False):
    path=Path(path)
    if readonly and not path.is_file():
        raise Blocked('market_index_not_ready')
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro' if readonly else path,
                       uri=readonly,timeout=3)
    db.row_factory=sqlite3.Row
    try:
        with db:
            if readonly:
                db.execute('BEGIN')
            else:
                db.execute('PRAGMA journal_mode=WAL')
                db.executescript(SCHEMA)
            yield db
    finally:
        db.close()


def get(db, key, default=None):
    row=db.execute('SELECT body FROM checkpoint WHERE key=?',(key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, key, data):
    db.execute('INSERT OR REPLACE INTO checkpoint VALUES(?,?)',(key,json.dumps(data)))


def market_body(raw):
    item={k:v for k,v in raw.items() if k in FIELDS}
    item['events']=[{k:e[k] for k in ('id','title','slug') if k in e}
                    for e in item.get('events') or [] if isinstance(e,dict)]
    return item


def entries(rows, cfg, checked_at, default_seen, source, generation=None):
    for raw in rows:
        if not isinstance(raw,dict) or not raw.get('id'):
            raise Blocked('market_catalog_item_missing_id')
        body=dict(raw)
        body['_orbit_full_source']=True
        seen=default_seen
        body.setdefault('_fetched_at',utc(seen))
        body.setdefault('_source',GAMMA+'/markets/keyset' if source=='gamma_keyset' else 'collector_pool')
        status='eligible'
        if len(json.dumps(body).encode())>RULE_LIMIT:
            body=market_body(body)
            body['_orbit_full_source']=False
            body.pop('description',None)
            for key in ('additionalContext','clarifications','umaResolutionStatuses'):
                body.pop(key,None)
            status='rule_record_too_large'
        else:
            try:
                eligibility(body,checked_at,cfg)
            except Blocked as error:
                status=str(error)
        packed=zlib.compress(json.dumps(body,ensure_ascii=False).encode(),3)
        if len(packed)>RULE_LIMIT:
            raise Blocked('market_catalog_item_too_large')
        yield (str(body['id']),body.get('question') or '', ' '.join(sorted(events(body))),
               sector(body),status,source,seen,generation,packed)


def save(db, rows, cfg, now, seen, source, generation=None):
    db.executemany("""INSERT INTO markets VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
        title=excluded.title,ids=excluded.ids,category=excluded.category,status=excluded.status,
        source=excluded.source,seen=excluded.seen,body=excluded.body,
        generation=coalesce(excluded.generation,markets.generation)
        WHERE excluded.seen>=markets.seen""",entries(rows,cfg,now,seen,source,generation))


def trim(db):
    count,size=db.execute('SELECT count(*),coalesce(sum(length(body)+length(title)+length(ids)+128),0) FROM markets').fetchone()
    overflow=count-MAX_ROWS
    if overflow>0 or size>MAX_BYTES:
        rows=db.execute('SELECT id,length(body)+length(title)+length(ids)+128 FROM markets ORDER BY seen,id')
        remove=[]
        for key,cost in rows:
            if len(remove)>=overflow and size<=MAX_BYTES:
                break
            remove.append((key,))
            size-=cost
        db.executemany('DELETE FROM markets WHERE id=?',remove)
        return len(remove)
    return 0


def sync(db, view, cfg, now=None):
    now=time.time() if now is None else now
    with view.connect() as source:
        rows=source.execute('SELECT body,seen FROM discovery_pool ORDER BY seen,id')
        count=0
        for body,seen in rows:
            save(db,(json.loads(body),),cfg,now,seen,'collector_pool')
            count+=1
    put(db,'sync',dict(as_of=utc(now),rows=count,evicted=trim(db)))
    return count


def refresh_page(db, http, cfg, now=None, *, restart=False):
    """Commit each validated page and its cursor together; callers bound page count."""
    old=get(db,'gamma',{})
    cursor=None if restart else old.get('next_cursor')
    generation=(old.get('generation',0)+1 if not cursor else old['generation'])
    cycle_pages=0 if not cursor else old['cycle_pages']
    query={**QUERY}
    if cursor:
        query['after_cursor']=cursor
    response=http.get(GAMMA+'/markets/keyset',query)
    now=time.time() if now is None else now
    if not isinstance(response,dict) or not isinstance(response.get('markets'),list):
        raise Blocked('invalid_catalog_envelope')
    if len(response['markets'])>QUERY['limit']:
        raise Blocked('catalog_page_exceeds_limit')
    nxt=response.get('next_cursor')
    if nxt is not None and (not isinstance(nxt,str) or len(nxt)>4096):
        raise Blocked('invalid_catalog_cursor')
    if nxt and (cursor==nxt or not response['markets']):
        raise Blocked('catalog_cursor_did_not_advance')
    if len({str(row.get('id')) for row in response['markets'] if isinstance(row,dict)})!=len(response['markets']):
        raise Blocked('duplicate_id_within_catalog_page')
    if nxt and nxt in ([] if not cursor else old.get('cursor_trace',[])):
        raise Blocked('catalog_cursor_cycle')
    save(db,response['markets'],cfg,now,now,'gamma_keyset',generation)
    trace=[] if not cursor else old.get('cursor_trace',[])
    evicted=trim(db)
    marked=db.execute('SELECT count(*) FROM markets WHERE generation=?',(generation,)).fetchone()[0]
    state=dict(as_of=utc(now),generation=generation,cycle_pages=cycle_pages+1,
               next_cursor=nxt,cursor_trace=([*trace,nxt][-64:] if nxt else []),
               exhausted=not nxt,rows=len(response['markets']),retained_this_cycle=marked,
               evicted_this_cycle=(0 if not cursor else old.get('evicted_this_cycle',0))+evicted)
    put(db,'gamma',state)
    return {k:v for k,v in state.items() if k not in ('next_cursor','cursor_trace')}


def unpack(row):
    return json.loads(zlib.decompress(row['body']))
