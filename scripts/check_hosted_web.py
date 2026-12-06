"""Hosted-mode auth and immutable dashboard check. No market calls or cloud spend."""
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error
root=Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory(prefix='polyarb-auth-') as directory:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env=os.environ.copy();env.update(DASHBOARD_USER='lab',DASHBOARD_PASSWORD='test-only-local-password',POLYARB_DEPLOYMENT='cloud')
    proc=subprocess.Popen([sys.executable,'-m','polyarb','--data-dir',directory,'serve','--port',str(port),'--read-only'],env=env,cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    base=f'http://127.0.0.1:{port}'
    authorization='Basic '+base64.b64encode(b'lab:test-only-local-password').decode()
    def request(path,auth=None,body=None):
        headers={'Authorization':auth} if auth else {}
        req=urllib.request.Request(base+path,data=body,headers=headers)
        try:
            with urllib.request.urlopen(req,timeout=3) as r:return r.status,r.read()
        except urllib.error.HTTPError as e:return e.code,e.read()
    try:
        for _ in range(80):
            try:
                if request('/healthz')[0]==200:break
            except OSError:time.sleep(.1)
        else:raise AssertionError('hosted-mode local server not ready')
        assert request('/')[0]==401
        assert request('/api/state?mode=live')[0]==401
        assert request('/api/state?mode=live','Basic invalid')[0]==401
        code,body=request('/api/state?mode=demo',authorization)
        assert code==200
        result=json.loads(body)
        assert result['deployment']['read_only'] and result['deployment']['authenticated']
        assert result['deployment']['location']=='cloud'
        assert request('/api/scan',authorization,b'{}')[0]==403
        assert request('/api/stop',authorization,b'{}')[0]==403
        assert request('/healthz')[0]==200
        print('PASS: anonymous health, protected page/API, invalid credentials blocked, read-only mutations blocked, cloud identity.')
    finally:
        proc.terminate()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
