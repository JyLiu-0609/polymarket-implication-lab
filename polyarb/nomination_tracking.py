"""Compare immutable offline nominations with one read-only collector snapshot."""
import json
import math
import time

from .market_catalog import get
from .markets import rule_hash
from .util import Blocked, digest, epoch, utc


def timestamp(value):
    if isinstance(value, bool):
        return None
    try:
        value = epoch(value)
        return value if 0 < value < 1e11 else None
    except (Blocked, ValueError, OverflowError, TypeError):
        return None


def batch(db):
    """The checkpoint describes placements, not all rows with the same timestamp."""
    report = get(db, 'verified_frontier')
    if not isinstance(report, dict):
        raise Blocked('nomination_batch_unavailable')
    placements = report.get('placements')
    size = report.get('persisted_event_families')
    at = timestamp(report.get('at'))
    if (not isinstance(placements, dict) or type(size) is not int
            or size != len(placements) or not at or not report.get('source_run')):
        raise Blocked('nomination_batch_inconsistent')
    keys, evidence = {}, {}
    for row in db.execute("SELECT * FROM nominations WHERE json_extract(body,'$.as_of')=?",
                          (report['at'],)):
        item = json.loads(row['body'])
        candidate = item['candidate']
        family = candidate.get('family')
        if family not in placements:
            continue
        p = placements[family]
        if (not isinstance(p, dict) or family in keys
                or any(candidate.get(k) != p.get(k) for k in ('a','b'))
                or ('retrieval' in p and candidate.get('retrieval') != p['retrieval'])
                or p.get('sector') != row['sector'] or p.get('status') != row['status']
                or item['review'].get('status') != row['status']
                or not timestamp(row['at']) or abs(timestamp(row['at']) - at) > 1e-6):
            raise Blocked('nomination_batch_inconsistent')
        keys[family] = row['key']
        # Group labels and observed times may change without changing a rule ID.
        evidence[family] = digest(item)
    if keys.keys() != placements.keys():
        raise Blocked('nomination_batch_incomplete')
    return dict(size=size, at=report['at'], source_run=report['source_run'],
                version=digest([report, keys, evidence])), list(keys.values())


def leg(db, tables, market, version, archived, as_of, now, ttl):
    mid = market['id']
    frozen = timestamp(archived)
    valid = frozen and as_of and frozen <= as_of <= now
    info = dict(id=mid, archive_at=utc(frozen) if valid else None,
                archive_age=as_of-frozen if valid else None,
                pool_at=None, pool_age=None, clock='unknown',
                presence='unknown', version='unknown')
    if not {'discovery_pool', 'discovery_seen'} <= tables:
        return info
    pool = db.execute('SELECT body,seen FROM discovery_pool WHERE id=?', (mid,)).fetchone()
    seen = db.execute('SELECT rule_hash FROM discovery_seen WHERE id=?', (mid,)).fetchone()
    if not pool:
        info['presence'] = 'seen_only' if seen else 'not_indexed'
        return info
    info['presence'] = 'retained'
    observed = timestamp(pool['seen'])
    if observed and observed <= now:
        info.update(pool_at=utc(observed), pool_age=now-observed)
        if ttl is not None:
            info['clock'] = 'fresh' if info['pool_age'] <= ttl else 'stale'
    try:
        body = json.loads(pool['body'])
        if seen and body['id'] == mid and rule_hash(body) == seen[0]:
            info['version'] = 'match' if seen[0] == version else 'changed'
    except (KeyError, ValueError, TypeError, AttributeError):
        pass  # The row is present, but the version cannot be established.
    return info


def summarize(legs):
    count = sum(x['presence'] == 'retained' for x in legs)
    if any(x['presence'] == 'unknown' for x in legs):
        return 'unknown'
    if count < 2:
        return 'partial' if count else 'absent'
    if any(x['version'] == 'changed' for x in legs):
        return 'changed'
    if any(x['version'] != 'match' or x['clock'] == 'unknown' for x in legs):
        return 'unknown'
    return 'fresh' if all(x['clock'] == 'fresh' for x in legs) else 'stale'


def compare(observer, now=None):
    """Use the caller's existing transaction. Never open a separate live database."""
    if observer is None:
        return lambda key, item: None
    now = time.time() if now is None else now
    latest = observer.get('latest','run') or {}
    run = observer.get('run',latest['id']) if latest.get('id') else None
    if not run or run.get('id') != latest.get('id') or run.get('mode') != 'LIVE_PUBLIC_DATA_PAPER_ONLY':
        run = {}
    ttl = (run.get('config') or {}).get('catalog_ttl_seconds')
    if type(ttl) not in (int,float) or not 0 < ttl < math.inf:
        ttl = None
    with observer.connect() as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}

    def read(key, item):
        result = dict(state='invalid', legs=[], run=run.get('id'), ttl=ttl,
                      checked_at=utc(now), queue=None, pair_recorded=None)
        candidate = item['candidate']
        ids = [candidate.get(k) for k in ('a','b')]
        markets = item['markets']
        if (not all(isinstance(i,str) and i for i in ids) or ids[0] == ids[1]
                or ids != [m.get('id') for m in markets]):
            return result
        versions = [rule_hash(m) for m in markets]
        original = digest(ids + versions)
        if key != original and key != digest([original, item]):
            return result
        times = item.get('catalog_observed_at')
        if not isinstance(times,list) or len(times) != 2:
            times = [None,None]
        with observer.connect() as db:
            legs = [leg(db,tables,m,v,t,timestamp(item.get('as_of')),now,ttl)
                    for m,v,t in zip(markets,versions,times)]
            result.update(state=summarize(legs), legs=legs)
            if 'discovery_queue' in tables:
                queued = db.execute('SELECT status FROM discovery_queue WHERE key=? AND a=? AND b=?',
                                    (original,*ids)).fetchone()
                result['queue'] = queued[0] if queued else 'absent'
            if 'quoted_pairs' in tables:
                result['pair_recorded'] = db.execute(
                    'SELECT 1 FROM quoted_pairs WHERE lo=? AND hi=?',sorted(ids)).fetchone() is not None
        return result
    return read
