"""Normal localhost entry-point checks, no browser or external market requests."""
from pathlib import Path
import json,os,socket,subprocess,sys,tempfile,time,urllib.request,urllib.error
root=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root))
with socket.socket() as sock:
 sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
with tempfile.TemporaryDirectory(prefix='implication-web-') as directory:
 proc=subprocess.Popen([sys.executable,'-m','polyarb','--data-dir',directory,'serve','--port',str(port)],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
 try:
  base=f'http://127.0.0.1:{port}'
  def read(path):
   with urllib.request.urlopen(base+path,timeout=3) as r:
    return json.loads(r.read())
  for _ in range(60):
   try:
    state=read('/api/state?mode=demo');break
   except (OSError,ValueError):
    if proc.poll() is not None:raise RuntimeError(proc.stdout.read())
    time.sleep(.1)
  else:raise RuntimeError('localhost server did not become ready')
  assert state['run']['mode']=='SYNTHETIC_DEMO'
  assert len(state['trades'])==2
  c=next(c for c in state['run']['candidates'] if c.get('curve'))
  detail=read('/api/detail?mode=demo&id='+c['id']);assert len(detail['books'])==2
  q=read('/api/quote?mode=demo&id='+c['id']+'&quantity=20')['quote']
  assert q['net_floor']=='1.7850',q
  # Exercise the legacy decision clock and version pin in a disposable demo store.
  from copy import deepcopy
  from polyarb.store import Store
  from polyarb.util import utc,epoch
  sandbox=Store(Path(directory)/'demo')
  historic=deepcopy(state['run'])
  historic['id']='demo-clock-test'
  sandbox.put('run_markets',historic['id'],sandbox.get('run_markets',state['run']['id']))
  leg=next(x for x in historic['candidates'] if x['id']==c['id'])
  leg.pop('decision_at',None)
  when=max(x['received_at'] for x in detail['books'])+1.5
  leg.update(stream_tick=3,stream_checked_at=utc(when))
  for side,book in zip('ab',detail['books']):
   leg['curve']['best']['age_'+side]=when-epoch(book['raw']['timestamp'])
  sandbox.put('run',historic['id'],historic)
  endpoint='/api/quote?mode=demo&run='+historic['id']+'&id='+c['id']+'&quantity=20'
  errors=[]
  if read(endpoint)['sampled_at']!=utc(when):errors.append('receipt time substituted for decision time')
  def refused(path,reason):
   try:read(path)
   except urllib.error.HTTPError as e:
    assert e.code==422 and json.load(e)['error']==reason
    return
   errors.append('expected '+reason)
  refused(endpoint+'&version=previous','saved_quote_changed')
  leg.pop('stream_tick')
  leg.pop('stream_checked_at')
  sandbox.put('run',historic['id'],historic)
  if read(endpoint)['sampled_at']!=utc(when):errors.append('recorded per-leg ages ignored')
  leg['curve']['best']['age_b']+=1
  sandbox.put('run',historic['id'],historic)
  refused(endpoint,'saved_quote_time_mismatch')
  assert not errors,errors
  bundle=read('/api/export?mode=demo');assert bundle['markets'] and bundle['timeline']
  for trade in state['trades']:
   assert read('/api/evidence?mode=demo&kind=book&id='+trade['execution_snapshot_a'])['raw']['asks']
   assert bundle['books'][trade['execution_snapshot_b']]
  for path in ['/','/app.js','/style.css']:
   with urllib.request.urlopen(base+path,timeout=3) as r:
    assert r.status==200 and r.headers.get('Content-Security-Policy')
  bad=urllib.request.Request(base+'/api/stop',data=b'{"enabled":true}',headers={'Content-Type':'application/json','X-Lab-Action':'1','Origin':'https://untrusted.invalid'})
  try:
   urllib.request.urlopen(bad,timeout=3)
   raise AssertionError('cross-origin action unexpectedly succeeded')
  except urllib.error.HTTPError as e:
   assert e.code==403
  assert read('/api/state?mode=live')['emergency_stop'] is False
  assert read('/api/forward') is None
  assert not read('/api/state?mode=live')['scout']['enabled']
  for value,code in [('false',200),('"true"',422)]:
   req=urllib.request.Request(base+'/api/watch',data=('{"enabled":'+value+'}').encode(),
       headers={'Content-Type':'application/json','X-Lab-Action':'1'})
   try:
    with urllib.request.urlopen(req,timeout=3) as response:
     assert code==response.status and json.load(response)['enabled'] is False
   except urllib.error.HTTPError as exc:
    assert code==exc.code
  assert read('/api/state?mode=demo')['scout'] is None
  # Forward results remain distinct from the synthetic demo and ordinary scan.
  from polyarb.store import Store
  from polyarb.forward import init_tables,save_tick
  from polyarb.util import atomic_json
  fs=Store(Path(directory)/'forward');init_tables(fs)
  atomic_json(fs.directory/'cohort.json',{'id':'smoke','pairs':[{'id':'p'}],'independent_event_families':1})
  save_tick(fs,'session',100,0,[{'pair':'p','status':'blocked','reason':'stale_book'}],{})
  forward=read('/api/forward');assert forward['ticks']==1 and forward['counts'][0]['reason']=='stale_book'
  assert read('/api/state?mode=live')['forward']['pairs']==1
  assert read('/api/state?mode=demo')['forward'] is None
  # The complete queue includes unselected hypotheses and frozen rule snapshots.
  from polyarb.discovery import select
  from polyarb.util import load_config
  ss=Store(directory)
  # A recent receipt and an older exchange timestamp say nothing about paired pricing.
  ss.put('connection','last_book_success',{'at':'2026-12-25T01:20:00+00:00',
       'latest_exchange_at':'1798161470000'})
  source=read('/api/state?mode=live')['source']
  assert source['book_receipt_at']=='2026-12-25T01:20:00+00:00'
  assert source['book_exchange_at']=='2026-12-25T01:17:50+00:00'
  assert source['snapshot_at'] is None
  demo_source=read('/api/state?mode=demo')['source']
  assert demo_source['book_receipt_at'] is None and demo_source['book_exchange_at'] is None
  ss.put('connection','last_book_success',{'at':'2026-12-25T01:20:00+00:00',
       'latest_exchange_at':'unusable'})
  source=read('/api/state?mode=live')['source']
  assert source['book_receipt_at']=='2026-12-25T01:20:00+00:00'
  assert source['book_exchange_at'] is None
  selected,_=select([{'a':'a','b':'b','retrieval':'topic','priority':5}],[],
       [{'id':'a','description':'Original A rules'},{'id':'b','description':'Original B rules'}],load_config(),ss)
  queued=read('/api/discovery/queue?mode=live&status=unreviewed')
  assert queued['total']==1 and queued['rows'][0]['key']==selected[0]['queue_key']
  saved=read('/api/discovery/detail?mode=live&key='+queued['rows'][0]['key'])
  assert saved['frozen_markets']['a']['description']=='Original A rules'
  assert read('/api/discovery/queue?mode=demo')['total']==0
  try:
   read('/api/discovery/queue?mode=live&limit=101')
   raise AssertionError('oversized queue page accepted')
  except urllib.error.HTTPError as e:
   assert e.code==422
  print('PASS: localhost entry point, demo, evidence detail, exact size calculation, export, static assets, and origin guard.')
 finally:
  proc.terminate()
  try:proc.wait(timeout=5)
  except subprocess.TimeoutExpired:
   proc.kill();proc.wait(timeout=5)
