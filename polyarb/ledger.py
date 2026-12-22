"""One scan writer. Facts survive cache eviction. Only a locked successor recovers attempts."""
import json
import time
import uuid
from functools import lru_cache
from pathlib import Path
from .util import Blocked, digest, dumps, utc, atomic_json


@lru_cache(maxsize=1)
def code_version():
    return digest({p.name:p.read_text() for p in sorted(Path(__file__).parent.glob('*.py'))})


def append(db, kind, key, value):
    db.execute('INSERT INTO objects VALUES(?,?,?,?)', (kind, key, dumps(value), time.time()))


def step(db, attempt, run, phase, **data):
    row = dict(schema=1, attempt=attempt, run=run, phase=phase, at=utc(), **data)
    append(db, 'round_transition', attempt + '/' + phase, row)


def save_plan(store, plan):
    with store.connect() as db:
        append(db,'plan',plan['id'],plan)
        append(db,'plan_digest',plan['id'],digest(plan))


def backup(source, destination):
    """SQLite-only snapshot to a new directory. Never replace a database."""
    import sqlite3
    from .store import Store
    destination = Path(destination)
    destination.mkdir(parents=False, exist_ok=False)
    source = Store.readonly(source)
    target = destination/'lab.sqlite3'
    with source.connect() as db, sqlite3.connect(target) as replica:
        db.backup(replica)
        if replica.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise Blocked('backup_integrity_failed')
    return dict(database=str(target),integrity='ok',external_files_included=False)


def begin(store, run, cfg):
    attempt = uuid.uuid4().hex
    with store.connect() as db:
        append(db, 'pending_round', attempt, {'run':run})
        step(db, attempt, run, 'started', config_id=digest(cfg), code_id=code_version(), config=cfg)
    return attempt


def transition(store, attempt, run, phase, **data):
    with store.connect() as db:
        step(db, attempt, run, phase, **data)


def recover_locked(store):
    """Must hold scan.lock. Legacy markers and unregistered CLI receipts stay unclassified."""
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        for attempt, body in db.execute("SELECT key,body FROM objects WHERE kind='pending_round'").fetchall():
            run = json.loads(body)['run']
            plans=[row[0] for row in db.execute(
                "SELECT key FROM objects WHERE kind='plan' AND json_extract(body,'$.run')=?",(run,))]
            trades=[row[0] for row in db.execute(
                "SELECT id FROM trades WHERE json_extract(body,'$.plan.run')=?",(run,))]
            step(db, attempt, run, 'interrupted', reason='writer_exited_before_publication',
                 linked_run_plans=plans, linked_run_trades=trades)
            step(db, attempt, run, 'recovered', action='quarantined_no_resubmission')
            db.execute("DELETE FROM objects WHERE kind='pending_round' AND key=?", (attempt,))
            db.execute("""UPDATE objects SET body=?,updated=? WHERE kind='status' AND key='scan'
                       AND json_extract(body,'$.run')=?""",
                       (dumps(dict(run=run,running=False,stage='interrupted')), time.time(),run))


def initial(store, result):
    run = result['id']
    result.update(publication='initial', code_id=code_version(), config_id=digest(result['config']))
    store.put('initial_run', run, result)
    transition(store, result['attempt'], run, 'initial', sha256=digest(result))


def publish(store, result, summary=None):
    """The pointer and the completed background survey have one visibility boundary."""
    run = result['id']
    attempt = result.get('attempt')
    result.update(publication='final', published_at=utc())
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if attempt:
            if not db.execute("SELECT 1 FROM objects WHERE kind='pending_round' AND key=?", (attempt,)).fetchone():
                raise Blocked('inactive_attempt')
            step(db, attempt, run, 'completed', sha256=digest(result))
            db.execute("DELETE FROM objects WHERE kind='pending_round' AND key=?", (attempt,))
        if summary is not None:
            summary['published_at'] = result['published_at']
            summary['revision_id'] = digest(summary)
            for key in summary.get('negative_samples',[]):
                append(db,'negative_sample',key,dict(run=run))
            append(db, 'scout_round', run, summary)
        if hasattr(store, 'cache_in'):
            store.cache_in(db,'run',run,result)
        else:
            db.execute("INSERT OR REPLACE INTO objects VALUES('run',?,?,?)",(run,dumps(result),time.time()))
        db.execute("INSERT OR REPLACE INTO objects VALUES('latest','run',?,?)",
                   (dumps(dict(id=run,attempt=attempt)),time.time()))
    # Disposable convenience view. The authoritative publication is in SQLite.
    atomic_json(store.directory/'latest.json',result)


def audit(store):
    with store.connect() as db:
        db.execute('BEGIN')
        rows = [json.loads(r[0]) for r in db.execute(
            "SELECT body FROM objects WHERE kind='round_transition' ORDER BY updated,rowid")]
        requests = [json.loads(r[0]) for r in db.execute(
            "SELECT body FROM objects WHERE kind='request_receipt' ORDER BY updated,rowid")]
        phases = {row['run']:row['phase'] for row in rows}
        for row in requests:
            row['outcome'] = phases.get(row['run'],'unclassified')
        return dict(transitions=rows, requests=requests,
                    first_pairs=sum(x['first_quote'] for x in requests),
                    first_groups=sum(x['first_group'] for x in requests),
                    interrupted=[r for r in rows if r['phase']=='interrupted'])
