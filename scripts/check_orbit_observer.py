"""Loopback acceptance for the read-only Orbit view, using disposable databases."""
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from polyarb.store import Store
from polyarb.util import utc


def serve_check(root):
    source, data = root/'source', root/'dashboard'
    writer = Store(source)

    def publish(key):
        writer.put('run',key,dict(id=key,mode='LIVE_PUBLIC_DATA_PAPER_ONLY',
                                 finished_at=utc(),candidates=[]))
        writer.put('latest','run',dict(id=key))

    writer.put('control','watch',True)
    publish('record-one')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    command = [sys.executable,'-B','-m','polyarb','--data-dir',str(data),'serve',
               '--port',str(port),'--observe-dir',str(source)]
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=log)
        address = f'http://127.0.0.1:{port}'

        def request(path, body=None):
            req = Request(address+path,data=body,headers={'X-Lab-Action':'1'}) if body is not None else address+path
            try:
                with urlopen(req,timeout=10) as res:
                    return res.status,json.load(res)
            except HTTPError as e:
                return e.code,json.load(e)

        try:
            for _ in range(60):
                try:
                    if request('/healthz')[0]==200:
                        break
                except OSError:
                    if process.poll() is not None:
                        break
                    time.sleep(.1)
            else:
                raise RuntimeError('observer did not become ready')
            if process.poll() is not None:
                log.seek(0)
                raise RuntimeError(log.read().decode())
            digest = hashlib.sha256(writer.path.read_bytes()).hexdigest()
            code, state = request('/api/state?mode=live')
            assert code==200 and state['run']['id']=='record-one'
            assert state['deployment']['api_version']==2 and state['deployment']['observer']
            assert state['scout'] is None and state['source']['watch_requested'] is True
            assert state['actions']==dict(scan=False,watch=False,reason='collector_owned_elsewhere',refresh=True)
            for action in ('scan','watch','stop'):
                assert request('/api/'+action,b'{"enabled":false}')==(
                    403,dict(error='collector_owned_elsewhere'))
            assert request('/api/discovery/daily?mode=live')[0]==200
            assert request('/api/state?mode=demo')[1]['run']['mode']=='SYNTHETIC_DEMO'
            assert request('/api/forward/detail?mode=live&pair=none')[0]==422
            assert hashlib.sha256(writer.path.read_bytes()).hexdigest()==digest
            assert writer.get('control','watch') is True and writer.get('control','emergency_stop') is None
            assert not (source/'demo').exists() and not (source/'scan.lock').exists()
            publish('record-two')
            assert request('/api/state?mode=live')[1]['run']['id']=='record-two'
            assert request('/api/state?mode=demo')[1]['run']['id'].startswith('demo-')
            writer.put('run','wrong-mode',dict(id='wrong-mode',mode='SYNTHETIC_DEMO',candidates=[]))
            writer.put('latest','run',dict(id='wrong-mode'))
            assert request('/api/state?mode=live')==(422,dict(error='dashboard_data_mode_mismatch'))
            print('PASS: active collector mirror reads revisions, refuses controls, and separates demo storage.')
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='orbit-observer-check-') as directory:
        serve_check(Path(directory))
