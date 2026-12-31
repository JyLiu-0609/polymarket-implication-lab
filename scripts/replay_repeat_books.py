"""Recompute W1 and W2 endpoints from the original ladders, separately. No network."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
import json
import os
from tempfile import TemporaryDirectory
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.assemble_orbit_workspace import WORKBENCH
from polyarb.store import Store
from polyarb.repeat_books import history
from polyarb.util import digest, dumps, epoch
from polyarb.workbench import ARCHIVE_SCHEMA, SAMPLES_SCHEMA, History, history_summary, verify_history_row

PINS={'w1':'afccfeef392b99c2d0f2230931e9c8f37cb19619fad070157909aeabee5b62f6',
      'w2':'1e9b3603c04a7fdb52499f23850a8005c187a58bf3ad89a346b2c80ffd6effd2'}


def require(ok):
    if not ok:
        raise ValueError('The fixed cohort or the reported REST comparisons do not match.')


def ladder(raw,side):
    return sorted((Decimal(r['price']),Decimal(r['size'])) for r in raw[side])


def audit(rows,links):
    by_pair=defaultdict(list)
    metrics=Counter()
    for row in rows:
        by_pair[row['a'],row['b']].append(row)
    for visits in by_pair.values():
        for l,r in zip(visits,visits[1:]):
            t=links[l['id'],r['id']]
            before,after=t['before'],t['after']
            for v,p in ((l,before),(r,after)):
                a,b=[int(x['raw']['timestamp']) for x in v['records']]
                require(p['snapshots']==[x['snapshot_id'] for x in v['records']])
                require(p['lag']==(None if abs(a-b)<=v['config']['max_book_skew_seconds']*1000
                                   else 'a' if a<b else 'b'))
                require(p['priced']==bool(v.get('result')) and p['requested_priced']==bool(v.get('requested')))
                require(p['size_error']==v.get('quantity_error') and
                        p['net_floor']==(v.get('requested') or {}).get('net_floor'))
            state=('both' if before['priced'] else 'gain') if after['priced'] else (
                   'loss' if before['priced'] else 'neither')
            metrics[state]+=1
            metrics['gain_at_requested']+=int(state=='gain' and after['requested_priced'])
            for left,right,leg in zip(l['records'],r['records'],t['legs'],strict=True):
                x,y=left['raw'],right['raw']
                ms=int(y['timestamp'])-int(x['timestamp'])
                require(round(leg['advance']*1000)==ms)
                for side in ('asks','bids'):
                    require(leg['same_'+side]==(ladder(x,side)==ladder(y,side)))
                metrics['legs']+=1
                metrics['advanced']+=int(ms>0)
                metrics['advanced_same_asks']+=int(ms>0 and leg['same_asks'])
    return dict(visits=len(rows),directions=len(by_pair),priceable=sum(bool(v.get('result')) for v in rows),
                requested=sum(bool(v.get('requested')) for v in rows),
                positive=sum(v['status']=='positive_conditional_quote' for v in rows),
                first_gate=dict(Counter(v.get('reason','priced') for v in rows)),
                adjacent={k:metrics[k] for k in ('both','gain','gain_at_requested','loss','neither')},
                clocks={k:metrics[k] for k in ('legs','advanced','advanced_same_asks')})


def clock_counts(rows):
    """Count pairs, not legs. Exchange skew may coexist with a stale first gate."""
    totals=dict.fromkeys(('visits','same_rest_batch','blocked','already_old_at_send',
                          'first_old_on_receipt','first_old_after_receipt','exchange_gap',
                          'receipt_gap','request_too_slow','future','overlap','age_or_exchange'),0)
    for row in rows:
        r=verify_history_row(row,include_replay=True)['archive_replay']
        require(r and r['state'] in ('price','timing_failure'))
        a,b=row['records']
        totals['visits']+=1
        totals['same_rest_batch']+=int(a['method']==b['method']=='POST /books'
            and a['sent_at']==b['sent_at'] and a['received_at']==b['received_at'])
        if r['state']=='price':
            continue
        totals['blocked']+=1
        sent=any(l['old_at_send'] for l in r['legs'])
        arrival=any(x['received_at']-min(x['sent_at'],epoch(x['raw']['timestamp']))>r['age_limit']
                    for x in (a,b))
        old=any(l['old'] for l in r['legs'])
        if sent:
            totals['already_old_at_send']+=1
        elif arrival:
            totals['first_old_on_receipt']+=1
        elif old:
            totals['first_old_after_receipt']+=1
        totals['exchange_gap']+=int(r['exchange_block'])
        totals['receipt_gap']+=int(r['receipt_block'])
        totals['request_too_slow']+=int(any(l['slow'] for l in r['legs']))
        totals['future']+=int(any(l['future'] for l in r['legs']))
        totals['overlap']+=int(sent and r['exchange_block'])
        totals['age_or_exchange']+=int(sent or r['exchange_block'])
    return totals


def replay(path,*,clocks=False):
    replay=history(History(path))
    links={(t['before']['id'],t['after']['id']):t for t in replay['links']}
    result={}
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        for label,pin in PINS.items():
            rows=[json.loads(r[0]) for r in db.execute("""
                SELECT body FROM samples JOIN workspace_history_sources USING(id)
                WHERE label=? ORDER BY json_extract(body,'$.started_at')""",(label,))]
            require(digest(rows)==pin)
            result[label]=audit(rows,links)
            if clocks:
                result[label]['clock_audit']=clock_counts(rows)
    return result


def _unused(folder):
    paths=[folder/(WORKBENCH+suffix) for suffix in ('','-wal','-shm','-journal')]
    paths.append(Store.readonly(folder).path)
    if folder.is_symlink() or not folder.is_dir() or any(map(os.path.lexists,paths)):
        raise ValueError('Use a separate existing directory without a collector, Workbench or journal.')


def prepare_history(source,folder):
    """Publish a fresh, private Workbench containing only both pinned public-data samples."""
    _unused(folder)
    if source.is_symlink() or not source.is_file() or source.parent.is_symlink():
        raise ValueError('Expected an existing unlinked Workbench input.')
    output=folder/WORKBENCH
    with TemporaryDirectory(dir=folder,prefix='.w1-w2-') as tmp:
        stage=Path(tmp)/output.name
        stage.touch(mode=0o600)
        with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as db, \
                closing(sqlite3.connect(stage)) as out, out:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            out.execute(SAMPLES_SCHEMA)
            out.execute(ARCHIVE_SCHEMA)
            for label,pin in PINS.items():
                cohort=[]
                for ident,summary,body in db.execute("""
                    SELECT s.id,CASE WHEN length(s.summary)<=8192 THEN s.summary END,
                           CASE WHEN length(cast(s.body AS blob))<=524288 THEN s.body END
                    FROM workspace_history_sources AS a LEFT JOIN samples AS s ON s.id=a.id
                    WHERE a.label=? ORDER BY s.seq LIMIT 16""",(label,)):
                    require(body and summary and len(cohort)<15)
                    row=json.loads(body)
                    require(row['id']==ident and history_summary(row)==json.loads(summary))
                    cohort.append(row)
                cohort.sort(key=lambda row:row['started_at'])
                require(digest(cohort)==pin)
                for row in cohort:
                    verified=verify_history_row(row,include_replay=True)
                    require(verified.get('archive_replay') and 'archive_replay' not in row)
                    # Never export the source DB, unrelated studies, extra tags or arbitrary JSON bytes.
                    out.execute('INSERT INTO samples(id,summary,body) VALUES(?,?,?)',
                                (row['id'],dumps(history_summary(row)),dumps(row)))
                    out.execute('INSERT INTO workspace_history_sources VALUES(?,?)',(row['id'],label))
        result=replay(stage)
        # SQLite has closed. A competing first save must win, even after the last preflight.
        _unused(folder)
        os.link(stage,output)
    return result


def main(path,prepare=None,*,clocks=False):
    result=prepare_history(path,prepare) if prepare is not None else replay(path.resolve(strict=True),clocks=clocks)
    print(json.dumps(result,sort_keys=True,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('workbench',type=Path,help='Local Workbench SQLite file with the two original W1 and W2 selections')
    option=parser.add_mutually_exclusive_group()
    option.add_argument('--clock-audit',action='store_true',
                        help='count overlapping timing failures on the same verified REST books')
    option.add_argument('--prepare-history',type=Path,metavar='PREVIEW',
                        help='seed only W1 and W2 in a separate private preview with no Workbench yet')
    args=parser.parse_args()
    main(args.workbench,args.prepare_history,clocks=args.clock_audit)
