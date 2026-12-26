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
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
DIRECT = build_opener(ProxyHandler({}))
sys.path.insert(0,str(ROOT))
from polyarb.store import Store
from polyarb.util import utc


def serve_check(root, workbench=False):
    source, data = root/'source', root/'dashboard'
    writer = Store(source)

    def publish(key):
        candidates=[dict(id='first-pair',a='a',b='b')] if key=='record-one' else []
        writer.put('run',key,dict(id=key,mode='LIVE_PUBLIC_DATA_PAPER_ONLY',
                                 finished_at=utc(),candidates=candidates))
        if candidates:
            writer.put('run_markets',key,dict(a=dict(id='a'),b=dict(id='b')))
        writer.put('latest','run',dict(id=key))

    writer.put('control','watch',True)
    publish('record-one')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    command = [sys.executable,'-B','-m','polyarb','--data-dir',str(data),'serve',
               '--port',str(port),'--observe-dir',str(source)]
    if workbench:
        command.append('--workbench')
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=log)
        address = f'http://127.0.0.1:{port}'

        def request(path, body=None, origin=None):
            headers={'X-Lab-Action':'1'}
            if origin:
                headers['Origin']=origin
            req = Request(address+path,data=body,headers=headers) if body is not None else address+path
            try:
                with DIRECT.open(req,timeout=10) as res:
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
            compact_url='/api/state?mode=live&revision='+state.get('revision','missing')
            code, compact=request(compact_url)
            assert code==200 and compact.get('unchanged') is True and 'run' not in compact
            assert compact['source']['run_id']=='record-one'
            assert state['deployment']['api_version']==3 and state['deployment']['observer']
            # A still-open tab must receive the new server capabilities even
            # when no new collector publication has occurred.
            data_revision=':'.join(state['revision'].split(':')[:3])
            for old in (data_revision,data_revision+':older:0',data_revision+':'+state['deployment']['code_id']+':'+str(int(not workbench))):
                code,reloaded=request('/api/state?mode=live&revision='+old)
                assert code==200 and not reloaded['unchanged'] and reloaded['deployment']==state['deployment']
            assert state['deployment']['prerequisites'] is True and state['deployment']['follow_selection'] is True
            assert state['deployment']['cost_receipts'] is bool(workbench)
            clocks='/api/research/follow?mode=live&round=live-'+'a'*12+'&pin='+'0'*64
            assert state['deployment']['follow_clocks'] is True
            for suffix in ('&mode=demo','&round=again','&file=test','&pin=','&mode=live'):
                assert request(clocks+suffix)==(422,dict(error='invalid_follow_clock_query'))
            code,absent=request(clocks)
            assert code==200 and absent['state']=='unknown' and 'counts' not in absent
            prefix='/api/research/follow-cost?mode='
            evicted='&round=live-'+'0'*12+'&candidate='+'0'*16+'&pin='+'0'*64
            disabled=(422,dict(error='workbench_requires_live_local_observer'))
            assert request(prefix+'demo'+evicted)==disabled
            if workbench:
                assert request(prefix+'live'+evicted)==(422,dict(error='saved_price_evicted'))
                for suffix in ('&mode=demo','&quantity=12&quantity=1','&file=unused','&pin='):
                    assert request(prefix+'live'+evicted+suffix)==(422,dict(error='invalid_saved_price'))
            else:
                assert request(prefix+'live'+evicted)==disabled
            assert state['scout'] is None and state['source']['watch_requested'] is True
            for query in ('mode=demo','mode=live&mode=demo','mode=live&id=test'):
                assert request('/api/research/deadline-windows?'+query)[0]==422
            actions=dict(scan=False,watch=False,reason='collector_owned_elsewhere',refresh=True)
            assert state['actions']==(dict(actions,workbench=True) if workbench else actions)
            comparison='/api/research/workbench?mode='
            assert request(comparison+'demo&repeats=1')==disabled
            if not workbench:
                assert request(comparison+'live&repeats=1')==disabled
            if workbench:
                route='/api/research/workbench'
                code,empty=request(comparison+'live&repeats=1')
                assert code==200 and empty['records']==0 and empty['links']==[]
                for suffix in ('&id=bad','&repeats=1','&archive=1','&compare=1','&mode=demo'):
                    assert request(comparison+'live&repeats=1'+suffix)[0]==422
                valid=b'{"mode":"live","a":"100","b":"101","quantity":"10"}'
                assert request(route+'?mode=live')==(200,[])
                assert request(route+'?mode=demo')[0]==422
                assert request(route,valid)[0]==403
                assert request(route,valid,'https://unrelated.example')[0]==403
                assert request(route,valid.replace(b'live',b'demo'),address)[0]==403
                assert request(route,valid.replace(b'"100"',b'"A/B"'),address)[0]==422
                invalid_sync=valid[:-1]+b',"synchronize":"true"}'
                assert request(route,invalid_sync,address)==(422,{'error':'invalid_workbench_sync'})
                for body in (dict(deadline_pin='0'*64),dict(deadline_pin='short',rules_only=True)):
                    invalid=json.dumps(dict(json.loads(valid),**body)).encode()
                    assert request(route,invalid,address)==(422,{'error':'invalid_deadline_reference'})
                writer.put('control','emergency_stop',True)
                assert request(route,valid,address)==(409,{'error':'emergency_stop'})
                with writer.connect() as db:
                    db.execute("DELETE FROM objects WHERE kind='control' AND key='emergency_stop'")
                digest = hashlib.sha256(writer.path.read_bytes()).hexdigest()
                assert not (data/'workbench.sqlite3').exists()
            for action in ('scan','watch','stop'):
                assert request('/api/'+action,b'{"enabled":false}')==(
                    403,dict(error='collector_owned_elsewhere'))
            assert request('/api/discovery/daily?mode=live')[0]==200
            assert request('/api/state?mode=demo')[1]['run']['mode']=='SYNTHETIC_DEMO'
            assert request('/api/forward/detail?mode=live&pair=none')[0]==422
            assert hashlib.sha256(writer.path.read_bytes()).hexdigest()==digest
            assert writer.get('control','watch') is True and writer.get('control','emergency_stop') is None
            assert not (source/'demo').exists() and not (source/'scan.lock').exists()
            # Legacy scouts first publish a REST-only run and attach the follow-up later.
            provisional={**state['run'],'config':{'discovery_stream_seconds':60}}
            writer.put('run','record-one',provisional)
            early=request('/api/state?mode=live')[1]
            assert early['source']['quote_stage']=='initial_only'
            assert early['source']['follow_finished_at'] is None
            scope='/api/research/price-paths?mode=live&date=2026-12-23&days='
            assert request(scope+'1')[1]['state']=='empty'
            assert request(scope+'4')[1]['state']=='empty'
            assert request(scope+'10')==(422,{'error':'invalid_price_period'})
            assert request(scope+'4&days=1')==(422,{'error':'invalid_price_period'})
            assert request(scope.replace('live','demo')+'4')==(422,{'error':'coverage_requires_live_source'})
            assert request('/api/research/reviews?mode=live')==(200,{'state':'empty','rounds':0})
            assert request('/api/research/reviews?mode=demo')==(422,{'error':'coverage_requires_live_source'})
            assert request('/api/research/follow?mode=live')==(200,{'state':'empty','rounds':[]})
            assert request('/api/research/follow?mode=demo')==(422,{'error':'coverage_requires_live_source'})
            end=utc()
            stream=dict(run='record-one',state='completed',finished_at=end)
            writer.put('run','record-one',{**provisional,'stream_observation':stream})
            assert request('/api/state?mode=live')[1]['source']['quote_stage']=='unconfirmed'
            writer.put('scout_round','record-one',dict(id='record-one',at=provisional['finished_at'],stream=stream))
            after=request('/api/state?mode=live')[1]
            assert after['source']['quote_stage']=='follow_complete'
            assert after['source']['follow_finished_at']==end
            assert request('/api/research/reviews?mode=live')[1]['state']=='unknown'
            assert request('/api/research/follow?mode=live')[1]['rounds'][0]['state']=='unknown'
            writer.put('scout_round','record-one',dict(id='record-one',at=provisional['finished_at'],stream={}))
            revised=request('/api/state?mode=live&revision='+after['revision'])[1]
            assert revised['source']['quote_stage']=='unconfirmed'
            # A legacy collector can update the stored run after streaming without moving the pointer.
            writer.put('run','record-one',{**state['run'],'valid_quotes':2})
            assert request(compact_url)[1]['run']['valid_quotes']==2
            publish('record-two')
            assert request(compact_url)[1]['run']['id']=='record-two'
            assert request('/api/discovery/coverage?mode=live')[1]['catalog'] is None
            assert request('/api/discovery/coverage?mode=demo')[0]==422
            route='/api/discovery/events?mode=live&sector=technology'
            assert request(route)==(422,dict(error='no_run'))
            assert request(route+'&run=record-absent')==(422,dict(error='snapshot_no_longer_retained'))
            assert request(route.replace('mode=live','mode=demo'))==(422,dict(error='coverage_requires_live_source'))

            detail_url='/api/detail?mode=live&run=record-one&id=first-pair'
            from polyarb.markets import rule_hash
            from polyarb.util import digest as fingerprint
            markets=writer.get('run_markets','record-one')
            key=fingerprint(['a','b',rule_hash(markets['a']),rule_hash(markets['b'])])
            run=writer.get('run','record-one')
            run['candidates'][0]['queue_key']=key
            writer.put('run','record-one',run)
            assert request(detail_url+'&review_key='+key)[0]==200
            assert request(detail_url+'&review_key=wrong')==(422,dict(error='saved_review_changed'))
            writer.put('run_markets','record-one',dict(markets,a=dict(markets['a'],description='changed')))
            assert request(detail_url+'&review_key='+key)==(422,dict(error='saved_review_changed'))
            writer.put('run_markets','record-one',markets)
            status,detail=request(detail_url)
            assert status==200 and detail['run_id']=='record-one' and detail['a']['id']=='a'
            assert request(detail_url.replace('record-one','record-absent'))==(
                422,dict(error='snapshot_no_longer_retained'))
            assert request(detail_url.replace('mode=live','mode=demo'))==(
                422,dict(error='snapshot_no_longer_retained'))
            assert request(detail_url.replace('/detail','/quote'))==(
                422,dict(error='saved_book_unavailable'))
            assert request('/api/state?mode=demo')[1]['run']['id'].startswith('demo-')
            writer.put('run','wrong-mode',dict(id='wrong-mode',mode='SYNTHETIC_DEMO',candidates=[]))
            writer.put('latest','run',dict(id='wrong-mode'))
            assert request('/api/state?mode=live')==(422,dict(error='dashboard_data_mode_mismatch'))
            writer.put('run','record-two',{**writer.get('run','record-two'),
                                         'finished_at':utc(time.time()-600)})
            writer.put('latest','run',dict(id='record-two'))
            aged=request('/api/state?mode=live')[1]
            assert aged['source']['stale'] is True and aged['source']['age_seconds']>=600
            assert aged['source']['published_at'] is None and aged['source']['progress_recent'] is None
            with writer.connect() as db:
                db.execute("DELETE FROM objects WHERE kind='latest' AND key='run'")
            empty=request('/api/state?mode=live')[1]
            assert empty['run'] is None and empty['source']['stale'] is None
            assert request('/api/discovery/coverage?mode=live')[1]['scan'] is None
            # Remove only the temporary fixture, and verify failure and recovery across reads.
            backup=writer.path.with_suffix('.fixture')
            writer.path.rename(backup)
            try:
                assert request('/api/state?mode=live')==(503,dict(error='research_database_unavailable'))
            finally:
                backup.rename(writer.path)
            assert request('/api/state?mode=live')[0]==200
            print('PASS: revision and controls, demo isolation, stale/empty evidence, database error and recovery.')
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def owned_controls_check(root):
    """Test authorized HTTP controls on a fresh scratch store with no collector I/O."""
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    program="""
import sys
from polyarb import __main__ as cli
from polyarb.scout import Scout
from polyarb.util import load_config
from polyarb.web import serve

original=cli.run_scan
def fixture_scan(store,cfg,**options):
    if options.get('demo'):
        return original(store,cfg,**options)
    assert options['paper'] is False and cfg['model_call_limit']==0
    store.put('local_fixture','manual_read_only',True)

# Test the actual control state and lock. Network collection is deliberately absent.
Scout.loop=lambda self: None
cli.run_scan=fixture_scan
serve(sys.argv[1],load_config(),int(sys.argv[2]))
"""
    with tempfile.TemporaryFile() as log:
        service=subprocess.Popen([sys.executable,'-B','-c',program,str(root),str(port)],
                                 cwd=ROOT,stdout=log,stderr=log)
        base=f'http://127.0.0.1:{port}'
        def request(path,body=None):
            req=Request(base+path,data=body,headers={'X-Lab-Action':'1','Origin':base})
            try:
                with DIRECT.open(req,timeout=10) as res:
                    return res.status,json.load(res)
            except HTTPError as error:
                return error.code,json.load(error)
        try:
            for _ in range(100):
                try:
                    if request('/healthz')[0]==200:
                        break
                except OSError:
                    if service.poll() is not None:
                        break
                    time.sleep(.1)
            if service.poll() is not None:
                log.seek(0)
                raise RuntimeError(log.read().decode())
            assert request('/api/watch',b'{"enabled":true}')[1]['enabled'] is True
            assert request('/api/state?mode=live')[1]['scout']['enabled'] is True
            assert request('/api/scan',b'{}')==(409,dict(error='pause_watch_before_manual_scan'))
            assert request('/api/watch',b'{"enabled":false}')[1]['enabled'] is False
            assert request('/api/scan',b'{}')==(202,dict(queued=True,paper_only=True,places_paper_orders=False))
            for _ in range(40):
                _,state=request('/api/state?mode=live')
                if state.get('progress',{}).get('running') is False:
                    break
                time.sleep(.05)
            else:
                raise RuntimeError('owned manual command did not reach terminal state')
            view=Store.readonly(root)
            assert view.get('local_fixture','manual_read_only') is True
            assert view.get('control','watch') is False and not view.trades()
            print('PASS: controlled owner start/pause, overlap rejection, and no-order single scan (offline fixture).')
        finally:
            service.terminate()
            try:
                service.wait(timeout=5)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait(timeout=5)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='orbit-observer-check-') as directory:
        serve_check(Path(directory))
        serve_check(Path(directory)/'with-workbench', workbench=True)
        owned_controls_check(Path(directory)/'owner')
