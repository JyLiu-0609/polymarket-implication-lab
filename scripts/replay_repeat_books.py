"""Recompute W1 and W2 endpoints from the original ladders, separately. No network."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.repeat_books import history
from polyarb.util import digest
from polyarb.workbench import History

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


def main(path):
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
    print(json.dumps(result,sort_keys=True,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('workbench',type=Path,help='Local Workbench SQLite file with the two original W1 and W2 selections')
    main(parser.parse_args().workbench.resolve(strict=True))
