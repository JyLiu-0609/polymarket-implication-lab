import json
from unittest import TestCase
from polyarb.workbench_watch import watch_pair
import test_workbench


class WorkbenchWatch(TestCase):
    def setUp(self):
        fixture=test_workbench.WorkbenchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.sides=((fixture.a,'no'),(fixture.b,'yes'))
        self.cfg=fixture.cfg
        self.books=fixture.books
        self.now=fixture.now
        self.events=[dict(record['raw'],event_type='book',epoch='run',seq=1)
                     for record in self.books.values()]

    def watch(self, frames):
        ws=Socket(frames)
        out=watch_pair(self.sides,self.books,self.cfg,connect=lambda timeout:ws,timeout_error=TimeoutError,
                       stopped=lambda:False,wall=lambda:self.now,monotonic=lambda:0)
        self.assertTrue(ws.closed)
        return out

    def test_full_fresh_pair_is_a_signal(self):
        self.assertEqual(self.watch([self.events])['status'],'synchronized_signal')

    def test_heartbeat_does_not_rerender_time(self):
        self.events[0]['timestamp']=int((self.now-31)*1000)
        outcome=self.watch([self.events,'PONG'])
        self.assertEqual(outcome['status'],'retake_watch_timeout')
        self.assertEqual(outcome['last_gate'],'stale_book')

    def test_retains_one_leg_missing_and_no_heartbeat_depth_credit(self):
        outcome=self.watch([[self.events[0]],'PONG'])
        self.assertEqual(outcome['status'],'retake_watch_timeout')
        evidence=outcome['depth_observation']
        self.assertEqual(evidence['states'],{'waiting_for_depth':1})
        self.assertEqual([leg['updates'] for leg in evidence['legs']],[1,0])
        self.assertIsNone(evidence['legs'][1]['last_exchange_at'])

    def test_distinguishes_stale_at_delivery_from_exchange_skew(self):
        self.events[0]['timestamp']=int((self.now-31)*1000)
        step=dict(event_type='price_change',timestamp=int((self.now-3)*1000),
                  price_changes=[dict(asset_id=self.events[0]['asset_id'],side='SELL',price='0.35',
                                      size='21',epoch='run',seq=2)])
        outcome=self.watch([self.events,[step]])
        self.assertEqual(outcome['status'],'retake_watch_timeout')
        evidence=outcome['depth_observation']
        self.assertEqual(evidence['states'],{'stale_book':1,'asynchronous_books':1})
        a,b=evidence['legs']
        self.assertEqual((a['updates'],b['updates']),(2,1))
        self.assertEqual((a['stale_on_receipt'],b['stale_on_receipt']),(1,0))
        self.assertEqual((a['exchange_advances'],b['exchange_advances']),(1,0))

    def test_out_of_range_exchange_clock_stays_blocked_without_losing_receipt(self):
        self.events[0]['timestamp']=10**20
        outcome=self.watch([self.events])
        self.assertEqual(outcome['last_gate'],'future_book_timestamp_or_clock_skew')
        leg=outcome['depth_observation']['legs'][0]
        self.assertEqual(leg['updates'],1)
        self.assertIsNone(leg['last_exchange_at'])
        self.assertIsNotNone(leg['last_received_at'])

    def test_book_invalidation_and_sequence_gap_stop_before_a_signal(self):
        self.events[0]['timestamp']=int((self.now-31)*1000)
        outcome=self.watch([self.events,[{'event_type':'tick_size_change'}]])
        self.assertEqual(outcome['status'],'stream_constraint_or_resolution_change_resnapshot')
        event=dict(event_type='price_change',timestamp=int(self.now*1000),
            price_changes=[dict(asset_id=self.events[0]['asset_id'],side='SELL',price='0.35',size='21',
                                epoch='run',seq=3)])
        self.assertEqual(self.watch([self.events,event])['status'],'depth_sequence_gap_or_restart')


class Socket:
    def __init__(self, frames):
        self.frames=iter(frames)
        self.closed=False

    def settimeout(self, seconds):
        pass

    def send(self, payload):
        assert json.loads(payload)['type']=='market'

    def recv(self):
        try:
            raw=next(self.frames)
        except StopIteration as error:
            raise TimeoutError from error
        return raw if isinstance(raw,str) else json.dumps(raw)

    def close(self, *, timeout):
        self.closed=True
