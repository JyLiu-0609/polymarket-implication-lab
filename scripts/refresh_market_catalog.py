"""Refresh an isolated Orbit metadata index without using the CLOB or starting a collector."""
import argparse
import fcntl
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.catalog_study import experiment, verified_frontier
from polyarb.http import Http
from polyarb.market_catalog import FILE, connection, refresh_page, sync
from polyarb.store import Store
from polyarb.util import Blocked, load_config


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True,help='Read-only existing collector directory')
    parser.add_argument('--out',type=Path,required=True,help='Separate Orbit dashboard storage directory')
    parser.add_argument('--sync',action='store_true',help='Import the observed local rolling pool')
    parser.add_argument('--pages',type=int,choices=range(11),default=0)
    parser.add_argument('--feed',choices=('catalog','latest'),default='catalog',help='select the separate newest-ID metadata sample')
    parser.add_argument('--tag-id',type=int,help='keep a separate latest-ID sample for this official Polymarket tag')
    parser.add_argument('--restart-cursor',action='store_true',help='Start a new Gamma pass if the saved cursor expired')
    parser.add_argument('--study',action='store_true',help='Run bounded metadata-only nomination comparison')
    parser.add_argument('--verified-frontier',action='store_true',
                        help='Archive new unquoted non-sports, non-crypto rule-proved event representatives')
    parser.add_argument('--include-retained',action='store_true',help='Include retained rules only in the pending-refresh frontier')
    parser.add_argument('--expand-retrieval',action='store_true',
                        help='explicitly enable the experimental suffix, ranking and cross-event nominations')
    parser.add_argument('--tagged-frontier',action='store_true',help='limit nominations to the verified tagged sample')
    parser.add_argument('--balance-portfolio',action='store_true',
                        help='use the experimental domain and known-subject allocation')
    args=parser.parse_args()
    if args.balance_portfolio and not args.tagged_frontier:
        parser.error('--balance-portfolio requires --tagged-frontier')
    if args.tagged_frontier and not args.expand_retrieval:
        parser.error('--tagged-frontier requires --expand-retrieval')
    if args.tag_id is not None and args.feed!='latest':
        parser.error('--tag-id requires --feed latest')
    if args.expand_retrieval and not args.include_retained:
        parser.error('--expand-retrieval requires --include-retained')
    if args.include_retained and not args.verified_frontier:
        parser.error('--include-retained requires --verified-frontier')
    src=args.source.resolve()
    out=args.out.resolve()
    if (not (src/'lab.sqlite3').is_file() or out.is_relative_to(src) or
            src.is_relative_to(out) or (out/FILE).is_symlink() or (out/'market-catalog.lock').is_symlink()):
        parser.error('use a distinct output directory and an existing source')
    out.mkdir(parents=True,exist_ok=True)
    with (out/'market-catalog.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ro=Store.readonly(src)
        with ro.snapshot() as view:
            pointer=view.get('latest','run',{})
            run=view.get('run',pointer.get('id',''))
            if not run or run.get('mode')!='LIVE_PUBLIC_DATA_PAPER_ONLY':
                raise Blocked('catalog_needs_saved_live_config')
            cfg=run['config']
            if args.sync:
                with connection(out/FILE) as db:
                    count=sync(db,view,cfg)
                    print(json.dumps(dict(imported_rows=count,source_run=run['id'])),flush=True)
        if args.pages:
            http=Http(dict(load_config(),retries=1,request_timeout_seconds=10))
            for i in range(args.pages):
                if i:time.sleep(.5)
                if ro.get('control','emergency_stop',False):
                    raise Blocked('emergency_stop')
                with connection(out/FILE) as db:
                    page=refresh_page(db,http,cfg,restart=args.restart_cursor and not i,feed=args.feed,tag=args.tag_id)
                print(json.dumps(page),flush=True)
                if page['exhausted']:break
        if args.study or args.verified_frontier:
            with ro.snapshot() as view,connection(out/FILE) as db:
                current=view.get('latest','run',{})
                run=view.get('run',current.get('id',''))
                if not run or run.get('mode')!='LIVE_PUBLIC_DATA_PAPER_ONLY':
                    raise Blocked('catalog_needs_saved_live_config')
                if args.verified_frontier:
                    print(json.dumps(verified_frontier(db,view,run,include_retained=args.include_retained,
                                                       expand_retrieval=args.expand_retrieval,
                                                       tagged_sample=args.tagged_frontier,
                                                       balance_portfolio=args.balance_portfolio),ensure_ascii=False),flush=True)
                if args.study:
                    print(json.dumps(experiment(db,view,run),ensure_ascii=False),flush=True)


if __name__=='__main__':
    try:
        main()
    except (Blocked,BlockingIOError) as error:
        sys.exit(str(error))
