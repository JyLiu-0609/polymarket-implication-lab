"""Second arithmetic path for archived event receipts. No SDK or network.
Rebuild displayed asks and book clocks. This is not proof or execution approval.
"""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal as D
import gzip
import json
from pathlib import Path
import sys


def vector(value):
    return json.loads(value) if isinstance(value,str) else value


def cost(book, quantity, step):
    total, left = D(0), quantity
    for price,size in sorted(book.items()):
        q = min(left,(size//step)*step)
        total += q*price
        left -= q
        if not left:
            return total
    raise ValueError('missing depth')


def require(value, why):
    if not value:
        raise ValueError(why)


def audit(path, result):
    path=Path(path)
    cfg=json.loads((path/'summary.json').read_text())['config']
    meta=[json.loads(line) for line in (path/'metadata.ndjson').read_text().splitlines()]
    pending=defaultdict(list)
    for row in result['timing_replay']['event_receipts']:
        if 'quantity' in row:
            pending[row['connection'],row['trigger']].append(row)
    books,clock,ref={}, {}, {}
    out=[]
    active=None
    frames=[]
    for file in sorted((path/'websocket'/'tape').glob('*.jsonl.gz')):
        with gzip.open(file,'rt') as source:
            frames.extend(map(json.loads,source))
    def instant(frame):
        stamp=frame.get('received_at') or frame['at']
        return datetime.fromisoformat(stamp).timestamp() if isinstance(stamp,str) else float(stamp)
    for item in sorted(frames,key=lambda f:(instant(f),f['tape_session'],f['seq'])):
        conn=item['connection_session']
        if item['kind']=='subscription' or item['kind']=='gap' and conn==active:
            books,clock,ref={}, {}, {}
            subscribed=set(item.get('tokens',[]))
            active=conn if item['kind']=='subscription' else None
            continue
        if item['kind']!='events' or conn!=active:
            continue
        now=instant(item)
        for e in item['events']:
            kind=e.get('event_type')
            if kind not in ('book','price_change'):
                continue
            for leg in ([e] if kind=='book' else e['price_changes']):
                t=leg['asset_id']
                if t not in subscribed:
                    continue
                require(kind=='book' or t in books,'missing base book')
                if kind=='book':
                    books[t]={D(x['price']):D(x['size']) for x in e['asks']}
                elif leg['side']=='SELL':
                    books[t][D(leg['price'])]=D(leg['size'])
                clock[t]=(float(e['timestamp'])/1000,now)
                ref[t]=dict(tape_session=item['tape_session'],seq=item['seq'])
        for x in pending.pop((conn,item['seq']),[]):
            require(now==x['observed_at']<=x['decision_end'],'wrong trigger')
            m=[w['markets'] for w in meta if datetime.fromisoformat(w['received_at']).timestamp()<=now][-1]
            q=D(x['quantity'])
            tokens=[]
            amounts=[]
            for mid,side,key in zip(x['pair'],('no','yes'),('a','b')):
                leg=m[mid]
                index=[s.lower() for s in vector(leg['outcomes'])].index(side)
                t=vector(leg['clobTokenIds'])[index]
                tokens.append(t)
                amount=cost(books[t],q,D(str(cfg['quantity_step'])))
                require(amount==D(x[key]['notional']),'notional')
                amounts.append(amount)
            require([ref[t] for t in tokens]==x['refs'],'source sequence')
            for a,b in zip(*(clock[t] for t in tokens)):
                require(abs(a-b)<=cfg['max_book_skew_seconds'],'skew')
                require(now-min(a,b)<=cfg['max_book_age_seconds'],'stale')
            gross=q-sum(amounts)
            fees=sum(D(x[key]['fees']) for key in ('a','b'))
            reserve=q*D(str(cfg['buffer_per_pair']))+D(str(cfg['fixed_cost']))
            require(gross==D(x['gross_floor']) and reserve==D(x['buffer']),'floor')
            require(gross-fees-reserve==D(x['net_floor']),'net scenario')
            out.append(dict(pair=x['pair'],interval=x['index'],quantity=str(q),
                            gross=str(gross),conditional=str(gross-fees-reserve)))
    require(not pending,'unmatched event evidence')
    return out


if __name__=='__main__':
    print(json.dumps(audit(sys.argv[1],json.loads(Path(sys.argv[2]).read_text())),indent=2))
