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
