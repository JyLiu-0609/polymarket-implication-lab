"""Private, owner-only temporary snapshot of already published public observations.

Never export this scratch directory. Only aggregate or anonymised experiments leave it.
"""
import argparse
import gzip
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.store import Store
from polyarb.util import Blocked, digest, utc


def save(path, data):
    with gzip.open(path, 'xt', compresslevel=2) as f:
        json.dump(data, f, separators=(',', ':'))


def receipts(m4, out, index):
    # Request times are kept outside the rotating book cache. Order only, no future labels.
    runs = {run for slot,run,_ in index['slots']}
    with Store.readonly(m4).snapshot() as s, s.connect() as db:
        records = [json.loads(r[0]) for r in db.execute(
            "SELECT body FROM objects WHERE kind='request_receipt' ORDER BY updated, rowid")]
    save(out/'order.json.gz', [r for r in records if r['run'] in runs])


def freeze(m4, broad, out, last, day, cutoff):
    if any(out.resolve().is_relative_to(root.resolve()) for root in (m4, broad)):
        raise Blocked('scratch_directory_must_be_separate')
    os.umask(0o077)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    index = dict(as_of=utc(), last_slot=last, day=day, before=cutoff, slots=[], missing=[], unpublished=[])
    with Store.readonly(m4).snapshot() as s:
        plan = s.get('worker','plan')
        index['plan'] = plan
        for row in sorted(s.all('measurement_slot', plan['slots']+1), key=lambda x:x['slot']):
            slot = row['slot']
            if slot > last:
                continue
            if not row.get('published'):
                index['unpublished'].append(slot)
                continue
            run = row['run']
            if not re.fullmatch('live-[0-9a-f]{12}', run):
                raise Blocked('invalid_run_name')
            initial = s.get('initial_run',run)
            if not initial:
                index['missing'].append(slot)
                continue
            markets = s.get('run_markets',run)
            if digest(markets) != initial['markets_id']:
                raise Blocked('missing_or_changed_markets')
            cs = [c for c in initial['candidates'] if 'first_quote' in c]
            refs = {k for c in cs for k in c.get('constraint_ids', [])+c.get('decision_books', []) if k}
            books = {k:s.get('book', k) for k in refs}
            if any(digest(v) != k for k,v in books.items()):
                raise Blocked('missing_or_changed_depth')
            ticks = [s.get('discovery_tick', f'{run}/{i+1}') for i in range(row['stream']['ticks'])]
            if not all(ticks):
                raise Blocked('missing_tick')
            data = dict(slot=slot, run=run, config=initial['config'], candidates=cs,
                        markets={k:markets[k] for c in cs for k in (c['a'],c['b'])}, books=books,
                        ticks=ticks, stream=row['stream'], sources=initial['markets_id'])
            index['slots'].append([slot,run,digest(data)])
            save(out/f'{slot}.json.gz',data)
    for slot,run,_ in index['slots']:
        tape = m4/'discovery_stream'/'rolling'/run/'tape'
        if tape.is_symlink() or not tape.resolve().is_relative_to(m4.resolve()):
            raise Blocked('unexpected_tape_location')
        frames = []
        for path in sorted(tape.glob('*.jsonl.gz')):
            if path.is_symlink():
                raise Blocked('unexpected_link')
            with gzip.open(path,'rt') as f:
                frames.extend(dict(json.loads(line), file=path.name) for line in f)
        save(out/f'{slot}-tape.json.gz',frames)
    with Store.readonly(broad).snapshot() as s, s.connect() as db:
        rows = db.execute("""SELECT json_extract(body,'$.survey.rows') FROM objects
            WHERE kind='scout_round' AND json_extract(body,'$.survey.day')=?
            AND updated < ? ORDER BY updated""",(day, cutoff))
        save(out/'broad.json.gz',[json.loads(r[0]) for r in rows])
    receipts(m4, out, index)
    save(out/'index.json.gz',index)
    print('Frozen available slots', [i[0] for i in index['slots']], 'rotated', index['missing'],
          'unpublished', index['unpublished'])


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    for field in ('m4', 'broad', 'out'):
        p.add_argument(field, type=Path)
    p.add_argument('--last',type=int, required=True)
    p.add_argument('--day', required=True)
    p.add_argument('--before',dest='cutoff',type=float, required=True)
    args = p.parse_args()
    freeze(**vars(args))
