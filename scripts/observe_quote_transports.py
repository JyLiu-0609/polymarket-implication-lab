"""Fixed public REST / market-channel comparison, isolated from the collector DB."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from polyarb.certificates import checked_market, require_checked
from polyarb.continuous import Collector
from polyarb.http import Http
from polyarb.logic import deterministic_review
from polyarb.markets import MarketClient, rule_hash, token, tradable
from polyarb.pricing import Book, size_curve
from polyarb.store import Store
from polyarb.stream import available
from polyarb.util import Blocked, atomic_json, dumps, load_config, utc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--pair', nargs=2, action='append', required=True, metavar=('A','B'))
    parser.add_argument('--seconds', type=int, default=1800)
    parser.add_argument('--interval', type=int, default=20)
    args = parser.parse_args()
    pairs = [tuple(pair) for pair in args.pair]
    if (not 1 <= len(set(pairs)) == len(pairs) <= 4
            or not all(re.fullmatch(r'[1-9][0-9]{0,15}', mid) for pair in pairs for mid in pair)
            or not 20 <= args.interval <= 60 or not 60 <= args.seconds <= 3600):
        parser.error('Use 1–4 distinct numeric pairs, 20–60s interval and 60–3,600s duration.')
    if not available():
        parser.error("Install the optional stream dependency first.")
    # Refuse an existing directory before opening any database.
    args.directory.mkdir(exist_ok=False)
    cfg = {**load_config(), 'book_transport': 'rest', 'forward_tape_limit_bytes': 32*1024*1024}
    store = Store(args.directory)
    http = Http(cfg, store)
    client = MarketClient(http, store, cfg)
    ids = sorted({mid for pair in pairs for mid in pair})
    started_wall, started = time.time(), time.monotonic()
    data = {'mode': 'LIVE_PUBLIC_DATA', 'started': utc(started_wall), 'planned_seconds': args.seconds,
            'interval_seconds': args.interval, 'pairs': pairs, 'rounds': 0, 'config': cfg}
    atomic_json(args.directory/'summary.json', data)
    counts = {key: Counter() for key in ('rest', 'websocket')}
    accessible = Counter()
    markets, tokens, collector = {}, [], None
    pinned = {}
    transitions = 0
    def current(mid):
        try:
            market = checked_market(client, mid)
            now=time.time()
            require_checked(market, now, cfg)
            tradable(market, now)
            return market
        except Blocked as error:
            return str(error)
    next_metadata = 0
    try:
        with (ThreadPoolExecutor(max_workers=4) as pool,
              (args.directory/'rounds.ndjson').open('x') as tape,
              (args.directory/'metadata.ndjson').open('x') as meta):
            while time.monotonic()-started < args.seconds:
                round_start = time.monotonic()
                if round_start >= next_metadata:
                    markets = dict(zip(ids, pool.map(current, ids)))
                    for mid,m in markets.items():
                        if isinstance(m,dict):
                            pinned.setdefault(mid, rule_hash(m))
                    meta.write(dumps({'received_at':utc(), 'markets':markets})+'\n')
                    meta.flush()
                    eligible_tokens = list(dict.fromkeys(token(markets[mid],side)
                        for pair in pairs for mid,side in zip(pair,('no','yes'))
                        if isinstance(markets[mid],dict)))
                    # A Gamma outage must not tear down an otherwise useful depth
                    # subscription. Pricing still rejects the failed market refresh.
                    new_tokens = list(dict.fromkeys(tokens+eligible_tokens))
                    if new_tokens != tokens:
                        if collector:
                            collector.stop()
                        tokens = new_tokens
                        transitions += 1
                        collector = Collector(tokens,args.directory/'websocket', cfg, check_sequences=True).start() if tokens else None
                    next_metadata = time.monotonic() + 180
                rest, errors = client.books(tokens) if tokens else ({}, {})
                now=time.time()
                if collector:
                    collector.recover_if_stale(now)
                stream = collector.capture(rest,now) if collector else {}
                status = collector.snapshot_status(now) if collector else {}
                accessible.update(['rest_all' if tokens and len(rest)==len(tokens) else 'rest_incomplete',
                                   'ws_connected' if status.get('state')=='connected' else 'ws_not_connected'])
                for pair in pairs:
                    row = {'at':utc(now), 'elapsed_seconds':time.monotonic()-started,
                           'pair':pair, 'connection_healthy':status.get('connection_healthy',False),
                           'connection_session':status.get('connection_session'), 'results':{}}
                    for name,records in [('rest',rest),('websocket',stream)]:
                        record = {}
                        try:
                            a,b = [markets[m] for m in pair]
                            if not all(isinstance(m,dict) for m in (a,b)):
                                raise Blocked('market_metadata_unavailable')
                            if any(rule_hash(m)!=pinned[str(m['id'])] for m in (a,b)):
                                raise Blocked('rules_changed_since_enrollment')
                            for market in (a,b):
                                require_checked(market, now, cfg)
                                tradable(market, now)
                            proof = deterministic_review(a,b,now)
                            if proof['status']!='proven':
                                raise Blocked('no_current_independent_proof')
                            ra,rb = [records.get(token(m,side)) for m,side in ((a,'no'),(b,'yes'))]
                            if not ra or not rb:
                                raise Blocked('waiting_for_depth' if name=='websocket' else 'book_unavailable')
                            if name=='websocket' and (not ra['connection_session'] or ra['connection_session']!=rb['connection_session']):
                                raise Blocked('connection_mismatch')
                            ba,bb = Book.parse(ra,a,'no'), Book.parse(rb,b,'yes')
                            record.update(exchange_gap=abs(ba.exchange-bb.exchange),
                                          receipt_gap=abs(ba.received-bb.received),
                                          ages=[now-ba.exchange,now-bb.exchange],
                                          methods=[ra['method'],rb['method']],
                                          refs=[r.get('snapshot_id') or r.get('tape_ref') for r in (ra,rb)])
                            result = size_curve(a,b,ba,bb,now,cfg)
                            record['status'] = result['decision']
                            record['conditional_net'] = result['best']['net_floor']
                        except Blocked as error:
                            record['status']=str(error)
                        counts[name][record['status']]+=1
                        row['results'][name]=record
                    tape.write(dumps(row)+'\n')
                tape.flush()
                data.update(rounds=data['rounds']+1, sampled_at=utc(now), elapsed_seconds=round(time.monotonic()-started,3),
                            accessibility=dict(accessible), outcomes=counts, recent_http_errors=errors,
                            metadata_errors={mid:m for mid,m in markets.items() if isinstance(m,str)},
                            subscription_generations=transitions,
                            stream_status={k:status.get(k) for k in ('state','connections','reconnects','frames','last_error','last_depth_at')})
                atomic_json(args.directory/'summary.json',data)
                time.sleep(max(0,min(round_start + args.interval,started + args.seconds) - time.monotonic()))
    finally:
        if collector:
            collector.stop()
        with store.connect() as db:
            calls = db.execute("SELECT stage,body FROM events WHERE run='connection'").fetchall()
        classified = Counter((stage, json.loads(body)['url'].split('?')[0]) for stage,body in calls)
        data.update(elapsed_seconds=round(time.monotonic()-started,3), ended=utc(),
                    wall_seconds=round(time.time()-started_wall,3),
                    http_attempts=[{'event':event,'endpoint':url,'count':n} for (event,url),n in sorted(classified.items())])
        atomic_json(args.directory/'summary.json',data)


if __name__=='__main__':
    main()
