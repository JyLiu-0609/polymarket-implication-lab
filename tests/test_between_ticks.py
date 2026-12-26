import unittest
from polyarb.between_ticks import compare
from polyarb.util import Blocked


def frame(seq,leg,ex,rx,conn='live'):
    return (conn,'file','tape',seq,leg),(ex,rx)


def tick(at,left,right,sync=False,conn='live'):
    refs=[dict(file='file',tape_session='tape',seq=x) for x in (left,right)]
    row=dict(id='c',status='no_positive_size' if sync else 'asynchronous_books',
             synchronized=sync,refs=refs)
    return dict(at=at,session='run',rows=[row],
                stream=dict(connection_session=conn,state='connected',connection_healthy=True,updated_at=at))


class Intervals(unittest.TestCase):
    def run_case(self, *extra, end=4, sync=False):
        return compare(dict([frame(1,'a',1,1),frame(2,'b',4.1,4.1),*extra]),
                       [tick(5.,1,2),tick(7.,end,2,sync)],{'c':['a','b']},10,2)

    def test_short_sync_not_credited_after_next_frame(self):
        r=self.run_case(frame(3,'a',5.8,5.8),frame(4,'a',6.4,6.4))
        self.assertEqual((r['triggered'],r['earlier'],r['added_requests']),(1,1,1))
        r=self.run_case(frame(3,'a',6,6),frame(4,'a',6.11,6.1))
        self.assertEqual(r['added_requests'],0)
        r=self.run_case(frame(3,'a',6,6),frame(4,'a',6.11,6.11))
        self.assertEqual(r['added_requests'],1)

    def test_two_updates_in_same_frame_are_indivisible(self):
        trace=dict([frame(1,'a',1,1),frame(2,'b',4,4),frame(3,'a',5,5.1),
                    frame(3,'b',7.1,5.1),frame(4,'b',8.3,6.8)])
        # First update alone appears aligned, but the second changes the same frame.
        r=compare(trace,[tick(5,1,2),tick(7,3,4)],{'c':['a','b']},10,2)
        self.assertEqual((r['triggered'],r['earlier']),(0,0))

    def test_exact_skew_limit_is_allowed(self):
        trace=dict([frame(1,'a',1,1),frame(2,'b',4,4),frame(3,'a',6,6)])
        r=compare(trace,[tick(5,1,2),tick(7,3,2,True)],{'c':['a','b']},10,2)
        self.assertEqual((r['intervals'],r['earlier'],r['periodic']),(1,1,1))

    def test_keeps_lost_sync_and_does_not_retry(self):
        trace=dict([frame(1,'a',1,1),frame(2,'b',4,4),frame(3,'a',5.1,5.1),
                    frame(4,'a',6.3,5.15),frame(5,'b',6.9,6.9)])
        r=compare(trace,[tick(5,1,2),tick(7,4,5,True)],{'c':['a','b']},10,2)
        self.assertEqual((r['periodic'],r['earlier'],r['lost_requests']),(1,0,1))

    def test_late_trigger_is_clamped_not_backdated(self):
        trace=dict([frame(1,'a',1,1),frame(2,'b',5,5),frame(3,'a',6.999,6.999)])
        r=compare(trace,[tick(5,1,2),tick(7,3,2,True)],{'c':['a','b']},10,2)
        self.assertEqual((r['periodic'],r['earlier'],r['advanced']),(1,1,0))

    def test_gap_or_stale_pointer_cannot_add_credit(self):
        trace=dict([frame(1,'a',1,1),frame(2,'b',4,4),frame(3,'a',5.1,5.1)])
        for right in [tick(7,1,2),tick(7,3,2,True,'reconnect'),tick(12,3,2,True)]:
            r=compare(trace,[tick(5,1,2),right],{'c':['a','b']},10,2)
            self.assertEqual(r['intervals'],0)
            self.assertEqual(sum(r['excluded'].values()),1)
            self.assertIsNone(r['added_requests'])

    def test_no_new_message_endpoint_only_and_chronology(self):
        r=self.run_case(end=1)
        self.assertEqual((r['intervals'],r['triggered'],r['earlier']),(1,0,0))
        with self.assertRaises(Blocked):
            self.run_case(frame(3,'a',5.1,6.2),frame(4,'a',6.4,6))


class Report(unittest.TestCase):
    def test_first_four_keep_incomplete_and_never_replace(self):
        from scripts.replay_between_ticks import cohort
        rows=[dict(id=i,at=i,state='failed' if i==2 else 'complete') for i in range(6)]
        self.assertEqual(cohort(rows[::-1],0),rows[1:5])
        for source in (rows[:4],rows[1:],rows+[rows[1]]):
            with self.assertRaises(Blocked):
                cohort(source,0)

    def test_repeated_wins_and_missing_holdout_do_not_create_coverage(self):
        from scripts.replay_between_ticks import verify,encode,recount
        path=encode(dict(checks=[[2,True,True,False,False],[3,False,True,True,True],
                                 [7,False,True,True,True]]))
        self.assertEqual(path[:6],'=+---+')
        counts=recount([path])
        self.assertEqual((counts['wins'],counts['added_requests']),(2,0))
        meta=dict(requests=1,first=0,repeat=1)
        row=dict(meta,state='matched',at=1,counts=counts,paths=[path],advanced=2,
                 triggered=2,excluded={'missing':26})
        report=dict(delay_ms=100,after=0,rounds=[row]+[dict(meta,state='unknown',at=i,reason='incomplete')
                                                       for i in (2,3,4)])
        self.assertEqual(verify(report)['unverified'],3)
        row['counts']['added_requests']=1
        with self.assertRaises(Blocked):
            verify(report)
