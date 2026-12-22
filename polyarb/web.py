from __future__ import annotations
import json
import base64
import hmac
import os
import threading
import time
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from .util import ROOT,Blocked,dumps,dec,utc
from .store import Store
from .pipeline import latest
from .pricing import Book,quote


def serve(directory,cfg,port,host="127.0.0.1",read_only=False,watch=False):
    from .__main__ import run_scan
    directory_root=directory
    password=os.environ.get('DASHBOARD_PASSWORD','')
    username=os.environ.get('DASHBOARD_USER','lab')
    if host not in ('127.0.0.1','localhost','::1') and not password:
        raise Blocked('external_dashboard_requires_DASHBOARD_PASSWORD')
    expected_auth='Basic '+base64.b64encode((username+':'+password).encode()).decode() if password else None
    live=Store(directory);demo=Store(Path(directory)/'demo')
    if not latest(demo):
        run_scan(demo,cfg,demo=True,paper=True)
    from .scout import Scout
    if watch and read_only:
        raise Blocked('read_only_watch_disabled')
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
        def context(self,query):
            mode=query.get('mode',['demo'])[0]
            if mode not in ('demo','live'):
                raise Blocked('invalid_mode')
            store=demo if mode=='demo' else live
            r=latest(store)
            if query.get('run') and (not r or r['id']!=query['run'][0]):
                raise Blocked('snapshot_changed_refresh_to_recalculate')
            return store,r,mode
        def forward_summary(self,mode):
            from .cloud import active_directory
            directory=active_directory(Path(directory_root))
            if mode!='live' or not (directory/'cohort.json').exists():
                return None
            from .forward import report
            return report(Store(directory))
        def deployment_info(self):
            result={'location':os.environ.get('POLYARB_DEPLOYMENT','local'),'read_only':read_only,'authenticated':bool(expected_auth)}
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
                    store,r,mode=self.context(q)
                    if parsed.path=='/api/state':
                        from .audit import Reviewer
                        from .discovery import report as discovery_report
                        with store.snapshot() as view:
                            r=latest(view)
                            self.send(200,{'run':r,'mode':mode,'server_now':utc(),'progress':view.get('status','scan'),
                                'ai_connection':Reviewer(None,store,cfg,allow_live=mode=='live').status(),
                                'discovery_live':discovery_report(view) if r and r.get('discovery') and mode=='live' else None,
                                'forward':self.forward_summary(mode),'last_failure':view.get('status','last_failure'),'trades':view.trades(),'accounts':view.accounts(),
                                'timeline':view.timeline(r['id']) if r else [],'emergency_stop':view.get('control','emergency_stop',False),
                                'deployment':self.deployment_info(),
                                'scout':scout.snapshot() if mode=='live' and scout else None,
                                'data_status':'fixed_synthetic_replay' if mode=='demo' else 'stored_scan_click_scan_to_refresh'})
                    elif parsed.path=='/api/forward':
                        self.send(200,self.forward_summary('live'))
                    elif parsed.path=='/api/discovery/daily':
                        from .survey import report as daily
                        from .breadth import report as comparison
                        from .intake import daily_cap
                        extra={}
                        if mode=='live' and scout and 'date' not in q:
                            extra=dict(comparison=comparison(store) or None,timing=store.get('timing','latest'))
                        self.send(200,{**daily(store,q.get('date',[None])[0]),
                                       **extra,
                                       'codex_daily_cap':daily_cap() if scout and mode=='live' else 0})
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
                        fs=Store(active_directory(Path(directory_root)))
                        tick=int(q['tick'][0]) if q.get('tick') else None
                        self.send(200,inspect(fs,q.get('pair',[''])[0],tick))
                    elif parsed.path=='/api/detail':
                        if not r:
                            raise Blocked('no_run')
                        cid=q.get('id',[''])[0]
                        c=next((c for c in r['candidates'] if c['id']==cid),None)
                        if not c:
                            raise Blocked('candidate_not_found')
                        markets=store.get('run_markets',r['id'])
                        from .timing import gaps
                        self.send(200,{'candidate':c,'a':markets[c['a']],'b':markets[c['b']],
                            'timing':gaps(store,c) if c.get('quote_error') in ('stale_book','asynchronous_books') else None,
                            'books':[store.get('book',key) for key in c.get('book_ids',[])],
                            'plans':[p for p in store.all('plan') if p['candidate_id']==cid]})
                    elif parsed.path=='/api/quote':
                        if not r:
                            raise Blocked('no_run')
                        c=next(c for c in r['candidates'] if c['id']==q.get('id',[''])[0])
                        if c.get('proof_withdrawn'):raise Blocked('saved_relation_proof_withdrawn')
                        markets=store.get('run_markets',r['id']);a,b=markets[c['a']],markets[c['b']]
                        records=[store.get('book',key) for key in c['book_ids']]
                        ba,bb=Book.parse(records[0],a,'no'),Book.parse(records[1],b,'yes')
                        # This is a frozen snapshot calculator, explicitly NOT a
                        # current tradable quote, in both UI modes.
                        when=max(x['received_at'] for x in records)
                        result=quote(a,b,ba,bb,dec(q.get('quantity',['10'])[0]),when,r['config'])
                        self.send(200,{'quote':result,'label':'FROZEN SNAPSHOT CALCULATOR; not a fresh execution quote','sampled_at':utc(when)})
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
            except (Blocked,ValueError,KeyError,StopIteration,TypeError) as e:
                self.send(422,{'error':str(e) or 'invalid_request'})
        def do_POST(self):
            if not self.authenticate():
                return
            if read_only:
                self.send(403,{'error':'dashboard_is_read_only'});return
            # Localhost only plus explicit non-simple header and same-origin
            # check prevent arbitrary websites from triggering scans or changes.
            expected=f'http://127.0.0.1:{port}'
            if self.headers.get('X-Lab-Action')!='1' or self.headers.get('Origin',expected) not in (expected,f'http://localhost:{port}'):
                self.send(403,{'error':'same_origin_action_required'});return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if length>4096:
                    raise Blocked('request_too_large')
                body=json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(body,dict):
                    raise Blocked('object_required')
                if self.path=='/api/watch':
                    origin='dashboard' if body.get('source')=='dashboard' else 'local_api'
                    scout.set_enabled(body.get('enabled'),source=origin)
                    self.send(200,scout.snapshot())
                elif self.path=='/api/scan':
                    status=scout.snapshot()
                    if status['enabled'] or status['pausing']:
                        self.send(409,{'error':'pause_watch_before_manual_scan'});return
                    if live.get('status','scan',{}).get('running'):
                        self.send(409,{'error':'scan_already_running'});return
                    # Claim immediately so double clicks cannot spawn unbounded jobs.
                    live.put('status','scan',{'running':True,'stage':'queued','started_at':utc()})
                    def job():
                        try:
                            run_scan(live,cfg,paper=True,diagnostic=False,force=True)
                        except Exception as e:
                            live.put('status','last_failure',{'at':utc(),'error':str(e)[:300]})
                        finally:
                            live.put('status','scan',{'running':False,'finished_at':utc()})
                    threading.Thread(target=job,daemon=True).start()
                    self.send(202,{'queued':True,'paper_only':True})
                elif self.path=='/api/stop':
                    live.put('control','emergency_stop',bool(body.get('enabled',True)))
                    self.send(200,{'emergency_stop':live.get('control','emergency_stop')})
                else:
                    self.send(404,{'error':'not_found'})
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
