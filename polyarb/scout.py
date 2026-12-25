"""Local public-market worker. No scheduler, sign-in, or open browser required."""
from collections import Counter
import re
import shutil
import threading
import time
import zlib

from .store import Store
from .util import Blocked, dumps, utc


class RollingStore(Store):
    """Only this writer can create disposable cache entries. Never age out CLI evidence."""
    def begin(self, run):
        self.run = run

    def event(self, run, stage, value):
        # Bound per-request telemetry with the same retention as the scan.
        super().event(self.run if run=='connection' else run, stage, value)

    def put(self, kind, key, value):
        if kind not in ('market', 'book', 'run', 'initial_run', 'run_markets', 'discovery_tick'):
            return super().put(kind, key, value)
        with self.connect() as db:
            self.cache_in(db,kind,key,value)
        return key

    def cache_in(self,db,kind,key,value):
        data = zlib.compress(dumps(value).encode(), 3)
        db.execute('INSERT OR REPLACE INTO scout_cache VALUES(?,?,?,?,?)',
                   (kind, key, self.run, data, time.time()))

    def finish(self, result, keep=8):
        run = result['id']
        stream = result.get('stream_observation', {})
        # Keep the original inputs for all plans and all positive observations.
        # Updating an old mark alone does not pin a new stream forever.
        retain = bool(result['positive_snapshot_quotes'] or stream.get('positive_pairs')
                      or result['trades_this_run'] or any(e['stage']=='planned' for e in self.timeline(run)))
        coverage = result['coverage']
        summary = dict(id=run, at=result['finished_at'], first=coverage['first_quotes'],
                       repeat=coverage['repeat_quotes'], new=result['discovery']['catalog']['new_market_ids'],
                       groups=coverage['quoted_groups'], first_groups=coverage['first_groups'],
                       blocked=dict(Counter(c['quote_error'] for c in result['candidates']
                                           if 'first_quote' in c and c.get('quote_error'))),
                       checks=[[c['a'], c['b'], c['family'], c['first_quote'], c['status']]
                               for c in result['candidates'] if 'first_quote' in c],
                       valid=result['valid_quotes'], positive=result['positive_snapshot_quotes'],
                       trades=len(result['trades_this_run']), stream=stream, retained=retain)
        from .survey import record
        summary['survey']=record(self,result)
        from .ledger import publish, append
        # Deterministic first negative per reason per survey day, plus pinned cohorts.
        strata = sorted({c.get('quote_error') or c['status'] for c in result['candidates']
                         if 'first_quote' in c and c['status']!='positive_conditional_quote'})
        keys = [summary['survey']['day']+'/'+reason for reason in strata]
        fresh = [k for k in keys if not self.get('negative_sample',k)]
        retain = bool(retain or fresh or result.get('config',{}).get('retain_cohort'))
        summary.update(retained=retain,negative_samples=fresh)
        publish(self,result,summary)
        with self.connect() as db:
            if not retain:
                db.execute('INSERT OR IGNORE INTO scout_disposable VALUES(?,?)', (run, time.time()))
            expired = db.execute('SELECT run FROM scout_disposable ORDER BY at DESC LIMIT -1 OFFSET ?',
                                 (keep,)).fetchall()
            for (rid,) in expired:
                if not re.fullmatch('live-[0-9a-f]{12}', rid):
                    continue
                path = self.directory/'discovery_stream'/'rolling'/rid
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                refs=[list(x) for x in db.execute('SELECT kind,key FROM scout_cache WHERE run=?',(rid,))]
                append(db,'eviction',rid,dict(run=rid,at=utc(),removed=refs))
                db.execute('DELETE FROM scout_cache WHERE run=?', (rid,))
                db.execute('DELETE FROM events WHERE run=?', (rid,))
                db.execute('DELETE FROM scout_disposable WHERE run=?', (rid,))
        return summary


class Scout:
    def __init__(self, live, cfg, default=False):
        self.store = RollingStore(live.directory)
        self.cfg = dict(cfg, background=True, model_call_limit=0, book_transport='rest',
                        cross_discovery=cfg.get('cross_discovery', True),
                        comparison_events=cfg.get('comparison_events',1200),
                        event_search=cfg.get('event_search', True),
                        max_markets=cfg['max_markets'], control_quote_limit=0,
                        discovery_stream_seconds=cfg.get('discovery_stream_seconds', 60))
        self.lock = threading.RLock()
        self.advisor = None
        self.wake = threading.Event()
        self.closed = False
        self.stats = Counter()
        self.info = {'stage': 'idle', 'rounds': 0, 'error': None}
        initial = self.store.get('control', 'watch', None)
        self.enabled = False
        if initial is not None:
            self.validate(initial)
            self.enabled = initial
        elif default:
            self.set_enabled(default, source='startup')
        self.thread = threading.Thread(target=self.loop, name='market-discovery', daemon=True)

    def validate(self, value):
        if type(value) is not bool:
            raise Blocked('expected_boolean')
        if value and self.cfg['catalog_mode'] != 'sweep':
            raise Blocked('watch_requires_sweep')

    def set_enabled(self, value, *, source='local'):
        self.validate(value)
        if source not in ('local','startup','local_api','dashboard'):
            raise Blocked('invalid_watch_source')
        with self.lock, self.store.connect() as db:
            # Persist a transition and its provenance together. A restart or a
            # repeated request must not move the time of the last switch.
            db.execute('BEGIN IMMEDIATE')
            old = db.execute("SELECT body FROM objects WHERE kind='control' AND key='watch'").fetchone()
            if not old or old[0] != dumps(value):
                now = time.time()
                db.execute("INSERT OR REPLACE INTO objects VALUES('control','watch',?,?)",(dumps(value),now))
                db.execute("INSERT INTO events(run,stage,at,body) VALUES('watch','switch',?,?)",
                           (now,dumps(dict(enabled=value,source=source))))
            db.commit()
            self.enabled = value
            self.wake.set()

    def snapshot(self):
        with self.lock:
            return {**self.info, 'enabled': self.enabled, 'totals': dict(self.stats),
                    'pausing': not self.enabled and self.info['stage'] in ('scan', 'stream')}

    def update(self, **changes):
        with self.lock:
            self.info.update(changes)

    def close(self):
        self.closed = True
        self.wake.set()

    def request_advice(self):
        from .intake import run_one, daily_cap
        if not daily_cap() or self.closed or (self.advisor and self.advisor.is_alive()):
            return
        def job():
            try:
                run_one(self.store,self.cfg)
                self.update(advisor_error=None)
            except Exception as exc:
                self.update(advisor_error=type(exc).__name__+':'+str(exc)[:90])
        self.advisor=threading.Thread(target=job,name='daily-rule-review',daemon=True)
        self.advisor.start()

    def cycle(self):
        from .__main__ import scan_lock
        from .http import Http
        from .pipeline import scan
        from .follow import follow
        with scan_lock(self.store):
            result = scan(self.store, Http(self.cfg, self.store), self.cfg, paper=True, force=True, defer_publication=True)
            if self.enabled and not self.cfg.get('measurement_only'):
                self.request_advice()
            if self.enabled and self.cfg['discovery_stream_seconds']:
                from .ledger import transition
                transition(self.store,result['attempt'],result['id'],'following')
                self.update(stage='stream')
                report = follow(self.store, result, self.cfg, paper=True)
                result['stream_observation'] = report
                self.store.put('discovery_stream', result['id'], report)
            summary = self.store.finish(result)
        with self.lock:
            self.stats.update({key: summary[key] for key in ('new','first','first_groups','repeat','valid','positive','trades')})
            self.info.update(rounds=self.info['rounds']+1, stream=summary['stream'],
                             last_completed=utc(), error=None)
        if result['catalog_errors']:
            raise Blocked(result['catalog_errors'][0])
        if result['book_errors'] and not any(c.get('constraint_ids') for c in result['candidates']):
            raise Blocked(next(iter(result['book_errors'].values())))
        return summary

    def loop(self):
        failures = 0
        while not self.closed:
            self.wake.clear()
            try:
                if self.closed:
                    return
                if not self.enabled:
                    self.update(stage='idle', error=None)
                    self.wake.wait()
                    continue
                if self.store.get('control','emergency_stop',False):
                    self.update(stage='stopped', error='emergency_stop')
                    self.wake.wait(5)
                    continue
                self.update(stage='scan', last_started=utc())
                summary = self.cycle()
                failures = 0
                delay = 5 if summary['stream'].get('ticks') else 30
                self.update(stage='waiting', next_at=utc(time.time()+delay))
            except Exception as exc:
                failures = min(5, failures+1)
                delay = min(300, 10 * 2**failures)
                self.update(stage='retry', error=str(exc)[:200], next_at=utc(time.time()+delay))
            self.wake.wait(delay)


def last_day(store, now=None):
    """Completed background rounds only. A 24 h lookback does not imply 24 h uptime."""
    import json
    cutoff = (time.time() if now is None else now) - 86400
    with store.connect() as db:
        db.execute('BEGIN')
        rows = db.execute("""SELECT body FROM objects WHERE kind='scout_round'
                             AND updated>=? ORDER BY updated DESC""", (cutoff,)).fetchall()
        rounds = [json.loads(row[0]) for row in rows]
        groups = 0
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='quoted_groups'").fetchone():
            groups = db.execute("""SELECT count(*) FROM quoted_groups g JOIN objects o
                ON o.kind='scout_round' AND g.first_run=o.key WHERE o.updated>=?""", (cutoff,)).fetchone()[0]
    return {**{k: sum(r[k] for r in rounds) for k in ('first','repeat','new','valid','positive','trades')},
            'rounds':len(rounds), 'first_groups':groups,
            'covered_seconds':round(sum(r['stream'].get('covered_seconds',0) for r in rounds), 3),
            'stream_positive':sum(r['stream'].get('positive_pairs',0) for r in rounds),
            'recent':[{k:r[k] for k in ('at','first','repeat','valid','positive')} for r in rounds[:8]]}
