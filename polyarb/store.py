from __future__ import annotations
import json
import sqlite3
import zlib
import time
from contextlib import contextmanager, nullcontext
from copy import copy
from pathlib import Path
from .util import dumps, digest, dec

class Store:
    """WAL SQLite: immutable evidence and atomic, idempotent paper transactions."""
    def __init__(self, directory='runtime'):
        self.directory = Path(directory); self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / 'lab.sqlite3'
        with self.connect() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS objects(kind TEXT, key TEXT, body TEXT, updated REAL, PRIMARY KEY(kind,key));
            CREATE TABLE IF NOT EXISTS scout_cache(kind TEXT, key TEXT, run TEXT, body BLOB, updated REAL,
                PRIMARY KEY(kind,key,run));
            CREATE INDEX IF NOT EXISTS scout_runs ON scout_cache(run);
            CREATE TABLE IF NOT EXISTS scout_disposable(run TEXT PRIMARY KEY, at REAL);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, run TEXT, stage TEXT, at REAL, body TEXT);
            CREATE TABLE IF NOT EXISTS trades(id TEXT PRIMARY KEY, account TEXT, body TEXT, cost TEXT, at REAL);
            CREATE TABLE IF NOT EXISTS accounts(id TEXT PRIMARY KEY, cash TEXT, initial TEXT);
            ''')

    @classmethod
    def readonly(cls, directory):
        instance = cls.__new__(cls)
        instance.directory = Path(directory)
        instance.path = instance.directory / 'lab.sqlite3'
        instance.read_only = True
        return instance

    @contextmanager
    def snapshot(self):
        view = copy(self)
        with self.connect() as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            conn.execute('SELECT count(*) FROM sqlite_schema').fetchone()
            view.read_connection = conn
            try:
                yield view
            finally:
                conn.rollback()
                del view.read_connection

    def connect(self):
        if hasattr(self, 'read_connection'):
            return nullcontext(self.read_connection)
        if getattr(self,'read_only',False):
            db = sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)
            db.row_factory = sqlite3.Row
            return db
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def put(self, kind, key, value):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO objects VALUES(?,?,?,?)', (kind, key, dumps(value), time.time()))
        return key

    def get(self, kind, key, default=None):
        with self.connect() as db:
            row = db.execute('SELECT body FROM objects WHERE kind=? AND key=?', (kind, key)).fetchone()
            if row:
                return json.loads(row[0])
            if kind in ('market','book','run','initial_run','run_markets','discovery_tick'):
                row = db.execute('SELECT body FROM scout_cache WHERE kind=? AND key=? LIMIT 1', (kind,key)).fetchone()
        return json.loads(zlib.decompress(row[0])) if row else default

    def all(self, kind, limit=200):
        with self.connect() as db:
            rows = db.execute("""SELECT body,updated FROM objects WHERE kind=? UNION ALL
                SELECT body,updated FROM scout_cache WHERE kind=? ORDER BY updated DESC LIMIT ?""",
                (kind, kind, limit)).fetchall()
        return [json.loads(zlib.decompress(r[0]) if isinstance(r[0],bytes) else r[0]) for r in rows]

    def evidence(self, kind, value):
        return self.put(kind, digest(value), value)

    def event(self, run, stage, value):
        with self.connect() as db:
            db.execute('INSERT INTO events(run,stage,at,body) VALUES(?,?,?,?)', (run, stage, time.time(), dumps(value)))

    def timeline(self, run):
        with self.connect() as db:
            rows = db.execute('SELECT * FROM events WHERE run=? ORDER BY seq', (run,)).fetchall()
        return [{**dict(r), 'body': json.loads(r['body'])} for r in rows]

    def trades(self, account=None, db=None):
        with (nullcontext(db) if db is not None else self.connect()) as db:
            rows = db.execute('SELECT body FROM trades' + (' WHERE account=?' if account else '') + ' ORDER BY at DESC', (account,) if account else ()).fetchall()
        return [json.loads(zlib.decompress(r[0]) if isinstance(r[0],bytes) else r[0]) for r in rows]

    def accounts(self, db=None):
        with (nullcontext(db) if db is not None else self.connect()) as db:
            result=[]
            for r in db.execute('SELECT * FROM accounts').fetchall():
                row=dict(r)
                trades=[json.loads(t[0]) for t in db.execute('SELECT body FROM trades WHERE account=?',(row['id'],))]
                reserved=sum((dec(t['plan']['quote']['buffer']) for t in trades if t['status'] not in ('settled_demo','settled_public','canceled_unfilled')),dec(0))
                result.append({**row,'reserved_buffer':str(reserved),'available_cash':str(dec(row['cash'])-reserved)})
            return result
