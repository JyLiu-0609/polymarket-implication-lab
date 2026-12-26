"""Run the same no-network frontier backlog passes on a sealed public-rule snapshot."""
import argparse
from contextlib import ExitStack
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.catalog_study import verified_frontier
from polyarb.market_catalog import FILE, connection, save
from polyarb.store import Store
from polyarb.util import Blocked, digest, epoch, load_config, utc


def replay(data, plan, directory=None, *, expand_retrieval=False, tagged_sample=False, balance_portfolio=False):
    if digest(data)!=plan['catalog_digest'] or len(data['rules'])!=plan['catalog_records']:
        raise ValueError('catalog differs from the preregistered input')
    quota=plan['budget']['placement_slots_per_pass']
    attempts=plan['budget']['passes']
    if not 1<=quota<=12 or not 1<=attempts<=8:
        raise ValueError('invalid replay budget')
    cfg=load_config()
    now=data['at']
    relevant=defaultdict(list)
    excluded=Counter()
    for market in data['rules'].values():
        try:
            received=epoch(market.get('_fetched_at'))
        except Blocked:
            excluded['no_archived_fetch_clock']+=1
            continue
        if now-cfg['discovery_pool_ttl_seconds']<=received<=now:
            relevant[received].append(market)
        else:
            excluded['outside_retention_window']+=1
    quoted=set(data['prev'])|set(data['excluded'])|set(plan['excluded_pilot_events'])
    with ExitStack() as resources:
        if directory is None:
            directory=Path(resources.enter_context(TemporaryDirectory(prefix='orbit-frontier-replay-')))
        else:
            directory.mkdir(exist_ok=False)
        store=Store(directory/'observed')
        with store.connect() as db:
            db.execute('CREATE TABLE quoted_groups (family TEXT PRIMARY KEY)')
            db.executemany('INSERT INTO quoted_groups VALUES (?)',[('events:'+eid,) for eid in sorted(quoted)])
        view=Store.readonly(store.directory)
        with connection(directory/FILE) as db:
            for received,markets in relevant.items():
                save(db,markets,cfg,now,received,'collector_pool')
            if tagged_sample:
                markers=[]
                for mid,tags in data['confirmed_public_tags'].items():
                    actual={str(tag.get('id')) for tag in data['rules'][mid].get('tags') or []
                            if isinstance(tag,dict)}
                    if any(type(tag) is not int or tag<1 or str(tag) not in actual for tag in tags):
                        raise ValueError('frozen market does not confirm its requested tag')
                    markers.extend((f'gamma_latest_tag:{tag}',mid,tag) for tag in tags)
                db.executemany('INSERT INTO latest_members (scope,id,confirmed_tag) VALUES (?,?,?)',markers)
            passes=[verified_frontier(db,view,dict(id='sealed-heldout',config=cfg),limit=quota,
                                      now=now,include_retained=True,expand_retrieval=expand_retrieval,
                                      tagged_sample=tagged_sample,balance_portfolio=balance_portfolio) for _ in range(attempts)]
            rows=[]
            for kind,status,body in db.execute('SELECT sector,status,body FROM nominations ORDER BY key'):
                stored=json.loads(body)
                rows.append(dict(topic=kind,status=status,**stored['candidate']))
    return dict(source_at=utc(now),stored_market_records=len(data['rules']),
                retained_for_replay=sum(map(len,relevant.values())),retention_exclusions=excluded,
                excluded_event_ids=len(quoted),placement_slots_per_pass=quota,passes=passes,
                actual_quote_requests=0,valid_quotes=None,model_calls=0,
                by_path=Counter(row['retrieval'] for row in rows),by_topic=Counter(row['topic'] for row in rows),
                by_status=Counter(row['status'] for row in rows),rows=rows)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog',type=Path)
    parser.add_argument('plan',type=Path)
    parser.add_argument('--out',type=Path,help='Keep the replay index in a new directory for Orbit')
    parser.add_argument('--expand-retrieval',action='store_true',help='compare new shortlists without authorizing pricing')
    parser.add_argument('--tagged-sample',action='store_true',help='use the verified tags stored in the frozen corpus')
    parser.add_argument('--balance-portfolio',action='store_true',help='spread experimental slots across confirmed themes and skip known Treasury curves')
    args=parser.parse_args()
    if args.balance_portfolio and not args.tagged_sample:
        parser.error('--balance-portfolio requires --tagged-sample')
    if args.tagged_sample and not args.expand_retrieval:
        parser.error('--tagged-sample requires --expand-retrieval')
    print(json.dumps(replay(json.loads(args.catalog.read_text()),json.loads(args.plan.read_text()),args.out,expand_retrieval=args.expand_retrieval,tagged_sample=args.tagged_sample,balance_portfolio=args.balance_portfolio),indent=2))
