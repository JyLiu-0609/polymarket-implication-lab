import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from polyarb.continuous import DepthState
from polyarb.demo import DemoClient, fixtures
from polyarb.follow import admit, follow, observe
from polyarb.logic import deterministic_review
from polyarb.store import Store
from polyarb.util import Blocked, ROOT, epoch, load_config, utc


class ReleaseTests(unittest.TestCase):
    def test_frozen_cross_quote_keeps_the_negative_result(self):
        from polyarb.discovery import replay
        from polyarb.util import dec
        r = replay(ROOT/'data/eth_cross_capture_20261218.json')
        self.assertTrue(r['matches_saved'])
        self.assertEqual(r['decision'], 'no_positive_size')
        self.assertEqual(r['best']['net_floor'], dec('-5.16556'))
        self.assertEqual(r['best']['conditional_payout_floor'] - r['best']['spend'], dec('-4.67386'))

    def test_only_the_two_reviewed_versions_and_direction(self):
        case = json.loads((ROOT/'data/release_deadline_case.json').read_text())
        a, b = case['markets']
        now = epoch('2026-12-18T00:00:00Z')
        result = deterministic_review(a, b, now)
        self.assertEqual(result['status'], 'proven')
        self.assertEqual(result['measurement']['end_a'], '2027-03-31T23:59:00-04:00')
        self.assertEqual(case['advice']['status'], 'needs_human_review')
        reverse = deterministic_review(b, a, now)
        self.assertEqual(reverse['status'], 'rejected')
        self.assertIn('pays 0', reverse['counterexample_attempt'])
        for change in ({'endDate': b['endDate']}, {'question': 'A different game by March?'},
                       {'additionalContext': 'Include early access.'}, {'version': 'v2'},
                       {'description': a['description'].replace('will not qualify', 'will qualify')}):
            self.assertEqual(deterministic_review({**a, **change}, b, now)['status'], 'needs_review')


class FollowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.cfg = {**load_config(), 'discovery_stream_seconds': 4}
        from polyarb.certificates import checked_market
        from unittest.mock import Mock
        client = DemoClient(self.store)
        client.http = Mock()
        client.http.get.return_value = []
        with patch('polyarb.certificates.utc', return_value=utc(client.clock)):
            self.a, self.b = [checked_market(client, m['id']) for m in fixtures()[-2:]]
        records, _ = client.books(['demo-150-no', 'demo-100-yes'])
        self.now = client.clock
        for m in (self.a, self.b):
            m['_fetched_at'] = utc(self.now)
        self.markets = {m['id']: m for m in (self.a, self.b)}
        self.state = DepthState(records)
        self.state.reset('connection')
        ids = []
        for r in records.values():
            # Mock the REST transport only inside the isolated test store.
            r.pop('snapshot_id')
            ids.append(self.store.evidence('book', {**r, 'origin': 'live'}))
            self.state.ingest([dict(r['raw'], event_type='book')], self.now, {'seq': 1})
        self.c = {'a': self.a['id'], 'b': self.b['id'], 'id': 'pair', 'constraint_ids': ids,
                  'status': 'quote_blocked', 'review': deterministic_review(self.a, self.b, self.now)}
        self.pair, self.legs = admit(self.c, self.markets, self.store, self.now, self.cfg)

    def test_no_changed_proofs_or_unbound_minimums(self):
        for change in ({'constraint_ids': ['missing', 'ref']},
                       {'review': {**self.c['review'], 'rule_hash_b': 'stale'}},
                       {'review': {'status': 'needs_human_review'}}):
            with self.assertRaises(Blocked):
                admit({**self.c, **change}, self.markets, self.store, self.now, self.cfg)

    def test_push_depth_keeps_temporal_and_cash_gates(self):
        records = self.state.capture(self.legs)
        def check(delay):
            return observe(self.pair, records, self.now+delay, self.cfg)
        self.assertEqual(check(0)['status'], 'positive_conditional_quote')
        self.assertFalse(check(0)['best']['request_latency_measured_a'])
        self.assertEqual(check(31)['status'], 'stale_book')
        self.assertEqual(check(301)['status'], 'stale_metadata')
        self.a['orderMinSize'] = '99999'
        self.assertIn('below_minimum_cash', check(0)['status'])
        records['demo-150-no']['received_at'] -= 3
        self.assertEqual(check(0)['status'], 'invalid_book_timestamps')
        records['demo-150-no']['sent_at'] -= 3
        self.assertEqual(check(0)['status'], 'future_book_timestamp_or_clock_skew')
        records['demo-150-no']['raw']['timestamp'] = int((self.now-3)*1000)
        self.assertEqual(check(0)['status'], 'asynchronous_books')
        records['demo-150-no']['connection_session'] = 'other'
        self.assertEqual(check(0)['status'], 'connection_mismatch')

    def test_depth_replay_distinguishes_same_price_from_same_quantity(self):
        from polyarb.timing import compare_recovery
        records=self.state.capture(self.legs)
        leg=records['demo-100-yes']
        def compare():
            ids=[self.store.evidence('book',records[k]) for k in ('demo-150-no','demo-100-yes')]
            c=dict(self.c,book_ids=ids,stream_checked_at=utc(self.now))
            return compare_recovery(self.store,c,self.markets,self.cfg)
        self.assertTrue(compare()['same_depth'])
        best=min(leg['raw']['asks'],key=lambda v:float(v['price']))
        best['size']=str(float(best['size'])+1)
        result=compare()
        self.assertTrue(result['same_prices'])
        self.assertFalse(result['same_top'])
        self.assertFalse(result['same_depth'])
        leg['connection_session']='other'
        with self.assertRaisesRegex(Blocked,'connection_mismatch'):
            compare()
        leg['constraints_source_snapshot']='wrong'
        with self.assertRaisesRegex(Blocked,'different_constraint_sources'):
            compare()
        self.assertFalse(self.store.trades())

    def test_numbered_gap_missing_sequence_and_epoch_restart_reset_depth(self):
        state = DepthState(['t'], check_sequences=True)
        full = dict(event_type='book', asset_id='t', timestamp='10', epoch='A', seq=41)
        def change(**fields):
            return dict(event_type='price_change', timestamp='11', price_changes=[
                dict(asset_id='t', price='.1', size='1', side='SELL', **fields)])
        for bad in (change(epoch='A', seq=44), change(epoch='B', seq=43), change()):
            state.reset('new')
            state.ingest([full, change(epoch='A', seq=42)], 11, {})
            with self.assertRaisesRegex(Blocked, 'sequence'):
                state.ingest([bad], 12, {})
            self.assertFalse(state.cache)

    def test_unnumbered_subscription_then_numbered_changes(self):
        state = DepthState(['t'], check_sequences=True)
        book = dict(event_type='book', asset_id='t', timestamp='10')
        state.ingest([book], 10, {})
        def change(seq):
            return dict(event_type='price_change', timestamp='11', price_changes=[
                dict(asset_id='t', price='.1', size='1', side='SELL', epoch='A', seq=seq)])
        state.ingest([change(30340), change(30341)], 11, {})
        self.assertEqual(state.sequences['t'], ('A', 30341))
        state.ingest([change(30340), change(30341), dict(book, epoch='A', seq=9)], 12, {})
        self.assertEqual(state.receipts['t'], 11)
        self.assertTrue(state.cache['t']['asks'])
        state.ingest([dict(book, timestamp='13')], 13, {})
        self.assertFalse(state.sequences)
        state.ingest([change(1) | {'timestamp':'14'}], 14, {})
        self.assertEqual(state.sequences['t'], ('A', 1))

    def test_repeat_observations_are_not_new_pairs_or_orders(self):
        self.store.put('run_markets', 'sample', self.markets)
        result = {'id': 'sample', 'candidates': [self.c, {**self.c, 'status': 'deferred_by_book_budget'}]}
        clock = [self.now]
        with patch('polyarb.follow.Collector') as factory, patch('polyarb.follow.available', return_value=True), \
                patch('polyarb.follow.time') as timer:
            timer.time.side_effect = timer.monotonic.side_effect = lambda: clock[0]
            timer.sleep.side_effect = lambda delta: clock.__setitem__(0, clock[0]+delta)
            collector = factory.return_value
            collector.fatal = None
            collector.state = self.state
            collector.status = dict(frames=2, reconnects=0)
            collector.capture.side_effect = self.state.capture
            collector.snapshot_status.side_effect = lambda at: dict(
                state='connected', connection_healthy=True, connection_session='connection', updated_at=utc(at))
            report = follow(self.store, result, self.cfg)
            collector.stop.assert_called_once()
        self.assertEqual(report['covered_seconds'], 2)
        self.assertEqual(report['observations'], {'positive_conditional_quote': 2})
        self.assertEqual(report['positive_pairs'], 1)
        self.assertTrue(self.store.get('discovery_tick','sample/2')['rows'][0]['refs'])
        self.assertFalse(self.store.trades())

    def test_repeated_handshake_failure_releases_worker_without_credit(self):
        self.store.put('run_markets','run',self.markets)
        self.store.put('control','watch',True)
        cfg=dict(self.cfg,background=True,discovery_stream_seconds=60)
        result=dict(id='run',config=cfg,mode='LIVE_PUBLIC_DATA_PAPER_ONLY',candidates=[self.c],
                    valid_quotes=0,positive_snapshot_quotes=0,trades_this_run=[],execution_errors=[])
        clock=[self.now]
        with patch('polyarb.follow.Collector') as factory, patch('polyarb.follow.available',return_value=True), \
                patch('polyarb.follow.time') as timer:
            timer.time.side_effect=timer.monotonic.side_effect=lambda:clock[0]
            timer.sleep.side_effect=lambda delta:clock.__setitem__(0,clock[0]+delta)
            stream=factory.return_value
            stream.fatal=None
            stream.state=self.state
            stream.status=dict(frames=0,reconnects=2)
            stream.capture.return_value={}
            stream.snapshot_status.return_value=dict(connection_healthy=False,state='reconnecting')
            r=follow(self.store,result,cfg,paper=True)
            stream.stop.assert_called_once()
        self.assertEqual(r['state'],'no_frames_retry_next_scan')
        self.assertEqual(clock[0]-self.now,16)
        self.assertEqual((r['covered_seconds'],r['recovered_pairs'],r['positive_pairs']),(0,0,0))

    def test_recovered_cost_can_be_replayed_without_granting_rule_approval(self):
        from copy import deepcopy
        from polyarb.follow import recover
        from polyarb.observation_window import replay_cost
        self.c.update(quote_error='stale_book',first_quote=True)
        run=dict(id='round',config=self.cfg,candidates=[self.c])
        records=self.state.capture(self.legs)
        # The test transport is local. Use unique tape references per side.
        for i,r in enumerate(records.values()):
            r['tape_ref']=dict(file='test',seq=i+1,tape_session='test')
        bases={}
        for tid,rest in self.legs.items():
            base=dict(rest,method='POST /books')
            base.pop('snapshot_id')
            bases[tid]=dict(base,snapshot_id=self.store.evidence('book',base))
            records[tid]['constraints_source_snapshot']=bases[tid]['snapshot_id']
        self.c['constraint_ids']=[r['snapshot_id'] for r in bases.values()]
        curves={}
        row=observe(self.pair,records,self.now,self.cfg,curves,bases)
        ticks=[dict(session='round',at=self.now,rows=[row],stream=dict(state='connected',
                    connection_session='connection',connection_healthy=True,updated_at=utc(self.now)))]
        self.assertTrue(recover(self.store,run,self.markets,records,curves,1,self.now))
        def read(c,trace=ticks):
            return replay_cost(self.store,run,c,self.markets,trace)
        proven=read(self.c)
        self.assertEqual(proven['state'],'cost_matched',proven)
        self.assertEqual(proven['certificate'],'bound')
        self.assertEqual(proven['clarifications'],'checked_empty')
        old=deepcopy(self.c)
        old['review'].pop('certificate')
        receipt=read(old)
        self.assertEqual(receipt['certificate'],'missing_or_mismatched')
        self.assertEqual(receipt['state'],'cost_matched')
        self.assertNotIn('net_floor',receipt)
        altered=deepcopy(self.c)
        altered['curve']['best']['spend']='0'
        swapped=deepcopy(ticks)
        swapped[0]['rows'][0]['best']['spend']='0'
        self.assertEqual(read(altered,swapped)['reason'],'recomputed_cost_mismatch')
        lost=deepcopy(ticks)
        lost[0]['stream']['connection_session']='other'
        self.assertEqual(read(self.c,lost)['reason'],'book_tick_mismatch')
        changed=deepcopy(self.c)
        changed['book_ids'].reverse()
        self.assertEqual(read(changed)['state'],'unknown')

    def test_stream_bound(self):
        path = Path(self.store.directory)/'config.json'
        for value in (-1, True, 181, 1.2):
            path.write_text(json.dumps({'discovery_stream_seconds': value}))
            with self.assertRaisesRegex(Blocked, 'discovery_stream_seconds'):
                load_config(path)

    def test_recover_only_same_tick_and_keep_constraints_and_initial_failure(self):
        from polyarb.follow import recover,summarize
        from polyarb.util import digest
        self.c.update(quote_error='stale_book',first_quote=True)
        result=dict(id='round',config=self.cfg,candidates=[self.c],valid_quotes=0,positive_snapshot_quotes=0)
        records=self.state.capture(self.legs)
        curves={}
        self.assertIn('best',observe(self.pair,records,self.now,self.cfg,curves))
        for change in ({'connection_session':'second'},{'constraints_source_snapshot':'wrong'},
                       {'received_at':self.now-40,'sent_at':self.now-40},{'origin':'synthetic'},{'tape_ref':None}):
            invalid={**records,'demo-100-yes':{**records['demo-100-yes'],**change}}
            self.assertFalse(recover(self.store,result,self.markets,invalid,curves,1,self.now))
            self.assertNotIn('stream_tick',self.c)
        self.assertTrue(recover(self.store,result,self.markets,records,curves,2,self.now))
        self.assertFalse(recover(self.store,result,self.markets,records,curves,3,self.now))
        self.assertEqual(self.c['stream_tick'],2)
        self.assertEqual(self.c['initial_quote']['quote_error'],'stale_book')
        for key in self.c['book_ids']:
            self.assertEqual(digest(self.store.get('book',key)),key)
        report={}
        summarize(result,report)
        self.assertEqual(report['recovered_by_reason'],{'stale_book':1})
        self.assertEqual(result['rest_valid_quotes'],0)
        self.assertEqual(result['valid_quotes'],1)

    def test_follow_paper_worker_routes_a_recovered_signal_once(self):
        self.store.put('run_markets','run',self.markets)
        self.store.put('control','watch',True)
        self.c.update(quote_error='asynchronous_books',first_quote=True)
        cfg=dict(self.cfg,background=True)
        result=dict(id='run',config=cfg,mode='LIVE_PUBLIC_DATA_PAPER_ONLY',candidates=[self.c],
                    valid_quotes=0,positive_snapshot_quotes=0,trades_this_run=[],execution_errors=[])
        clock=[self.now]
        with patch('polyarb.follow.Collector') as factory, patch('polyarb.follow.available',return_value=True), \
                patch('polyarb.follow.time') as timer,patch('polyarb.pipeline.paper_choices',return_value=([],['recheck'])) as execute:
            timer.time.side_effect=timer.monotonic.side_effect=lambda:clock[0]
            timer.sleep.side_effect=lambda delta:clock.__setitem__(0,clock[0]+delta)
            stream=factory.return_value
            stream.fatal=None
            stream.state=self.state
            stream.status=dict(frames=2,reconnects=0)
            stream.capture.side_effect=self.state.capture
            stream.snapshot_status.side_effect=lambda at:dict(
                state='connected',connection_healthy=True,connection_session='connection',updated_at=utc(at))
            r=follow(self.store,result,cfg,paper=True)
        execute.assert_called_once()
        self.assertEqual(r['recovered_pairs'],1)
        self.assertEqual(result['positive_snapshot_quotes'],1)
        self.assertEqual(result['execution_errors'],['recheck'])
        self.assertFalse(self.store.trades())

    def test_shared_token_rebinds_only_equal_constraints(self):
        from polyarb.follow import bind
        records=self.state.capture(self.legs)
        x=records['demo-150-no']
        x['constraints_source_snapshot']='another-batch'
        row=observe(self.pair,records,self.now,self.cfg,{},self.legs)
        self.assertEqual(row['constraints'],self.c['constraint_ids'])
        self.assertEqual(x['constraints_source_snapshot'],'another-batch')
        for k,v in [('min_order_size','999'),('tick_size','0.33'),('market','wrong'),('neg_risk',True),('asset_id','other')]:
            changed={**records,'demo-150-no':{**x,'raw':{**x['raw'],k:v}}}
            with self.assertRaisesRegex(Blocked,'stream_constraints_differ'):
                bind(changed,self.legs)
