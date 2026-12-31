"""Offline socket fixtures. They do not measure live feed quality."""
import json
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from polyarb import workbench, workbench_watch as stream
from polyarb.demo import DEMO_NOW
from polyarb.util import Blocked, digest, dumps
import test_workbench
from test_workbench_watch import Socket


class WaitReceipts(TestCase):
    def setUp(self):
        self.fx = test_workbench.WorkbenchTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.enterContext(patch('polyarb.certificates.utc', return_value=DEMO_NOW))
        self.history = self.fx.history
        self.now = self.fx.now
        self.a, self.b = [dict(r['raw'], event_type='book', epoch='session', seq=1)
                          for r in self.fx.books.values()]
        r = self.fx.books[self.a['asset_id']]
        r['raw']['timestamp'] = int((self.now - 31) * 1000)
        r.pop('snapshot_id')
        r['snapshot_id'] = digest(r)
        self.stale = dict(self.a, timestamp=r['raw']['timestamp'])

    def sample(self, frames, opt_in=True):
        sock = Socket(frames)
        def watch(sides, books, cfg, *, stopped):
            return stream.watch_pair(sides, books, cfg, connect=lambda _: sock,
                                     timeout_error=TimeoutError, stopped=stopped,
                                     wall=lambda: self.now, monotonic=lambda: 0,
                                     retain_trace=opt_in)
        row = self.fx.run_sample(watch=watch, compare_push=opt_in)
        self.assertTrue(sock.closed)
        return row

    def reopen(self, row):
        self.history.save(row)
        stored = self.history.read(row['id'], include_replay=True)
        return workbench.study_view(stored)['wait_detail']

    def test_replay_wait_without_treating_heartbeat_as_a_leg_or_repricing(self):
        row = self.sample([[self.stale, self.b], 'PONG', [dict(self.b, seq=2)]])
        self.assertEqual(row['reason'], 'stale_book')
        self.assertIsNone(row['result'])
        self.assertNotIn('push_study', row)
        self.assertEqual(self.fx.client.book_requests, 1)
        detail = self.reopen(row)
        self.assertEqual(detail['state'], 'replayed')
        self.assertEqual((detail['frames'], detail['heartbeats'], detail['depth_frames']), (3, 1, 2))
        self.assertEqual(detail['elapsed'], 0)
        self.assertEqual([leg['updates'] for leg in detail['legs']], [1, 2])
        self.assertEqual([leg['stale_on_receipt'] for leg in detail['legs']], [1, 0])
        self.assertEqual(detail['states'], {'stale_book': 2})
        self.assertEqual(detail, workbench.study_view(row)['wait_detail'])
        self.assertNotIn('wait_detail', self.history.read(row['id']))
        with self.assertRaisesRegex(Blocked, 'no_archived_price'):
            self.history.reprice(row['id'], '12')

    def test_missing_leg_differs_from_no_messages_and_from_nondepth(self):
        for frames, expected in [([], [0, 0]), (['PONG'], [0, 0]),
                                 ([dict(event_type='last_trade_price')], [0, 0]),
                                 ([[self.a]], [1, 0]), ([[self.b]], [0, 1])]:
            with self.subTest(frames=len(frames)):
                detail = self.reopen(self.sample(frames))
                self.assertEqual(detail['state'], 'replayed')
                self.assertEqual([leg['updates'] for leg in detail['legs']], expected)
                self.assertEqual(detail['depth_frames'], sum(expected))
                self.assertEqual(detail['frames'], len(frames))

    def test_original_gate_and_push_gate_can_disagree(self):
        skew = dict(self.a, timestamp=int((self.now - 3)*1000))
        row = self.sample([[skew, self.b]])
        self.assertEqual(row['reason'], 'stale_book')
        self.assertEqual(self.reopen(row)['states'], {'asynchronous_books': 1})

    def test_no_opt_in_and_legacy_are_not_promoted(self):
        row = self.sample([[self.stale, self.b]], opt_in=False)
        self.assertNotIn('wait_evidence', row)
        self.assertEqual(self.reopen(row)['state'], 'summary_only')
        old = deepcopy(row)
        old['id'] = 'f'*32
        del old['retake']['depth_observation']
        detail = self.reopen(old)
        self.assertEqual(detail['state'], 'unknown')
        self.assertIsNone(detail['legs'])
        self.assertIsNone(detail['elapsed'])
        self.assertIsNone(detail['depth_frames'])

    def test_trace_cap_keeps_rejection_and_never_replays_a_prefix(self):
        row = self.sample([[self.a], [dict(event_type='trade', note='x'*50000)]])
        self.assertNotIn('wait_evidence', row)
        self.assertEqual(row['retake']['push_study_gate'], 'push_study_trace_limit')
        self.assertEqual(self.reopen(row)['state'], 'summary_only')
        self.assertEqual(row['status'], 'blocked')

    def test_recompute_dont_trust_labels_or_accept_a_changed_trial(self):
        original = self.sample([[self.stale, self.b], 'PONG'])
        self.assertIn('wait_evidence', original)
        for n, change in enumerate((
            lambda r: r['retake']['depth_observation']['legs'][0].update(updates=99),
            lambda r: r['retake'].update(frames=1),
            lambda r: r['retake'].update(last_gate='asynchronous_books'),
            lambda r: r['wait_evidence']['frames'][0].update(frame=2),
            lambda r: r['wait_evidence']['frames'][0].update(received_at=self.now+1),
            lambda r: r['wait_evidence']['frames'][0]['events'][0].update(market='other'),
            lambda r: r['wait_evidence']['frames'][0]['events'][0].update(timestamp=int(self.now*1000)),
            lambda r: r['wait_evidence'].update(elapsed=-1),
            lambda r: r.update(push_comparison_requested=False),
            lambda r: r.update(id='e'*32),
        )):
            with self.subTest(case=n):
                row = deepcopy(original)
                change(row)
                with self.assertRaisesRegex(Blocked, 'workbench_wait_history_mismatch'):
                    workbench.verify_history_row(json.loads(dumps(row)))

    def test_synchronized_signal_stays_on_existing_success_path(self):
        row = self.sample([[self.a, self.b]])
        self.assertEqual(row['retake']['status'], 'synchronized_signal')
        self.assertNotIn('wait_evidence', row)
        self.assertEqual(self.fx.client.book_requests, 2)
        self.history.save(row)
        self.assertEqual(self.history.read(row['id'])['push_study']['decision'], 'positive_conditional_quote')

    def test_timeout_before_subscription_cannot_claim_eight_seconds_of_silence(self):
        ticks = iter([0, 9])
        sock = Socket([])
        def watch(sides, books, cfg, *, stopped):
            return stream.watch_pair(sides, books, cfg, connect=lambda _: sock,
                                     timeout_error=TimeoutError, stopped=stopped,
                                     monotonic=lambda: next(ticks), retain_trace=True)
        row = self.fx.run_sample(watch=watch, compare_push=True)
        self.assertEqual(row['retake']['status'], 'retake_watch_timeout')
        detail = self.reopen(row)
        self.assertEqual(detail['state'], 'unknown')
        self.assertIsNone(detail['elapsed'])
        self.assertIsNone(detail['legs'])

    def test_out_of_window_receipt_is_not_promoted_by_a_longer_end_clock(self):
        row = self.sample([[self.stale, self.b]])
        proof = row['wait_evidence']
        proof.update(elapsed=8.6, end=self.now+8.6)
        proof['frames'][0]['received_at'] = self.now + 8.5
        row['finished_at'] = stream.utc(self.now+8.7)
        for leg in row['retake']['depth_observation']['legs']:
            leg['last_received_at'] = stream.utc(self.now+8.5)
        with self.assertRaisesRegex(Blocked, 'workbench_wait_history_mismatch'):
            workbench.verify_history_row(json.loads(dumps(row)))

    def test_inconsistent_legacy_leg_counts_are_unknown(self):
        row = self.sample([[self.b]], opt_in=False)
        row['retake']['depth_observation']['legs'][0]['updates'] = -5
        detail = self.reopen(row)
        self.assertEqual(detail['state'], 'unknown')
        self.assertIsNone(detail['legs'])

    def test_storage_cap_drops_wait_before_the_rest_rejection(self):
        row = self.sample([[self.stale, self.b]])
        self.assertIn('wait_evidence', row)
        row['padding'] = ''
        row['padding'] = 'x' * (512*1024-len(dumps(row).encode())+20)
        detail = self.reopen(row)
        self.assertEqual(detail['state'], 'summary_only')
        self.assertEqual(self.history.read(row['id'])['reason'], 'stale_book')
        self.assertEqual(row['retake']['push_study_gate'], 'push_study_trace_limit')

    def test_heartbeat_before_a_real_signal_preserves_the_successful_study(self):
        row = self.sample(['PONG', [self.a,self.b]])
        self.assertEqual(row['retake']['frames'], 2)
        self.assertEqual(row['push_study']['decision'], 'positive_conditional_quote')
        self.assertNotIn('wait_evidence', row)
        self.history.save(row)
        self.history.read(row['id'])

    def test_frame_cap_is_not_a_timeout(self):
        row = self.sample(['PONG']*stream.MAX_FRAMES)
        self.assertEqual(row['retake']['status'], 'retake_frame_limit')
        view = self.reopen(row)
        self.assertEqual(view['state'], 'replayed')
        self.assertEqual(view['heartbeats'], stream.MAX_FRAMES)
        self.assertEqual(view['depth_frames'], 0)

    def test_connection_setup_is_never_credited_to_the_subscribed_interval(self):
        from polyarb.util import utc
        stamps = iter([0, 2, 2, 2, 3, 3, 3.5])
        times = iter([self.now + 2, self.now + 3, self.now + 3.5])
        sock = Socket([[self.stale, self.b]])
        def watch(sides, books, cfg, *, stopped):
            return stream.watch_pair(sides, books, cfg, connect=lambda _: sock,
                                     timeout_error=TimeoutError, stopped=stopped,
                                     wall=lambda: next(times), monotonic=lambda: next(stamps),
                                     retain_trace=True)
        clocks = iter([self.now, self.now, self.now, self.now + 4])
        from decimal import Decimal
        row = workbench.sample('100', '101', Decimal('20'), self.fx.cfg, self.fx.client,
                               clock=lambda: next(clocks), watch=watch, compare_push=True)
        self.assertEqual(row['finished_at'], utc(self.now + 4))
        self.assertEqual(row['wait_evidence']['remaining'], 6)
        self.assertEqual(self.reopen(row)['elapsed'], 1.5)

    def test_a_modified_timeout_body_is_bound_to_its_saved_summary(self):
        import sqlite3
        row = self.sample([[self.stale, self.b]])
        self.history.save(row)
        del row['wait_evidence']
        with sqlite3.connect(self.history.path) as db:
            db.execute('UPDATE samples SET body=? WHERE id=?', (dumps(row), row['id']))
        with self.assertRaisesRegex(Blocked, 'workbench_history_identity_mismatch'):
            self.history.read(row['id'])

    def test_final_received_clocks_are_compared_to_rest_not_to_each_other(self):
        row = self.sample([[self.stale, self.b], [dict(self.b, seq=2)]])
        clocks = self.reopen(row)['last_clocks']
        self.assertEqual(clocks[0], {'received_age': 31.0, 'from_first': 0.0})
        self.assertAlmostEqual(clocks[1]['from_first'], 0)
        row = self.sample([[self.stale]], opt_in=False)
        self.assertIsNone(self.reopen(row)['last_clocks'][1])

    def test_summary_does_not_invent_a_timestamp_or_accept_a_post_window_receipt(self):
        row = self.sample([[self.stale, self.b]], opt_in=False)
        first, second = row['retake']['depth_observation']['legs']
        first['last_received_at'] = stream.utc(self.now+60)
        second['last_exchange_at'] = None
        self.assertEqual(self.reopen(row)['last_clocks'], [None, None])

    def test_initial_and_last_exchange_can_differ_despite_just_one_message(self):
        row = self.sample([[dict(self.a, timestamp=int((self.now-5)*1000))]])
        view = self.reopen(row)
        self.assertEqual(view['legs'][0]['exchange_advances'], 0)
        self.assertEqual(view['last_clocks'][0], {'received_age': 5.0, 'from_first': 26.0})

    def test_singleton_waits_have_a_denominator_and_reopen_by_exact_revision(self):
        from polyarb.repeat_books import history, original
        self.assertEqual(history(self.history)['waits']['timing_failures'], 0)
        row = self.sample([[self.stale, self.b], 'PONG'])
        self.history.save(row)
        view = history(self.history)
        self.assertEqual(view['comparable'], 0)
        report = view['waits']
        self.assertEqual(report['timing_failures'], 1)
        self.assertEqual(report['timeouts'], 1)
        self.assertEqual(report['frame_limits'], 0)
        item, = report['rows']
        self.assertEqual(item['state'], 'replayed')
        self.assertNotIn('wait_evidence', item)
        self.assertEqual(original(self.history, item['id'], item['revision'])['a'], row['a'])
        with self.assertRaisesRegex(Blocked, 'history_identity_mismatch'):
            original(self.history, item['id'], 'f'*64)

    def test_unobserved_refusal_never_counts_as_a_timeout(self):
        from polyarb.repeat_books import history
        row = self.fx.run_sample()
        self.history.save(row)
        self.assertEqual(history(self.history)['waits'], {
            'timing_failures':1, 'timeouts':0, 'frame_limits':0, 'rows':[]})
