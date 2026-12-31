from __future__ import annotations
import argparse
import json
import time
from contextlib import contextmanager
from pathlib import Path
from .util import Blocked,ROOT,RESOURCES,load_env,load_config,dumps,utc
from .store import Store
from .http import Http
from .pipeline import scan,latest,export

@contextmanager
def scan_lock(store):
    import fcntl
    with (store.directory/'scan.lock').open('a') as f:
        try:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise Blocked('another_scan_is_running') from e
        try:
            from .ledger import recover_locked
            recover_locked(store)
            yield
        finally:
            fcntl.flock(f,fcntl.LOCK_UN)


def run_scan(store,cfg,**kwargs):
    with scan_lock(store):
        result=scan(store,Http(cfg,store),cfg,defer_publication=True,**kwargs)
        if result.get('discovery') and cfg.get('discovery_stream_seconds',0):
            from .ledger import transition
            transition(store,result['attempt'],result['id'],'following')
            from .follow import follow
            report=follow(store,result,cfg)
            store.put('discovery_stream',result['id'],report)
            result={**result,'stream_observation':report}
        from .ledger import publish
        publish(store,result)
        return result


def compact(r):
    fields=['id','mode','duration_seconds','catalog_count','eligible_count','review_counts','quote_attempts','valid_quotes','positive_snapshot_quotes','quote_reasons','trades_this_run','execution_errors','ai']
    if 'stream_observation' in r:
        fields.append('stream_observation')
    return {k:r[k] for k in fields}


def main():
    load_env()
    p=argparse.ArgumentParser(description='Auditable Polymarket implication research. Paper only.')
    p.add_argument('--config',help='JSON overrides for config.json')
    p.add_argument('--data-dir',default='runtime',help='private local SQLite/evidence directory')
    sub=p.add_subparsers(dest='command',required=True)
    q=sub.add_parser('worker',help='bounded local paper-only measurement on a new empty directory')
    q.add_argument('action',choices=['run','report','pause'])
    q.add_argument('--seconds',type=int,default=86400)
    q.add_argument('--period',type=int,default=300)
    q.add_argument('--window',type=int,default=60)
    sub.add_parser('demo',help='fixed synthetic end-to-end paper cycle')
    for cmd in ('scan','run'):
        q=sub.add_parser(cmd)
        q.add_argument('--paper',action='store_true',help='paper execute positive quotes')
        q.add_argument('--diagnostic',action='store_true',help='permit one explicitly negative-edge paper cycle when no positive quote exists')
        q.add_argument('--force',action='store_true',help='refresh catalog despite TTL')
        if cmd=='run':
            q.add_argument('--rounds',type=int,default=0,help='0 runs until Ctrl-C')
            q.add_argument('--interval',type=float,help='seconds between rounds')
    q=sub.add_parser('forward',help='frozen 15-pair continuous public-data study')
    f=q.add_subparsers(dest='forward_action',required=True)
    q=f.add_parser('prepare');q.add_argument('--pairs',type=int,default=15)
    q=f.add_parser('run');q.add_argument('--hours',type=float,default=72);q.add_argument('--interval',type=float,default=10);q.add_argument('--observe-only',action='store_true')
    f.add_parser('status');f.add_parser('stop')
    q=f.add_parser('replay');q.add_argument('--capture',default=str(RESOURCES/'forward_validation_capture.json'))
    q=f.add_parser('inspect');q.add_argument('--pair',required=True);q.add_argument('--tick',type=int)
    q=sub.add_parser('serve');q.add_argument('--port',type=int,default=8765);q.add_argument('--host',default='127.0.0.1');q.add_argument('--read-only',action='store_true')
    q.add_argument('--workbench',action='store_true',help='enable bounded manual public quote research on a local observer')
    q.add_argument('--catalog-dir',type=Path,help='reuse an existing public market index read-only on the local observer')
    q.add_argument('--observe-dir',type=Path,help='open an existing collector database read-only; --data-dir is separate demo storage')
    q.add_argument('--watch',action='store_true',help='start local continuous discovery unless paused in this data directory')
    q=sub.add_parser('export');q.add_argument('--run-id');q.add_argument('--out',default='runtime/export.json');q.add_argument('--demo',action='store_true')
    sub.add_parser('history',help='verify exact BTC extra window using Binance 1m candles')
    sub.add_parser('status')
    q=sub.add_parser('verify-export',help='offline proof, price and cash verification')
    q.add_argument('file',type=Path)
    q=sub.add_parser('paper-settle',help='public read-only outcome check for one simulated trade')
    q.add_argument('trade_id')
    q=sub.add_parser('backup-db',help='copy SQLite to a new directory, excluding external files')
    q.add_argument('destination', type=Path)
    sub.add_parser('journal',help='read-only attempt and request history')
    sub.add_parser('replay-live',help='recalculate published real captures at their saved times; not a live quote')
    q=sub.add_parser('discovery',help='inspect rotating catalog and rule-versioned cross-market queue')
    d=q.add_subparsers(dest='discovery_action',required=True)
    d.add_parser('status')
    q=d.add_parser('journal',help='print a shareable Markdown digest of completed background rounds')
    q.add_argument('--date',help='last Taipei date, defaults to today')
    q.add_argument('--days',type=int,default=7)
    q=d.add_parser('links',help='inspect cross-batch rule references and separately reviewed scopes offline')
    q.add_argument('--id',help='frozen comparison ID, defaults to latest')
    q=d.add_parser('timing',help='replay saved REST times and test skew and reserve sensitivity')
    q.add_argument('--rounds',type=int,default=8)
    q.add_argument('--resample',action='store_true',help='also make paired public book reads while paused')
    q=d.add_parser('compare',help='read a disjoint-title trial or run an explicit foreground study')
    choice=q.add_mutually_exclusive_group()
    choice.add_argument('--prepare',action='store_true',help='refresh a new cohort and freeze the control')
    choice.add_argument('--id',help='read or resume a foreground trial by ID')
    q.add_argument('--limit',type=int,default=1200)
    q.add_argument('--tag-pages',type=int,default=0,help='extra public directory pages per tag, only with --prepare')
    q.add_argument('--max-calls',type=int,default=0,help='explicitly run up to this many remaining Codex slots')
    q=d.add_parser('bridges',help='read cross-domain research, frozen evidence or a local preview')
    group=q.add_mutually_exclusive_group()
    group.add_argument('--key')
    group.add_argument('--date')
    group.add_argument('--preview',action='store_true')
    d.add_parser('shortlist',help='preview diverse saved-rule candidates without model calls')
    q=d.add_parser('daily',help='deduplicated observation report by Taipei day');q.add_argument('--date')
    q=d.add_parser('tick',help='read a saved discovery stream observation by scan ID and one-based tick')
    q.add_argument('--run',required=True)
    q.add_argument('--number',type=int,required=True)
    d.add_parser('recheck',help='archive and withdraw outdated duplicate certificates; no model calls')
    q=d.add_parser('queue');q.add_argument('--status');q.add_argument('--offset',type=int,default=0);q.add_argument('--limit',type=int,default=20)
    q=d.add_parser('inspect');q.add_argument('--key',required=True)
    q=d.add_parser('replay');q.add_argument('--capture',default=str(RESOURCES/'broad_discovery_capture.json'))
    q=d.add_parser('review');q.add_argument('--key',required=True,help='review saved complete rules; model opinions cannot authorize trading')
    q=sub.add_parser('model',help='show live model connection status without credentials')
    q.add_argument('model_action',choices=['status'])
    q=sub.add_parser('stop');q.add_argument('--resume',action='store_true',help='clear paper emergency stop')
    args=p.parse_args();cfg=load_config(args.config)
    if args.command=='worker':
        from .worker import run as measure, report as read_measurement
        try:
            if args.action=='run':
                from .supervision import supervise
                result=measure(args.data_dir,cfg,args.seconds,args.period,args.window,driver=supervise)
            else:
                result=read_measurement(args.data_dir)
                if args.action=='pause':
                    Store(args.data_dir).put('control','watch',False)
                    result['pause_requested']=True
            print(dumps(result,indent=2))
        except (OSError,ValueError) as exc:
            p.exit(2,'Blocked: '+str(exc)+'\n')
        return
    if args.command=='verify-export':
        from .evidence import verify
        try:
            print(dumps(verify(json.loads(args.file.read_text())),indent=2))
        except (OSError,ValueError) as exc:
            p.exit(2,'Blocked: '+str(exc)+'\n')
        return
    if args.command=='backup-db':
        from .ledger import backup
        try:
            print(dumps(backup(args.data_dir,args.destination)))
        except (OSError,ValueError) as exc:
            p.exit(2,'Blocked: '+str(exc)+'\n')
        return
    if args.command=='journal':
        from .ledger import audit
        print(dumps(audit(Store.readonly(args.data_dir)),indent=2))
        return
    if args.command=='serve':
        from .web import serve
        try:
            serve(args.data_dir,cfg,args.port,args.host,args.read_only,args.watch,observe_dir=args.observe_dir,workbench=args.workbench,catalog_dir=args.catalog_dir)
        except (OSError,ValueError) as exc:
            p.exit(2,'Blocked: '+str(exc)+'\n')
        return
    store=Store(Path(args.data_dir)/'demo' if args.command=='demo' or getattr(args,'demo',False) else args.data_dir)
    try:
        if args.command=='paper-settle':
            from .markets import MarketClient
            from .settlement import settle
            with scan_lock(store):
                result=settle(store,MarketClient(Http(cfg,store),store,cfg),args.trade_id)
            print(dumps(result['settlement'],indent=2))
        elif args.command=='model':
            from .audit import Reviewer
            print(dumps(Reviewer(Http(cfg,store),store,cfg).status(),indent=2))
        elif args.command=='discovery':
            from .discovery import report,queue,inspect,replay,recheck
            if args.discovery_action=='journal':
                from .journal import render
                print(render(store,args.date,args.days))
                return
            if args.discovery_action=='links':
                from . import rule_links
                result=rule_links.report(store,args.id)
            elif args.discovery_action=='timing':
                from .timing import diagnostic
                if args.resample:
                    with scan_lock(store):
                        result=diagnostic(store,cfg,args.rounds,True)
                else:
                    result=diagnostic(store,cfg,args.rounds)
            elif args.discovery_action=='compare':
                from . import breadth
                if args.prepare or args.max_calls:
                    with scan_lock(store):
                        result=breadth.foreground(store,cfg,args)
                else:
                    result=breadth.report(store,args.id)
            elif args.discovery_action=='bridges':
                from . import bridges
                from .survey import report as daily
                if args.key:
                    result=bridges.inspect(store,args.key)
                elif args.preview:
                    result=bridges.preview(store,cfg)
                else:
                    result=daily(store,args.date).get('cross_domain',{})
            elif args.discovery_action=='shortlist':
                from .intake import shortlist
                result=shortlist(store)
            elif args.discovery_action=='daily':
                from .survey import report as daily
                result=daily(store,args.date)
            elif args.discovery_action=='status':
                result=report(store)
                latest_id=store.get('latest','run',{}).get('id')
                result['stream_observation']=store.get('discovery_stream',latest_id)
                from .scout import last_day
                result['last_day']=last_day(store)
                result['watch_requested']=store.get('control','watch',False)
                result['watch_transitions']=[dict(at=utc(r['at']),**r['body']) for r in store.timeline('watch')[-8:]]
                result['recent_background_rounds']=[
                    {k:v for k,v in row.items() if k not in ('checks','stream','survey')}
                    | {'covered_seconds':row['stream'].get('covered_seconds',0),
                       'stream_positive':row['stream'].get('positive_pairs',0)}
                    for row in store.all('scout_round',10)]
            elif args.discovery_action=='tick':
                result=store.get('discovery_tick',f'{args.run}/{args.number}')
                if result is None:
                    raise Blocked('unknown_discovery_tick')
                candidates=store.get('run',args.run)['candidates']
                by_id={c['id']:c for c in candidates}
                for row in result['rows']:
                    c=by_id[row['id']]
                    row.update(a=c['a'],b=c['b'],queue_key=c['queue_key'])
            elif args.discovery_action=='recheck':result=recheck(store)
            elif args.discovery_action=='queue':result=queue(store,args.status,args.offset,args.limit)
            elif args.discovery_action=='replay':result=replay(args.capture)
            elif args.discovery_action=='review':
                from .audit import Reviewer
                from .discovery import reviewed
                saved=inspect(store,args.key);a,b=[saved['frozen_markets'][leg] for leg in ('a','b')]
                reviewer=Reviewer(Http(cfg,store),store,cfg)
                answer=reviewer.review(a,b,time.time())
                reviewed(store,saved['candidate'],answer)
                store.event('model-review-'+args.key[:16],'saved_rules_model_review',{'key':args.key,'review':answer,'model_status':reviewer.status()})
                result={'label':'Model review of saved rules; not fresh pricing or an execution certificate','review':answer,'model_status':reviewer.status()}
            else:result=inspect(store,args.key)
            print(dumps(result,indent=2))
        elif args.command=='forward':
            from .forward import prepare,run,report,inspect,replay_capture
            forward_store=Store(Path(args.data_dir)/'forward')
            if args.forward_action=='prepare':
                result=prepare(forward_store,cfg,args.pairs)
            elif args.forward_action=='run':
                result=run(forward_store,cfg,args.hours,args.interval,not args.observe_only)
            elif args.forward_action=='replay':
                result=replay_capture(args.capture,cfg)
            elif args.forward_action=='inspect':
                result=inspect(forward_store,args.pair,args.tick)
            elif args.forward_action=='stop':
                forward_store.put('control','forward_stop',True);result={'stop_requested':True}
            else:
                result=report(forward_store)
            print(dumps(result,indent=2))
        elif args.command=='demo':
            print(dumps(compact(run_scan(store,cfg,demo=True,paper=True)),indent=2))
        elif args.command in ('scan','run'):
            if args.diagnostic and not args.paper:
                raise Blocked('--diagnostic_requires_--paper')
            rounds=1 if args.command=='scan' else args.rounds
            n=0
            while not rounds or n<rounds:
                try:
                    r=run_scan(store,cfg,paper=args.paper,diagnostic=args.diagnostic,force=args.force)
                    print(dumps(compact(r)),flush=True)
                except Blocked as e:
                    print(dumps({'at':utc(),'scan_blocked':str(e),'will_retry':args.command=='run'}),flush=True)
                    if args.command=='scan':
                        return 2
                n+=1
                if args.command=='run' and (not rounds or n<rounds):
                    time.sleep(args.interval if args.interval is not None else cfg['scan_interval_seconds'])
        elif args.command=='export':
            print(export(store,args.out,args.run_id))
        elif args.command=='history':
            from .history import collect
            from .markets import MarketClient
            h=Http(cfg,store);c=MarketClient(h,store,cfg)
            a,b=c.refresh('701496'),c.refresh('1345531')
            print(dumps({k:v for k,v in collect(h,store,a,b).items() if k not in ('parts','daily')},indent=2))
        elif args.command=='replay-live':
            from .replay import replay
            print(dumps(replay(),indent=2))
        elif args.command=='status':
            print(dumps({'scan':store.get('status','scan'),'latest':compact(latest(store)) if latest(store) else None,
                         'accounts':store.accounts(),'paper_trades':len(store.trades()),'emergency_stop':store.get('control','emergency_stop',False)},indent=2))
        elif args.command=='stop':
            store.put('control','emergency_stop',not args.resume)
            print('paper emergency stop '+('cleared' if args.resume else 'enabled'))
    except (Blocked,ValueError) as e:
        p.exit(2,'Blocked: '+str(e)+'\n')
    except KeyboardInterrupt:
        print('\nStopped; SQLite evidence and pagination checkpoints are retained.')
    return 0

if __name__=='__main__':
    raise SystemExit(main())
