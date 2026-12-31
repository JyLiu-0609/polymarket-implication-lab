from __future__ import annotations
import json
import math
import base64
import hmac
import os
import re
import sqlite3
import threading
import time
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from .util import Blocked,dumps,dec,epoch,utc,digest
from .store import Store
from .pipeline import latest
from .pricing import Book,quote


def snapshot_version(run,candidate,markets):
    """A legacy observer may replace a candidate without changing its run ID."""
    return digest([run['id'],candidate,run.get('config'),markets[candidate['a']],markets[candidate['b']]])


def decision_time(candidate,books):
    """Check the captured decision, including both legs of pre-ledger curves."""
    try:
        best = candidate['curve']['best']
        if len(books)!=2 or any(isinstance(best['age_'+k],bool) for k in 'ab'):
            raise Blocked('saved_quote_time_unknown')
        times = [book.exchange + float(best['age_'+side]) for side,book in zip('ab',books)]
        if not all(math.isfinite(t) for t in times) or abs(times[1]-times[0])>1e-6:
            raise Blocked('saved_quote_time_mismatch')
        at = times[0]
        method = 'two_recorded_ages'
        if candidate.get('decision_at') is not None:
            at = epoch(candidate['decision_at'])
            method = 'decision_at'
        if candidate.get('stream_tick') is not None or 'stream_checked_at' in candidate:
            if abs(epoch(candidate['stream_checked_at'])-at)>1e-6:
                raise Blocked('saved_quote_time_mismatch')
            if method!='decision_at':
                method='stream_tick_and_ages'
        if any(abs(at-t)>1e-6 for t in times):
            raise Blocked('saved_quote_time_mismatch')
        return at,method
    except Blocked:
        raise
    except (ValueError,AttributeError,TypeError,KeyError,OverflowError):
        raise Blocked('saved_quote_time_unknown') from None


def book_time(value):
    if isinstance(value, bool):
        return None
    try:
        return utc(epoch(value))
    except (Blocked, OverflowError, OSError, ValueError):
        return None


def catalog_path(storage,observe_dir,catalog_dir):
    from .market_catalog import FILE
    if catalog_dir is None:
        return storage/FILE
    if observe_dir is None or Path(catalog_dir).is_symlink():
        raise Blocked('external_catalog_requires_observer')
    base=Path(catalog_dir).resolve()
    source=Path(observe_dir).resolve()
    if base.is_relative_to(source) or source.is_relative_to(base):
        raise Blocked('observer_requires_separate_catalog')
    index=base/FILE
    if index.is_symlink() or not index.is_file():
        raise Blocked('market_index_not_ready')
    return index


def serve(directory,cfg,port,host="127.0.0.1",read_only=False,watch=False,*,observe_dir=None,workbench=False,catalog_dir=None):
    from .__main__ import run_scan
    from .ledger import code_version
    observer = observe_dir is not None
    storage = Path(directory).resolve()
    directory_root = Path(observe_dir).resolve() if observer else storage
    if observer:
        if host not in ('127.0.0.1','localhost','::1'):
            raise Blocked('observer_requires_loopback')
        if storage.is_relative_to(directory_root) or directory_root.is_relative_to(storage):
            raise Blocked('observer_requires_separate_demo_storage')
        demo_path = (storage/'demo').resolve()
        if not demo_path.is_relative_to(storage) or (demo_path/'lab.sqlite3').is_symlink():
            raise Blocked('observer_requires_separate_demo_storage')
        if not (directory_root/'lab.sqlite3').is_file():
            raise Blocked('collector_database_not_found')
        read_only = True
    if catalog_dir is not None:
        catalog_path(storage,observe_dir,catalog_dir)
    if workbench and (not observer or os.environ.get('POLYARB_DEPLOYMENT','local')!='local'):
        raise Blocked('workbench_requires_local_observer')
    if watch and read_only:
        raise Blocked('read_only_watch_disabled')
    build = code_version()
    password=os.environ.get('DASHBOARD_PASSWORD','')
    username=os.environ.get('DASHBOARD_USER','lab')
    if host not in ('127.0.0.1','localhost','::1') and not password:
        raise Blocked('external_dashboard_requires_DASHBOARD_PASSWORD')
    expected_auth='Basic '+base64.b64encode((username+':'+password).encode()).decode() if password else None
    live=Store.readonly(directory_root) if observer else Store(storage)
    if observer:
        with live.connect() as db:
            db.execute('SELECT kind FROM objects LIMIT 1').fetchone()
    demo=Store(storage/'demo')
    if not latest(demo):
        run_scan(demo,cfg,demo=True,paper=True)
    from .scout import Scout
    control_lock = threading.Lock()
    workbench_lock=threading.Lock()
    clock_lock=threading.Lock()
    workbench_last=float('-inf')
    if workbench:
        from .workbench import History, inputs, public_client, sample, study_view
        workbench_history=History(storage/'workbench.sqlite3')

    def dashboard_run(store, mode, run_id=None):
        return validate_run(latest(store,run_id=run_id),mode)

    def validate_run(run,mode):
        expected = 'SYNTHETIC_DEMO' if mode=='demo' else 'LIVE_PUBLIC_DATA_PAPER_ONLY'
        if run and run.get('mode')!=expected:
            raise Blocked('dashboard_data_mode_mismatch')
        return run

    class Handler(BaseHTTPRequestHandler):
        def send(self,status,value,content_type='application/json; charset=utf-8'):
            body=value if isinstance(value,bytes) else dumps(value).encode()
            self.send_response(status)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass
        def authenticate(self):
            if expected_auth is None or hmac.compare_digest(self.headers.get('Authorization','').encode(),expected_auth.encode()):
                return True
            self.send_response(401)
            self.send_header('WWW-Authenticate','Basic realm="Implication Lab", charset="UTF-8"')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length','0')
            self.end_headers()
            return False
        def log_message(self,fmt,*args):
            pass
        def context(self,query,load_run=True,retained=False):
            mode=query.get('mode',['demo'])[0]
            if mode not in ('demo','live'):
                raise Blocked('invalid_mode')
            store=demo if mode=='demo' else live
            selected=query.get('run',[None])[0]
            r=dashboard_run(store,mode,selected if retained else None) if load_run or selected else None
            if selected and (not r or r['id']!=selected):
                reason='snapshot_no_longer_retained' if retained else 'snapshot_changed_refresh_to_recalculate'
                raise Blocked(reason)
            return store,r,mode
        def forward_summary(self,mode):
            from .cloud import active_directory
            directory=active_directory(Path(directory_root))
            if mode!='live' or not (directory/'cohort.json').exists():
                return None
            from .forward import report
            return report(Store.readonly(directory) if read_only else Store(directory))
        def deployment_info(self):
            result={'location':os.environ.get('POLYARB_DEPLOYMENT','local'),'read_only':read_only,
                    'observer':observer,'queue_challenges':observer,'review_window':observer,'price_paths':observer,'pool_search':observer,
                    'admission':observer and (storage/'admission.sqlite3').is_file(),
                    'prerequisites':observer,'components':observer,'domain_outcomes':observer,'deadline_windows':observer,
                    'repeat_books':bool(workbench and observer),'follow_selection':observer,'follow_clocks':observer,'archive_replay':bool(workbench and observer),
                    'cost_receipts':bool(observer and workbench),
                    'rule_comparison':bool(observer and workbench),'authenticated':bool(expected_auth),'api_version':3,'code_id':build}
            path=Path(directory_root)/'cloud_status.json'
            if path.exists():
                value=json.loads(path.read_text())
                result.update(collector_state=value.get('state'),error=value.get('error'))
            return result
        def do_GET(self):
            parsed=urlparse(self.path);q=parse_qs(parsed.query)
            if parsed.path=='/healthz':
                self.send(200,{'service':'implication-lab','status':'up','paper_only':True});return
            if not self.authenticate():
                return
            try:
                if parsed.path.startswith('/api/'):
                    store,r,mode=self.context(q,parsed.path not in (
                        '/api/state','/api/research/price-paths','/api/research/follow','/api/research/follow-cost','/api/research/reviews','/api/discovery/daily','/api/discovery/day','/api/discovery/queue',
                        '/api/discovery/links','/api/discovery/bridge','/api/discovery/detail','/api/discovery/coverage',
                        '/api/research/markets','/api/research/candidates','/api/research/overview','/api/research/workbench',
                        '/api/forward','/api/forward/detail','/api/evidence'),
                        retained=parsed.path in ('/api/detail','/api/quote','/api/discovery/events'))
                    if parsed.path=='/api/state':
                        from .audit import Reviewer
                        from .discovery import report as discovery_report
                        with store.snapshot() as view:
                            with view.connect() as db:
                                row=db.execute("SELECT body,updated FROM objects WHERE kind='latest' AND key='run'").fetchone()
                                pointer=json.loads(row['body']) if row else None
                                rid=pointer['id'] if pointer else ''
                                observed=db.execute("""SELECT updated FROM objects WHERE kind='run' AND key=?
                                    UNION ALL SELECT updated FROM scout_cache WHERE kind='run' AND key=?
                                    LIMIT 1""",(rid,rid)).fetchone()
                                token_time=observed['updated'] if observed else 0
                                # A backend or workbench switch can change available
                                # controls without changing the collector's latest run.
                                revision=f"{rid}:{token_time}:{row['updated'] if row else 0}:{build}:{int(bool(workbench))}"
                                marker=db.execute("SELECT body,updated FROM objects WHERE kind='status' AND key='scan'").fetchone()
                            requested_revision=q.get('revision',[None])[0]
                            unchanged=observer and requested_revision==revision
                            if unchanged:
                                r=validate_run(view.get('run',pointer['id']),mode) if pointer else None
                            else:
                                r=dashboard_run(view,mode)
                            progress=json.loads(marker['body']) if marker else None
                            from .observation_window import quote_stage
                            stage,follow_at=quote_stage(view,r) if mode=='live' else (None,None)
                            published=r.get('published_at') if r else None
                            completed=r.get('finished_at') if r else None
                            book=view.get('connection','last_book_success') if mode=='live' else None
                            book=book if isinstance(book,dict) else {}
                            now=time.time()
                            scan_age=max(0,now-epoch(published or completed)) if published or completed else None
                            control_reason=('collector_owned_elsewhere' if observer else 'dashboard_is_read_only'
                                            if read_only else None)
                            payload=dict(mode=mode,revision=revision,unchanged=unchanged,server_now=utc(now),progress=progress,
                                source={'kind':'synthetic_demo' if mode=='demo' else 'collector_database'
                                               if observer else 'local_database',
                                        'last_success':published or completed,'snapshot_at':completed,
                                        'quote_stage':stage,'follow_finished_at':follow_at,
                                        'published_at':published,'catalog_at':r.get('catalog_at') if r else None,
                                        'run_id':r.get('id') if r else None,'age_seconds':scan_age,
                                        'book_receipt_at':book_time(book.get('at')),
                                        'book_exchange_at':book_time(book.get('latest_exchange_at')),
                                        'stale':scan_age>300 if scan_age is not None and mode=='live' else None,
                                        'progress_at':utc(marker['updated']) if marker else None,
                                        'progress_recent':0<=now-marker['updated']<=300 if marker and mode=='live' else None,
                                        'watch_requested':view.get('control','watch') if mode=='live' else None},
                                last_failure=view.get('status','last_failure'),
                                emergency_stop=view.get('control','emergency_stop',False),
                                scout=scout.snapshot() if mode=='live' and scout else None)
                            if not unchanged:
                                payload.update(run=r,
                                    ai_connection=Reviewer(None,store,cfg,allow_live=mode=='live' and not read_only).status(),
                                    actions={'scan':mode=='live' and not read_only,'watch':mode=='live' and not read_only,
                                             'reason':control_reason,'refresh':True,
                                             **({'workbench':True} if workbench and mode=='live' else {})},
                                    discovery_live=(r['discovery'] if observer else discovery_report(view))
                                        if r and r.get('discovery') and mode=='live' else None,
                                    forward=self.forward_summary(mode),trades=view.trades(),accounts=view.accounts(),
                                    timeline=view.timeline(r['id']) if r else [],deployment=self.deployment_info(),
                                    data_status='fixed_synthetic_replay' if mode=='demo' else 'stored_public_market_observations')
                        self.send(200,payload)
                    elif parsed.path=='/api/research/workbench':
                        if not workbench or mode!='live':
                            raise Blocked('workbench_requires_live_local_observer')
                        q=parse_qs(parsed.query,keep_blank_values=True)
                        ident=q.get('id',[None])[0]
                        if 'repeats' in q or 'revision' in q:
                            from .repeat_books import history,original
                            base={'mode':['live'],'repeats':['1']}
                            rev=q.get('revision',[None])[0]
                            if q==base:
                                self.send(200,history(workbench_history))
                            elif ident and rev and q==dict(base,id=[ident],revision=[rev]):
                                self.send(200,study_view(original(workbench_history,ident,rev)))
                            else:
                                raise Blocked('invalid_workbench_history_query')
                        elif 'compare' in q:
                            if (q['compare']!=['1'] or len(q.get('id',[]))!=1 or not ident
                                    or len(q.get('nomination',[]))>1 or 'reprice' in q):
                                raise Blocked('invalid_workbench_history_query')
                            from .rule_comparison import compare
                            from .market_catalog import FILE, connection
                            saved=workbench_history.read(ident)
                            nomination=q.get('nomination',[None])[0]
                            if 'deadline_context' in saved:
                                result=compare(None,saved,nomination)
                            else:
                                with connection(catalog_path(storage,observe_dir,catalog_dir),readonly=True) as index:
                                    result=compare(index,saved,nomination)
                            self.send(200,result)
                        elif 'reprice' in q:
                            if len(q['reprice']) != 1 or len(q.get('id',[])) != 1:
                                raise Blocked('invalid_workbench_history_query')
                            self.send(200,workbench_history.reprice(ident,q['reprice'][0]))
                        elif ident is None and q.get('archive',['0'])[0]=='1':
                            priced=q.get('priced',['0'])
                            if priced not in (['0'],['1']):
                                raise Blocked('invalid_workbench_history_query')
                            self.send(200,workbench_history.browse(q.get('q',[''])[0].strip(),
                                      int(q.get('page',['0'])[0]),priced_only=priced==['1']))
                        else:
                            self.send(200,study_view(workbench_history.read(ident,include_replay=True)))
                    elif parsed.path=='/api/forward':
                        self.send(200,self.forward_summary('live'))
                    elif parsed.path=='/api/research/price-paths':
                        if mode!='live' or not observer:
                            raise Blocked('coverage_requires_live_source')
                        from .price_paths import history
                        if len(q.get('date',[]))!=1 or q.get('days') not in (['1'],['4']):
                            raise Blocked('invalid_price_period')
                        self.send(200,history(store,q['date'][0],int(q['days'][0])))
                    elif parsed.path=='/api/research/reviews':
                        if mode!='live' or not observer:
                            raise Blocked('coverage_requires_live_source')
                        from .review_window import read_history
                        self.send(200,read_history(store))
                    elif parsed.path=='/api/research/follow-cost':
                        if mode!='live' or not observer or not workbench:
                            raise Blocked('workbench_requires_live_local_observer')
                        from .receipt import capture, verify
                        parts=parse_qs(parsed.query,keep_blank_values=True)
                        required={'mode','round','candidate','pin'}
                        if (set(parts) not in (required,required|{'quantity'})
                                or any(len(v)!=1 for v in parts.values())
                                or not re.fullmatch('live-[0-9a-f]{12}',parts['round'][0])
                                or not re.fullmatch('[0-9a-f]{16}',parts['candidate'][0])
                                or not re.fullmatch('[0-9a-f]{64}',parts['pin'][0])):
                            raise Blocked('invalid_saved_price')
                        pin=parts['pin'][0]
                        data=capture(store,parts['round'][0],parts['candidate'][0],pin)
                        if 'quantity' in parts:
                            self.send(200,dict(pin=pin,result=verify(data,parts['quantity'][0])))
                        else:
                            # Preserve the original JSON number representations across a JS download.
                            self.send(200,dict(pin=pin,file=dumps(data)))
                    elif parsed.path=='/api/research/deadline-windows':
                        if not observer or parse_qs(parsed.query,keep_blank_values=True)!={'mode':['live']}:
                            raise Blocked('research_explorer_requires_live_observer')
                        from .market_catalog import FILE, connection as catalog_connection
                        from .deadline_windows import scan as scan_deadlines
                        with catalog_connection(catalog_path(storage,observe_dir,catalog_dir),readonly=True) as index:
                            result=scan_deadlines(index)
                        self.send(200,result)
                    elif parsed.path=='/api/research/domain-outcomes':
                        if mode!='live' or not observer:
                            raise Blocked('research_explorer_requires_live_observer')
                        from .market_catalog import FILE, connection as catalog_connection
                        from .domain_outcomes import study
                        with catalog_connection(catalog_path(storage,observe_dir,catalog_dir),readonly=True) as index:
                            result=study(index)
                        self.send(200,result)
                    elif parsed.path=='/api/research/follow':
                        if mode!='live' or not observer:
                            raise Blocked('coverage_requires_live_source')
                        from .observation_window import read_rounds
                        parts=parse_qs(parsed.query,keep_blank_values=True)
                        if parts=={'mode':['live']}:
                            self.send(200,read_rounds(store))
                        else:
                            if (set(parts)!={'mode','round','pin'} or any(len(x)!=1 for x in parts.values())
                                    or not re.fullmatch('live-[0-9a-f]{12}',parts['round'][0])
                                    or not re.fullmatch('[a-f0-9]{64}',parts['pin'][0])):
                                raise Blocked('invalid_follow_clock_query')
                            from .follow_clocks import replay
                            rid,pin=parts['round'][0],parts['pin'][0]
                            if not clock_lock.acquire(blocking=False):
                                raise Blocked('follow_clock_read_busy')
                            try:
                                detail=replay(store,rid,pin)
                            finally:
                                clock_lock.release()
                            self.send(200,dict(detail,run=rid,pin=pin))
                    elif parsed.path in ('/api/research/markets','/api/research/candidates','/api/research/overview'):
                        # The source store stays query-only. The separately owned market index
                        # also opens read-only and must already have been built by the operator.
                        if mode!='live' or not observer:
                            raise Blocked('research_explorer_requires_live_observer')
                        from .market_catalog import FILE, connection as catalog_connection
                        from .research_explorer import candidate_list, market_list, nominations, overview
                        def param(key,default=''):
                            return q.get(key,[default])[0]
                        query=dict(search=param('q'),category=param('category'),status=param('status'),page=int(param('page','0')))
                        with store.snapshot() as view,view.connect() as db:
                            if parsed.path=='/api/research/markets' and param('feed')=='pool':
                                from .research_explorer import pool_list
                                result=pool_list(db,**query,market_id=param('id') or None,expected=param('version'))
                            elif parsed.path=='/api/research/candidates' and param('source') in ('equity','equity_periods'):
                                from .equity_research import explore
                                with catalog_connection(catalog_path(storage,observe_dir,catalog_dir),readonly=True) as index:
                                    result=explore(index,**query,key=param('id') or None,observer=db,
                                                   periods=param('source')=='equity_periods')
                            elif parsed.path=='/api/research/candidates' and param('source')=='admission':
                                from .admission import FILE as audit_file, search
                                if not (storage/audit_file).is_file() or (storage/audit_file).is_symlink():
                                    raise Blocked('missing_admission_snapshot')
                                with catalog_connection(storage/audit_file,readonly=True) as archive:
                                    result=search(archive,**query,key=param('id') or None,stage=param('stage'))
                            elif parsed.path=='/api/research/candidates' and param('source') not in ('offline','challenges','prerequisites','frontier'):
                                result=candidate_list(db,**query,market_id=param('market') or None,
                                                      key=param('id') or None,pending=param('pending'))
                            else:
                                with catalog_connection(catalog_path(storage,observe_dir,catalog_dir),readonly=True) as index:
                                    if parsed.path=='/api/research/candidates':
                                        result=nominations(index,**query,key=param('id') or None,
                                                           challenges=param('source')=='challenges',
                                                           prerequisites=param('source')=='prerequisites',
                                                           observer=view,frontier=param('source')=='frontier',
                                                           expected_batch=param('batch'))
                                    elif parsed.path=='/api/research/markets':
                                        result=market_list(index,**query,market_id=param('id') or None,feed=param('feed','retained'),expected=param('version'))
                                    else:
                                        from .survey import report
                                        day=report(view,activity=True)
                                        daily={k:day.get(k) for k in ('date','rounds','new_markets','first','first_priced',
                                              'request_quality','new_groups','attempts','repeats','valid_requests','positive','by_topic','blocked_requests',
                                              'codex_calls','codex_nominated','codex_reviews','codex_verdicts')}
                                        result=overview(index,db,dashboard_run(view,mode),daily)
                            if parsed.path=='/api/research/markets' and result.get('boundary'):
                                from .research_explorer import link_reviews
                                link_reviews(db,result)
                        self.send(200,result)
                    elif parsed.path=='/api/discovery/events':
                        if mode!='live':
                            raise Blocked('coverage_requires_live_source')
                        from .coverage import browse_events
                        with store.snapshot() as view:
                            self.send(200,browse_events(view,dashboard_run(view,mode,r['id']) if r else None,
                                q.get('sector',[''])[0],q.get('q',[''])[0],q.get('event',[None])[0]))
                    elif parsed.path=='/api/discovery/coverage':
                        if mode!='live':
                            raise Blocked('coverage_requires_live_source')
                        from .coverage import report
                        with store.snapshot() as view:
                            self.send(200,report(view,dashboard_run(view,mode)))
                    elif parsed.path=='/api/discovery/daily':
                        from .survey import report as daily
                        from .breadth import report as comparison
                        from .intake import daily_cap
                        extra={}
                        if mode=='live' and (scout or observer) and 'date' not in q:
                            extra=dict(comparison=comparison(store) or None,timing=store.get('timing','latest'))
                        self.send(200,{**daily(store,q.get('date',[None])[0],activity=True),
                                       **extra,'codex_daily_cap':daily_cap() if scout and mode=='live' else None})
                    elif parsed.path=='/api/discovery/links':
                        from .rule_links import report as links
                        self.send(200,links(store,q.get('id',[None])[0],include_rules=True))
                    elif parsed.path=='/api/discovery/bridge':
                        from .bridges import inspect
                        self.send(200,inspect(store,q.get('key',[''])[0]))
                    elif parsed.path=='/api/discovery/day':
                        from .scout import last_day
                        self.send(200,last_day(store))
                    elif parsed.path=='/api/discovery/queue':
                        from .discovery import queue
                        self.send(200,queue(store,q.get('status',[None])[0],int(q.get('offset',['0'])[0]),int(q.get('limit',['20'])[0])))
                    elif parsed.path=='/api/discovery/detail':
                        from .discovery import inspect
                        self.send(200,inspect(store,q.get('key',[''])[0]))
                    elif parsed.path=='/api/forward/detail':
                        from .cloud import active_directory
                        from .forward import inspect
                        forward_dir=active_directory(Path(directory_root))
                        if not (forward_dir/'cohort.json').is_file():
                            raise Blocked('forward_study_unavailable')
                        fs=Store.readonly(forward_dir)
                        tick=int(q['tick'][0]) if q.get('tick') else None
                        self.send(200,inspect(fs,q.get('pair',[''])[0],tick))
                    elif parsed.path=='/api/detail':
                        if not r:
                            raise Blocked('no_run')
                        cid=q.get('id',[''])[0]
                        c=next((c for c in r['candidates'] if c['id']==cid),None)
                        if not c:
                            raise Blocked('candidate_not_found')
                        markets=store.get('run_markets',r['id'],{})
                        if c['a'] not in markets or c['b'] not in markets:
                            raise Blocked('saved_market_evidence_unavailable')
                        extra={}
                        if 'review_key' in q:
                            from .markets import rule_hash
                            key=digest([c['a'],c['b'],rule_hash(markets[c['a']]),rule_hash(markets[c['b']])])
                            if (q['review_key']!=[key] or c.get('queue_key')!=key
                                    or q.get('run')!=[r['id']] or c.get('proof_withdrawn')):
                                raise Blocked('saved_review_changed')
                            from .timing import rest_capacity
                            if 'first_quote' in c:
                                extra['rest_capacity']=rest_capacity(store,c,markets,r.get('config'))
                            from .review_window import deadline_detail
                            extra['deadline_hint']=deadline_detail(markets[c['a']],markets[c['b']])
                        from .timing import gaps
                        self.send(200,{**extra,'run_id':r['id'],'version':snapshot_version(r,c,markets),'candidate':c,'a':markets[c['a']],'b':markets[c['b']],
                            'timing':gaps(store,c,markets,r.get('config')) if c.get('quote_error') in ('stale_book','asynchronous_books','request_latency_exceeded') else None,
                            'books':[store.get('book',key) for key in c.get('book_ids',[])],
                            'plans':[p for p in store.all('plan') if p['candidate_id']==cid]})
                    elif parsed.path=='/api/quote':
                        if not r:
                            raise Blocked('no_run')
                        c=next((c for c in r['candidates'] if c['id']==q.get('id',[''])[0]),None)
                        if not c:
                            raise Blocked('candidate_not_found')
                        if c.get('proof_withdrawn'):
                            raise Blocked('saved_relation_proof_withdrawn')
                        markets=store.get('run_markets',r['id'],{})
                        if c['a'] not in markets or c['b'] not in markets:
                            raise Blocked('saved_market_evidence_unavailable')
                        a,b=markets[c['a']],markets[c['b']]
                        version=snapshot_version(r,c,markets)
                        if 'version' in q and q['version']!=[version]:
                            raise Blocked('saved_quote_changed')
                        records=[store.get('book',key) for key in c.get('book_ids',[])]
                        # This is a frozen snapshot calculator, explicitly NOT a
                        # current tradable quote, in both UI modes.
                        if len(records)!=2 or any(record is None for record in records):
                            raise Blocked('saved_book_unavailable')
                        ba,bb=Book.parse(records[0],a,'no'),Book.parse(records[1],b,'yes')
                        if ([digest(x) for x in records]!=c['book_ids']
                                or [ba.snapshot_id,bb.snapshot_id]!=c['book_ids']
                                or [c.get('curve',{}).get('best',{}).get('snapshot_'+k) for k in 'ab']!=c['book_ids']):
                            raise Blocked('saved_book_changed')
                        when,source=decision_time(c,(ba,bb))
                        result=quote(a,b,ba,bb,dec(q.get('quantity',['10'])[0]),when,r['config'])
                        self.send(200,{'quote':result,'version':version,'time_source':source,'label':'FROZEN SNAPSHOT CALCULATOR; not a fresh execution quote','sampled_at':utc(when)})
                    elif parsed.path=='/api/export':
                        if not r:
                            raise Blocked('no_run')
                        trades=store.trades()
                        ids={key for c in r['candidates'] for key in c.get('book_ids',[])}
                        ids.update(t[k] for t in trades for k in ('execution_snapshot_a','execution_snapshot_b') if t.get(k))
                        self.send(200,{'run':r,'markets':store.get('run_markets',r['id']),'timeline':store.timeline(r['id']),
                                       'trades':trades,'accounts':store.accounts(),'books':{key:store.get('book',key) for key in ids}})
                    elif parsed.path=='/api/evidence':
                        kind=q.get('kind',['book'])[0]
                        if kind not in ('book','market'):
                            raise Blocked('unsupported_evidence_kind')
                        value=store.get(kind,q.get('id',[''])[0])
                        if value is None:
                            raise Blocked('evidence_not_found')
                        self.send(200,value)
                    else:
                        self.send(404,{'error':'not_found'})
                else:
                    name={'/':'index.html','/app.js':'app.js','/style.css':'style.css'}.get(parsed.path)
                    if not name:
                        self.send(404,{'error':'not_found'});return
                    content=(Path(__file__).resolve().parent/'static'/name).read_bytes()
                    typ={'html':'text/html','css':'text/css','js':'text/javascript'}[name.rsplit('.',1)[1]]
                    self.send(200,content,typ+'; charset=utf-8')
            except sqlite3.Error as e:
                print(f'Orbit {parsed.path}: database read failed ({type(e).__name__})',flush=True)
                self.send(503,{'error':'research_database_unavailable'})
            except (Blocked,ValueError,KeyError,StopIteration,TypeError) as e:
                self.send(422,{'error':str(e) or 'invalid_request'})
        def do_POST(self):
            nonlocal workbench_last
            uses_workbench=self.path=='/api/research/workbench'
            if not self.authenticate():
                return
            if read_only and not (workbench and uses_workbench):
                self.send(403,{'error':'collector_owned_elsewhere' if observer else 'dashboard_is_read_only'});return
            # Localhost only plus explicit non-simple header and same-origin
            # check prevent arbitrary websites from triggering scans or changes.
            expected=f'http://127.0.0.1:{port}'
            if self.headers.get('X-Lab-Action')!='1' or self.headers.get('Origin',expected) not in (expected,f'http://localhost:{port}'):
                self.send(403,{'error':'same_origin_action_required'});return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<=length<=4096:
                    raise Blocked('request_too_large')
                body=json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(body,dict):
                    raise Blocked('object_required')
                if uses_workbench:
                    origins=(expected,f'http://localhost:{port}')
                    if (not workbench or self.headers.get('Origin') not in origins
                            or self.headers.get('Host') not in tuple(url[7:] for url in origins)
                            or body.get('mode')!='live'):
                        self.send(403,{'error':'workbench_requires_live_local_observer'});return
                    a,b,quantity=inputs(body,cfg)
                    rules_only=body.get('rules_only',False)
                    synchronize=body.get('synchronize',False)
                    compare_push=body.get('compare_push',False)
                    if type(synchronize) is not bool or type(compare_push) is not bool or compare_push and not synchronize:
                        raise Blocked('invalid_workbench_sync')
                    if type(rules_only) is not bool or rules_only and synchronize:
                        raise Blocked('invalid_workbench_rule_only')
                    if 'deadline_pin' in body and (not rules_only or not isinstance(body['deadline_pin'],str)
                            or not re.fullmatch(r'[0-9a-f]{64}',body['deadline_pin'])):
                        raise Blocked('invalid_deadline_reference')
                    watch=None
                    if synchronize:
                        from functools import partial
                        from .workbench_watch import watch_public_pair
                        watch=partial(watch_public_pair,retain_trace=compare_push)
                    if not workbench_lock.acquire(blocking=False):
                        self.send(409,{'error':'workbench_request_in_progress'});return
                    try:
                        now=time.monotonic()
                        if now-workbench_last<5:
                            self.send(429,{'error':'workbench_request_cooldown'});return
                        if live.get('control','emergency_stop',False):
                            self.send(409,{'error':'emergency_stop'});return
                        ref=None
                        if 'deadline_pin' in body:
                            from .market_catalog import FILE, connection
                            from .deadline_windows import freeze
                            with connection(catalog_path(storage,observe_dir,catalog_dir),readonly=True) as db:
                                ref=freeze(db,a,b,body['deadline_pin'],time.time())
                        workbench_last=now
                        def stopped():
                            return live.get('control','emergency_stop',False)
                        result=sample(a,b,quantity,cfg,public_client(cfg,stopped=stopped),
                                      watch=watch,compare_push=compare_push,stopped=stopped,rules_only=rules_only)
                        if ref is not None:
                            result['deadline_context']=ref
                        workbench_history.save(result)
                    finally:
                        workbench_lock.release()
                    self.send(200,study_view(result))
                elif self.path=='/api/watch':
                    origin='dashboard' if body.get('source')=='dashboard' else 'local_api'
                    with control_lock:
                        if (body.get('enabled') is True and not scout.snapshot()['enabled']
                                and live.get('status','scan',{}).get('running')):
                            self.send(409,{'error':'scan_already_running'});return
                        scout.set_enabled(body.get('enabled'),source=origin)
                        self.send(200,scout.snapshot())
                elif self.path=='/api/scan':
                    with control_lock:
                        status=scout.snapshot()
                        if status['enabled'] or status['pausing']:
                            self.send(409,{'error':'pause_watch_before_manual_scan'});return
                        if live.get('status','scan',{}).get('running'):
                            self.send(409,{'error':'scan_already_running'});return
                        # Claim immediately so double clicks cannot spawn unbounded jobs.
                        live.put('status','scan',{'running':True,'stage':'queued','started_at':utc()})
                        def job():
                            try:
                                run_scan(live,{**cfg,'model_call_limit':0},paper=False,diagnostic=False,force=True)
                            except Exception as e:
                                live.put('status','last_failure',{'at':utc(),'error':str(e)[:300]})
                            finally:
                                live.put('status','scan',{'running':False,'finished_at':utc()})
                        threading.Thread(target=job,daemon=True).start()
                    self.send(202,{'queued':True,'paper_only':True,'places_paper_orders':False})
                elif self.path=='/api/stop':
                    live.put('control','emergency_stop',bool(body.get('enabled',True)))
                    self.send(200,{'emergency_stop':live.get('control','emergency_stop')})
                else:
                    self.send(404,{'error':'not_found'})
            except sqlite3.Error:
                self.send(503,{'error':'research_database_unavailable'})
            except (ValueError,Blocked) as e:
                self.send(422,{'error':str(e)})
    server=ThreadingHTTPServer((host,port),Handler)
    scout=None if read_only else Scout(live,cfg,watch)
    if scout:
        scout.thread.start()
    print(f'Implication Lab: http://{host}:{port} — paper trading only',flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if scout:
            scout.close()
        server.server_close()
