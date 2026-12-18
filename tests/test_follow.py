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
        self.a, self.b = fixtures()[-2:]
        client = DemoClient(self.store)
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
        self.assertEqual(check(0)['status'], 'asynchronous_books')
        records['demo-150-no']['connection_session'] = 'other'
        self.assertEqual(check(0)['status'], 'connection_mismatch')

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

    def test_stream_bound(self):
        path = Path(self.store.directory)/'config.json'
        for value in (-1, True, 181, 1.2):
            path.write_text(json.dumps({'discovery_stream_seconds': value}))
            with self.assertRaisesRegex(Blocked, 'discovery_stream_seconds'):
                load_config(path)
