from copy import deepcopy
from decimal import Decimal
from inspect import signature
from unittest import TestCase
from unittest.mock import patch

from polyarb.demo import DEMO_NOW
from polyarb.util import Blocked, digest, utc
from polyarb.workbench_watch import watch_pair
import test_workbench
from test_workbench_watch import Socket


class WorkbenchPushStudy(TestCase):
    def setUp(self):
        self.fixture=test_workbench.WorkbenchTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.now=self.fixture.now
        self.events=[dict(r['raw'],event_type='book',epoch='numbered',seq=1)
                     for r in self.fixture.books.values()]
        self.enterContext(patch('polyarb.certificates.utc',return_value=DEMO_NOW))

    def scout(self, frames, sides, constraints, cfg, *, stopped):
        ws=Socket(frames)
        result=watch_pair(sides,constraints,cfg,connect=lambda timeout:ws,timeout_error=TimeoutError,
                          stopped=stopped,wall=lambda:self.now,monotonic=lambda:0,
                          **({'retain_trace':True} if 'retain_trace' in signature(watch_pair).parameters else {}))
        self.assertTrue(ws.closed)
        return result

    def run_sample(self, frames):
        # Stamp the synthetic REST envelope after setting the exchange time.
        book=self.fixture.books['demo-150-no']
        book['raw']['timestamp']=int((self.now-31)*1000)
        book.pop('snapshot_id')
        book['snapshot_id']=digest(book)
        def watch(*a,**k):
            return self.scout(frames,*a,**k)
        return self.fixture.run_sample(quantity='20',watch=watch)

    def test_prices_public_push_as_study_even_when_rest_retake_is_stale(self):
        row=self.run_sample([self.events])
        self.assertEqual(row['reason'],'stale_book')
        self.assertIn('push_study',row)
        self.assertEqual(row['push_study']['decision'],'positive_conditional_quote')
        self.assertEqual(row['push_study']['requested']['quantity'],Decimal(20))
        self.assertFalse(row['push_study']['execution_ready'])
        self.assertNotIn('push_trace',row['retake'])
        self.assertEqual(self.fixture.client.book_requests,2)
        self.fixture.history.save(row)
        saved=self.fixture.history.read(row['id'])
        self.assertEqual(saved['push_study']['decision'],'positive_conditional_quote')

    def test_valid_push_cannot_vouch_for_a_broken_rest_snapshot(self):
        row=self.run_sample([self.events])
        self.assertEqual(row['push_study']['decision'],'positive_conditional_quote')
        self.assertEqual(row['reason'],'stale_book')
        row['records']=deepcopy(row['records'])
        row['records'][0]['snapshot_id']='wrong'
        self.fixture.history.save(row)
        with self.assertRaisesRegex(Blocked,'workbench_clock_history_mismatch'):
            self.fixture.history.read(row['id'])

    def test_unknown_delta_sequence_does_not_price_the_push(self):
        initial=deepcopy(self.events)
        initial[0]['timestamp']=int((self.now-31)*1000)
        initial[0].pop('seq')
        initial[0].pop('epoch')
        delta=dict(event_type='price_change',timestamp=int(self.now*1000),market=initial[0]['market'],
                   price_changes=[dict(asset_id=initial[0]['asset_id'],side='SELL',price='0.35',size='21')])
        row=self.run_sample([initial,[delta]])
        self.assertEqual(row['retake']['status'],'synchronized_signal')
        self.assertEqual(row['push_study']['decision'],'push_study_sequence_unknown')
        self.assertFalse(row['push_study']['execution_ready'])

    def test_tampered_history_refuses_to_show_saved_study(self):
        row=self.run_sample([self.events])
        row['push_study']['trace']['frames'][0]['events'][0]['asks'][0]['size']='1'
        self.fixture.history.save(row)
        with self.assertRaisesRegex(Blocked,'push_study_history_mismatch'):
            self.fixture.history.read(row['id'])

    def test_numbered_delta_with_prior_snapshot_can_change_study_quote(self):
        initial=deepcopy(self.events)
        initial[0]['timestamp']=int((self.now-31)*1000)
        delta=dict(event_type='price_change',market=initial[0]['market'],timestamp=int(self.now*1000),
                   price_changes=[dict(asset_id=initial[0]['asset_id'],side='SELL',price='0.35',size='21',
                                       epoch='numbered',seq=2)])
        row=self.run_sample([initial,[delta]])
        self.assertEqual(row['retake']['status'],'synchronized_signal')
        self.assertEqual(row['push_study']['decision'],'positive_conditional_quote')
        self.assertEqual(row['reason'],'stale_book')

    def test_study_capture_limit_keeps_the_existing_rest_retake(self):
        with patch('polyarb.workbench_watch.MAX_STUDY_BYTES',8):
            row=self.run_sample([self.events])
        self.assertEqual(row['retake']['status'],'synchronized_signal')
        self.assertEqual(row['retake']['push_study_gate'],'push_study_trace_limit')
        self.assertNotIn('push_study',row)
        self.assertEqual(self.fixture.client.book_requests,2)
