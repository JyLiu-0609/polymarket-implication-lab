from __future__ import annotations
import json
import threading
import time
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from .util import ROOT,Blocked,dumps,dec,utc
from .store import Store
from .pipeline import latest
from .pricing import Book,quote


def serve(directory,cfg,port):
    from .__main__ import run_scan
    directory_root=directory
    live=Store(directory);demo=Store(Path(directory)/'demo')
    if not latest(demo):
        run_scan(demo,cfg,demo=True,paper=True)
    class Handler(BaseHTTPRequestHandler):
        def send(self,status,value,content_type='application/json; charset=utf-8'):
            body=value if isinstance(value,bytes) else dumps(value).encode()
            self.send_response(status)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers();self.wfile.write(body)
        def log_message(self,fmt,*args):
            pass
        def context(self,query):
            mode=query.get('mode',['demo'])[0]
            if mode not in ('demo','live'):
                raise Blocked('invalid_mode')
            store=demo if mode=='demo' else live
            return store,latest(store),mode
        def forward_summary(self,mode):
            directory=Path(directory_root)/'forward'
            if mode!='live' or not (directory/'cohort.json').exists():
                return None
            from .forward import report
            return report(Store(directory))
        def do_GET(self):
            parsed=urlparse(self.path);q=parse_qs(parsed.query)
            try:
                if parsed.path.startswith('/api/'):
                    store,r,mode=self.context(q)
                    if parsed.path=='/api/state':
                        self.send(200,{'run':r,'mode':mode,'server_now':utc(),'progress':store.get('status','scan'),
                            'forward':self.forward_summary(mode),'last_failure':store.get('status','last_failure'),'trades':store.trades(),'accounts':store.accounts(),
                            'timeline':store.timeline(r['id']) if r else [],'emergency_stop':store.get('control','emergency_stop',False),
                            'data_status':'fixed_synthetic_replay' if mode=='demo' else 'stored_scan_click_scan_to_refresh'})
                    elif parsed.path=='/api/forward':
                        self.send(200,self.forward_summary('live'))
                    elif parsed.path=='/api/detail':
                        if not r:
                            raise Blocked('no_run')
                        cid=q.get('id',[''])[0]
                        c=next((c for c in r['candidates'] if c['id']==cid),None)
                        if not c:
                            raise Blocked('candidate_not_found')
                        markets=store.get('run_markets',r['id'])
                        self.send(200,{'candidate':c,'a':markets[c['a']],'b':markets[c['b']],
                            'books':[store.get('book',key) for key in c.get('book_ids',[])],
                            'plans':[p for p in store.all('plan') if p['candidate_id']==cid]})
                    elif parsed.path=='/api/quote':
                        if not r:
                            raise Blocked('no_run')
                        c=next(c for c in r['candidates'] if c['id']==q.get('id',[''])[0])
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
                if self.path=='/api/scan':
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
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    print(f'Implication Lab: http://127.0.0.1:{port} — localhost, paper trading only',flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
