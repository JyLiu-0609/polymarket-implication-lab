from __future__ import annotations
import json
import sqlite3
import zlib
import time
from contextlib import nullcontext
from pathlib import Path
from .util import dumps, digest, dec

def account_scope(account, trades):
    """Classify the whole balance. Never apportion a pre-isolation ledger."""
    diagnostic = ":diagnostic:" in account
    for trade in trades:
        plan = trade["plan"]
        if (trade.get("account", account) != account or
                ("account" in trade and (not account.startswith(str(trade.get("origin")) + ":")
                                         or not account.endswith(":" + str(trade.get("scenario"))))) or
                plan.get("diagnostic", False) is not diagnostic or
                ("decision" in plan and plan["decision"] != paper_decision(diagnostic))):
            return "held"
    return "diagnostic" if diagnostic else "primary"


def paper_decision(diagnostic):
    return "diagnostic_negative_edge_paper_only" if diagnostic else "positive_snapshot_paper_only"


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

    def connect(self):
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
            if kind in ('book','run','run_markets','discovery_tick'):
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

    def paper_snapshot(self, db=None):
        """One read snapshot. Only primary balances belong in ordinary totals."""
        with (nullcontext(db) if db is not None else self.connect()) as conn:
            if db is None:
                conn.execute("BEGIN")
            accounts = [dict(r) for r in conn.execute("SELECT * FROM accounts")]
            rows = [(r["account"], json.loads(r["body"])) for r in
                    conn.execute("SELECT account, body FROM trades ORDER BY at DESC")]
        grouped = {a["id"]: [] for a in accounts}
        for key, trade in rows:
            grouped.setdefault(key, []).append(trade)
        groups = {name: {"accounts": [], "trades": []} for name in ("primary", "diagnostic", "held")}
        scopes = {}
        for a in accounts:
            key = a["id"]
            trades = grouped[key]
            scope = scopes[key] = account_scope(key, trades)
            # Held balances may be a partial historical export. Do not infer
            # spendable cash or reserves from the visible subset of trades.
            row = dict(a, scope=scope, reserved_buffer=None, available_cash=None)
            if scope != "held":
                reserve = sum((dec(t["plan"]["quote"]["buffer"]) for t in trades
                               if t["status"] not in ("settled_demo", "canceled_unfilled")), dec(0))
                row.update(reserved_buffer=str(reserve), available_cash=str(dec(a["cash"]) - reserve))
            groups[scope]["accounts"].append(row)
        for key, trade in rows:
            groups[scopes.get(key, "held")]["trades"].append(trade)
        return groups

    def accounts(self, db=None):
        """Raw export includes all scopes, with distinct identifiers."""
        return [a for group in self.paper_snapshot(db).values() for a in group["accounts"]]
