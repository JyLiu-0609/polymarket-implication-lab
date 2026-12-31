"""Synthetic collectors only. No market or model access."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from polyarb.continuous import DepthState, Tape
from polyarb.follow import observe
from polyarb.markets import CLOB, rule_hash
from polyarb.store import Store
from polyarb.util import Blocked, digest, dumps, load_config, utc
from test_observation_window import fixture


def publish(store, i):
    # One observed pair per round. Round 2 has no B asks, 3 never aligns.
    summary, run, ticks = fixture(())
    rid = f'live-{i:012x}'
    t = 1000 + 100*i
    start = utc(t-1)
    path = store.directory/'discovery_stream'/'rolling'/rid/'tape'
    tape = Tape(path)
    cfg = dict(load_config(), max_book_age_seconds=30, max_book_skew_seconds=2,
               max_request_latency_seconds=5, catalog_ttl_seconds=300)
    candidates = run['candidates']
    c = candidates[0]
    markets, sources, events = {}, {}, []
    for mid, token in [('1','n1'),('2','y2')]:
        m = dict(id=mid,conditionId='m'+mid,question='Q',description='Rule '+mid,
                 active=True,closed=False,acceptingOrders=True,feesEnabled=False,
                 endDate=utc(t+500),_fetched_at=utc(t-3),negRisk=False,orderMinSize=5,
                 clobTokenIds=['y'+mid,'n'+mid],outcomes=['Yes','No'],submitted_by='DO-NOT-COPY')
        markets[mid] = m
        raw = dict(asset_id=token,market=m['conditionId'],timestamp=t-45,
                   asks=[],bids=[],tick_size='.01',min_order_size='5',neg_risk=False)
        rec = dict(raw=raw,origin='live',method='POST /books',sent_at=t-2,received_at=t-1,source=CLOB)
        sources[token] = dict(rec,snapshot_id=store.evidence('book',rec))
        offers = [] if i==2 and mid=='2' else [dict(price='.55',size='100')]
        events.append(dict(raw,event_type='book',timestamp=t-40 if i==3 else t,asks=offers))
    c.update(review=dict(a='1',b='2',rule_hash_a=rule_hash(markets['1']),rule_hash_b=rule_hash(markets['2'])),
             constraint_ids=[r['snapshot_id'] for r in sources.values()])
    depth = DepthState(sources)
    depth.reset('s')
    tape.append(dict(kind='subscription',tokens=list(sources),connection_session='s'))
    ref = tape.append(dict(kind='events',events=events,received_at=t,connection_session='s'))
    depth.ingest(events,t,ref)
    tape.close()
    records = depth.capture(sources)
    from collections import Counter
    counts = Counter()
    for k, tick in enumerate(ticks,1):
        at = t+2*(k-1)
        row = observe((c['id'],markets['1'],markets['2'],t-3),records,at,cfg)
        tick.update(session=rid,at=at,rows=[row])
        tick['stream']['updated_at'] = utc(at)
        store.put('discovery_tick',f'{rid}/{k}',tick)
        counts[row['status']] += 1
        if k==1 and 'best' in row:
            c.update(stream_tick=k,stream_checked_at=utc(at),status=row['status'],
                     book_ids=[store.evidence('book',records[key]) for key in ('n1','y2')],curve=dict(best=row['best']))
    priced = int('stream_tick' in c)
    stream = summary['stream']
    stream.update(run=rid,started_at=utc(t),finished_at=utc(t+60),valid_pairs=priced,
                  synchronized_pairs=int(i!=3),observations=dict(counts))
    summary.update(id=rid,at=start,valid=priced,positive=0,survey=dict(private='DO-NOT-COPY'))
    summary['checks'][0][-1]=c['status']
    run.update(id=rid,config=cfg,finished_at=start,stream_observation=stream,
               valid_quotes=priced,private_note='DO-NOT-COPY')
    store.put('run_markets',rid,markets)
    store.put('run',rid,run)
    store.put('scout_round',rid,summary)
    return rid


class Archive(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.src=Store(self.base/'live')
        self.src.put('scout_round','before',dict(id='before',at=utc(1000)))
        self.ids=[publish(self.src,i) for i in range(1,6)]
        self.path=self.base/'orbit-follow-demo.json.gz'

    def freeze(self):
        from scripts.archive_follow import freeze
        return freeze(self.src.directory,utc(1000),self.path)

    def test_after_rotation_both_rejections_and_success(self):
        result=self.freeze()
        from scripts.archive_follow import reopen
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        raw=gzip.decompress(self.path.read_bytes())
        for key in (b'DO-NOT-COPY',b'paper_capital',b'trades_this_run',b'accounts'):
            self.assertNotIn(key,raw)
        self.src.directory.rename(self.base/'evicted')
        with patch.object(Store,'connect',side_effect=AssertionError('live DB read')):
            replay=reopen(self.path,result['sha256'])
        self.assertEqual(replay,result)
        self.assertEqual([r['priced'] for r in replay['rounds']],[1,0,0,1])
        self.assertEqual(replay['rounds'][1]['barriers'],{'empty':1})
        self.assertEqual(replay['rounds'][2]['clock']['old_on_receipt'],30)
        self.assertEqual(replay['replayed'],4)

    def test_missing_slot_is_unknown_and_fifth_never_fills_it(self):
        with self.src.connect() as db:
            db.execute("DELETE FROM objects WHERE kind='discovery_tick' AND key=?",(self.ids[1]+'/9',))
        res=self.freeze()
        self.assertEqual(res['replayed'],3)
        self.assertEqual(res['rounds'][1]['state'],'unknown')
        self.assertNotIn('priced',res['rounds'][1])
        self.assertEqual(res['rounds'][-1]['at'],utc(1399))

    def test_wrong_pin_overwrite_destination_and_bounds(self):
        res=self.freeze()
        from scripts.archive_follow import freeze,reopen
        with self.assertRaises(Blocked):
            reopen(self.path,'0'*64)
        with self.assertRaises((FileExistsError,Blocked)):
            self.freeze()
        with self.assertRaises(Blocked):
            freeze(self.src.directory,utc(1000),self.src.directory/self.path.name)
        with patch('scripts.archive_follow.MAX_FILE',100):
            with self.assertRaises(Blocked):
                reopen(self.path,res['sha256'])

    def test_mixed_versions_corrupt_files_and_resealed_costs(self):
        self.freeze()
        from scripts.archive_follow import reopen
        original=json.loads(gzip.decompress(self.path.read_bytes()))
        for change in ('order','price','tape','ticks','rule','wrong_slot','constraints'):
            with self.subTest(change=change):
                data=deepcopy(original)
                item=data['rounds'][0]['source']
                if change=='order':data['rounds'].reverse()
                if change=='price':item['ticks'][0]['rows'][0]['best']['spend']='99.9'
                if change=='ticks':item['ticks'].pop()
                if change=='tape':item['files'][0][0]='../other.jsonl.gz'
                if change=='rule':item['markets']['1']['description']='substitution'
                if change=='constraints':item['books'].clear()
                if change=='wrong_slot':item['files']=data['rounds'][3]['source']['files']
                raw=gzip.compress(dumps(data).encode())
                self.path.write_bytes(raw)
                with self.assertRaises(Blocked):
                    reopen(self.path,hashlib.sha256(raw).hexdigest())

    def test_partial_tape_does_not_erase_other_slots(self):
        path=self.src.directory/'discovery_stream'/'rolling'/self.ids[2]/'tape'
        f=next(path.glob('*.gz'))
        f.write_bytes(f.read_bytes()[:-6])
        result=self.freeze()
        self.assertEqual(result['replayed'],3)
        self.assertEqual(result['rounds'][2]['state'],'unknown')


    def test_private_tick_and_gap_are_not_exported(self):
        tick_id = self.ids[0]+'/2'
        tick = self.src.get('discovery_tick',tick_id)
        tick['stream']['internal_note']='DO-NOT-COPY'
        self.src.put('discovery_tick',tick_id,tick)
        path = self.src.directory/'discovery_stream'/'rolling'/self.ids[2]/'tape'
        with gzip.open(next(path.glob('*.gz')),'at') as f:
            f.write(json.dumps(dict(kind='gap',error='DO-NOT-COPY'))+'\n')
        result=self.freeze()
        self.assertEqual(result['replayed'],2)
        self.assertNotIn(b'DO-NOT-COPY',gzip.decompress(self.path.read_bytes()))

    def test_even_resealed_receipt_requires_leg_and_saved_spend(self):
        self.freeze()
        from scripts.archive_follow import reopen
        from polyarb.follow_archive import _Frozen
        from polyarb.follow_clocks import inputs
        data=json.loads(gzip.decompress(self.path.read_bytes()))
        for missing in ('cost','rules','book','path'):
            with self.subTest(missing=missing):
                doc=deepcopy(data)
                slot=doc['rounds'][0]
                src=slot['source']
                if missing=='cost':
                    src['ticks'][0]['rows'][0]['best']['spend']='0.001'
                    src['clock_pin']=inputs(_Frozen(src),self.ids[0])[0]['clock_pin']
                if missing=='rules':
                    src['markets']['1']['description']='new description'
                if missing=='book':
                    list(src['books'].values())[0]['raw']['min_order_size']='0'
                if missing=='path':
                    src['files'][0][0]='../outside.jsonl.gz'
                slot['source_pin']=digest(src)
                raw=gzip.compress(dumps(doc).encode())
                self.path.write_bytes(raw)
                with self.assertRaises(Blocked):
                    reopen(self.path,hashlib.sha256(raw).hexdigest())


    def test_offline_reader_has_source_costs_waits_and_escaped_titles(self):
        from scripts.archive_follow import reopen
        rid=self.ids[0]
        markets=self.src.get('run_markets',rid)
        m=markets['1']
        m['question']='</summary><script>undesired()</script>'
        run=self.src.get('run',rid)
        run['candidates'][0]['review']['rule_hash_a']=rule_hash(m)
        self.src.put('run',rid,run)
        self.src.put('run_markets',rid,markets)
        self.assertEqual(self.freeze()['replayed'],4)
        result=self.freeze_result()
        page=self.base/'orbit-follow-report.html'
        with patch.object(Store,'connect',side_effect=AssertionError('live DB read')):
            out=reopen(self.path,result,page)
        html=page.read_text()
        self.assertEqual(page.stat().st_mode & 0o777,0o600)
        self.assertNotIn('<script>undesired()',html)
        self.assertIn('&lt;script&gt;undesired()',html)
        self.assertNotIn('DO-NOT-COPY',html)
        self.assertIn('Content-Security-Policy',html)
        self.assertIn('Rule 1',html)
        self.assertIn('Rule 2',html)
        self.assertIn('费用',html)
        self.assertEqual(html.count('class="case"'),4)
        self.assertEqual(out['rounds'][0]['rest']['before_request'],1)
        with self.assertRaises((FileExistsError,Blocked)):
            reopen(self.path,result,page)

    def freeze_result(self):
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_unknown_never_shown_as_no_price(self):
        from scripts.archive_follow import reopen
        with self.src.connect() as db:
            db.execute("DELETE FROM objects WHERE kind='discovery_tick'")
        res=self.freeze()
        page=self.base/'orbit-follow-incomplete.html'
        r=reopen(self.path,res['sha256'],page)
        self.assertEqual((r['replayed'],r['unknown']),(0,4))
        self.assertIn('没有可复算的轮次',page.read_text())
        self.assertNotIn('class="case"',page.read_text())
        self.assertFalse(r['execution_ready'])


    def test_same_frame_size_control_keeps_constraints_and_denominator(self):
        from scripts.archive_follow import reopen
        res=self.freeze()
        page=self.base/'orbit-follow-sizes.html'
        self.assertEqual(reopen(self.path,res['sha256'],page),res)
        html=page.read_text()
        self.assertIn('历史仓位试算',html)
        self.assertIn('低于最低金额',html)
        self.assertIn('超出资金上限',html)
        self.assertIn('10 份',html)
        self.assertIn('11.00',html)
        self.assertEqual(html.count('class="sizes"'),32)


    def test_event_units_are_independent_of_direction_missing_ids_and_title_hints(self):
        from polyarb.follow_reader import coverage_keys
        a = dict(id='2', question='Solana', events=[dict(id='100')])
        b = dict(id='10', question='XRP', events=[dict(id=100)])
        self.assertEqual(coverage_keys(a,b),coverage_keys(b,a))
        self.assertEqual(coverage_keys(a,b),('crypto',['10','2'],['100']))
        b['events'].append(dict(id='200'))
        self.assertIsNone(coverage_keys(a,b)[2])
        b['events'] = [dict(id='200')]
        b['sportsMarketType'] = 'spread'
        self.assertEqual(coverage_keys(a,b),('cross_domain',['10','2'],['100','200']))
        del a['events']
        a['question'] = 'Unknown'
        self.assertEqual(coverage_keys(a,b),('unknown',['10','2'],None))
        a['events'] = [dict(id='')]
        self.assertIsNone(coverage_keys(a,b)[2])

    def test_reader_filter_keeps_unassigned_events_without_inventing_ids(self):
        from scripts.archive_follow import reopen
        res=self.freeze()
        page=self.base/'orbit-follow-unassigned.html'
        reopen(self.path,res['sha256'],page)
        html=page.read_text()
        self.assertEqual(html.count('data-sector="unknown"'),4)
        self.assertEqual(html.count('data-events="null"'),4)
        self.assertIn('经济事件',html)

    def test_depth_activity_separates_bid_only_moves_left_edge_and_reversal(self):
        from polyarb.follow_archive import AskActivity
        activity=AskActivity({'r':['n','y']})
        def push(side,at,value,conn='one'):
            activity.record((conn,'f','s',1,side), at, dict(asks=[dict(price='0.30',size=value)]))
        ticks=[dict(at=t,stream=dict(connection_session='one')) for t in (10,12,14,16)]
        for tid in ('n','y'):
            push(tid,8,'5')
        push('n',10,'4')
        push('n',11,'4.00')
        push('y',11,'4')
        push('y',12,'5')
        push('n',13,'3')
        push('n',15,'6','other')
        push('y',15,'2','other')
        matched=[(2,False,False,False,False),(4,False,False,False,False)]
        self.assertEqual(activity.summary('r',ticks,matched),
                         dict(intervals=2,updates=[1,2],changes=[0,2]))
        self.assertIsNone(activity.summary('r',ticks,[]))
        with self.assertRaises(Blocked):
            activity.record(('one','f','s',5,'n'),17,dict(asks=[dict(price='0.2',size='-1')]))

    def test_flat_asks_are_observed_only_with_valid_intervals(self):
        from scripts.archive_follow import reopen
        res=self.freeze()
        page=self.base/'orbit-follow-moves.html'
        reopen(self.path,res['sha256'],page)
        self.assertIn('卖盘变动',page.read_text())
        self.assertIn('0 / 0',page.read_text())

    def test_transaction_reference_omitted_only_before_freeze(self):
        from scripts.archive_follow import reopen
        import base64
        path=self.src.directory/'discovery_stream'/'rolling'/self.ids[0]/'tape'
        file=next(path.glob('*.gz'))
        records=[json.loads(line) for line in gzip.decompress(file.read_bytes()).splitlines()]
        trade=dict(event_type='last_trade_price',asset_id='n1',market='m1',price='.54',
                   size='10',side='BUY',timestamp='1100',transaction_hash='')
        records[1]['events'].insert(0,trade)
        def encode():
            return gzip.compress(b''.join(json.dumps(r).encode()+b'\n' for r in records))
        raw=encode()
        file.write_bytes(raw)
        result=self.freeze()
        self.assertEqual(result['replayed'],4)
        self.assertEqual(file.read_bytes(),raw)
        self.assertEqual(reopen(self.path,result['sha256']),result)
        doc=json.loads(gzip.decompress(self.path.read_bytes()))
        slot=doc['rounds'][0]
        stored=slot['source']['files'][0]
        encoded=gzip.decompress(base64.b64decode(stored[1]))
        self.assertNotIn(b'transaction_hash',encoded)
        clean=deepcopy(records)
        del clean[1]['events'][0]['transaction_hash']
        self.assertEqual([json.loads(x) for x in encoded.splitlines()],clean)
        # Replay is strict even if an archive is resealed with the unprojected payload.
        stored[1]=base64.b64encode(raw).decode()
        slot['source_pin']=digest(slot['source'])
        payload=gzip.compress(dumps(doc).encode())
        self.path.write_bytes(payload)
        with self.assertRaises(Blocked):
            reopen(self.path,hashlib.sha256(payload).hexdigest())

    def test_projection_cannot_hide_unknown_fields_or_change_depth(self):
        for i,extra in enumerate([
            dict(event_type='last_trade_price',transaction_hash='',private_note='no'),
            dict(event_type='last_trade_price',transaction_hash={'private':'no'}),
            dict(event_type='book',transaction_hash=''),
            dict(event_type='last_trade_price',transaction_hash='0x'+'ab'*32),
        ]):
            path=self.src.directory/'discovery_stream'/'rolling'/self.ids[i]/'tape'
            file=next(path.glob('*.gz'))
            records=[json.loads(line) for line in gzip.decompress(file.read_bytes()).splitlines()]
            if i==2:
                records[1]['events'][0].update(extra)
            else:
                records[1]['events'].append(extra)
            file.write_bytes(gzip.compress(b''.join(json.dumps(r).encode()+b'\n' for r in records)))
        result=self.freeze()
        self.assertEqual([r['state'] for r in result['rounds']],['unknown']*4)

    def test_visit_filter_preserves_original_requests_and_unknown(self):
        from scripts.archive_follow import reopen
        run=self.src.get('run',self.ids[0])
        summary=self.src.get('scout_round',self.ids[0])
        run['candidates'][0]['first_quote']=True
        summary['checks'][0][3]=True
        summary.update(first=1,repeat=0)
        self.src.put('run',self.ids[0],run)
        self.src.put('scout_round',self.ids[0],summary)
        res=self.freeze()
        page=self.base/'orbit-follow-visits.html'
        reopen(self.path,res['sha256'],page)
        html=page.read_text()
        self.assertEqual(html.count('data-visit="first"'),1)
        self.assertEqual(html.count('data-visit="repeat"'),3)
        self.assertIn('首次取价不代表首次事件',html)
        self.assertIn('id="visit"',html)

    def test_no_coercion_of_missing_or_numeric_first_quote_flag(self):
        from polyarb.follow_archive import reproduce
        self.freeze()
        slot=json.loads(gzip.decompress(self.path.read_bytes()))['rounds'][0]
        for flag in (0,None,''):
            s=deepcopy(slot['source'])
            s['run']['candidates'][0]['first_quote']=flag
            with self.assertRaises(Blocked):
                reproduce(s)
