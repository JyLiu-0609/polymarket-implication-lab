from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Lock, Thread
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

old,new=map(Path,sys.argv[1:])

def server(assets):
    count=0
    lock=Lock()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal count
            path=urlsplit(self.path).path
            file={'/':'index.html','/app.js':'app.js','/style.css':'style.css'}.get(path)
            delay=False
            if file:
                mime={'index.html':'text/html','app.js':'application/javascript','style.css':'text/css'}[file]
                raw=(assets/'polyarb/static'/file).read_bytes()
            else:
                mime='application/json'
                if path=='/api/state':
                    with lock:
                        count+=1
                        delay=count==2
                        reading=count
                    payload=dict(mode='live',run=None,progress=None,source=dict(watch_requested=True),
                        deployment=dict(observer=True,read_only=True),actions=dict(scan=False,watch=False),
                        server_now=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
                        test_read_number=reading)
                else:
                    payload={}
                raw=json.dumps(payload).encode()
            self.send_response(200)
            self.send_header('Content-Type',mime+';charset=utf-8')
            self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            if delay:
                time.sleep(36)
            try:
                self.wfile.write(raw)
            except (BrokenPipeError,ConnectionResetError):
                pass
        def log_message(self,*_):pass
    return ThreadingHTTPServer(('127.0.0.1',0),Handler)

servers=[server(old),server(new)]
print('ports',*(s.server_address[1] for s in servers),flush=True)
for s in servers:
    Thread(target=s.serve_forever,daemon=True).start()
try:
    while True: time.sleep(30)
except KeyboardInterrupt:
    pass
