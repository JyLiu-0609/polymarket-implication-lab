"""Clock attribution only. These examples contain no prices."""
from unittest import TestCase


class ClockAttribution(TestCase):
    def test_age_before_arrival_and_while_waiting(self):
        from polyarb.follow_clocks import classify
        self.assertEqual(classify([(65,99),(99,99)],100,30,2),'old_on_receipt')
        self.assertEqual(classify([(69,70),(99,99)],100,30,2),'aged_after_receipt')
        self.assertEqual(classify([(70,70),(72,72)],100,30,2),'within_limits')

    def test_skew_and_bad_timing(self):
        from polyarb.follow_clocks import classify
        self.assertEqual(classify([(96,99),(99,99)],100,30,2),'exchange_only')
        self.assertEqual(classify([(96,96),(96,99)],100,30,2),'arrival_only')
        self.assertEqual(classify([(96,96),(99,99)],100,30,2),'both')
        for times in ([(94,101),(96,99)],[(100,90),(99,99)],[(99,99)],[(99,99),(float('nan'),99)]):
            with self.assertRaises(ValueError):
                classify(times,100,30,2)

    def test_heartbeat_and_wrong_reference(self):
        from polyarb.follow_clocks import receipts
        from pathlib import Path
        import tempfile,gzip,json
        with tempfile.TemporaryDirectory() as d:
            session='a'*32
            path=Path(d)/('20261226T09-'+session+'.jsonl.gz')
            def emit(f,n,**kwargs):
                value=dict(tape_session=session,seq=n,connection_session='one',**kwargs)
                f.write(json.dumps(value)+'\n')
            with gzip.open(path,'wt') as f:
                emit(f,1,kind='subscription',tokens=['1'])
                emit(f,2,kind='events',received_at=99,events=[dict(event_type='book',asset_id='1',timestamp='98')])
                emit(f,3,kind='events',received_at=100,events=[dict(event_type='last_trade_price',asset_id='1',timestamp='100')])
            trace=receipts(Path(d))
            self.assertEqual(trace[('one',path.name,session,2,'1')],(98,99))
            self.assertNotIn(('one',path.name,session,3,'1'),trace)
            with gzip.open(path,'at') as f:
                emit(f,5,kind='gap')
            with self.assertRaises(ValueError):
                receipts(Path(d))

    def test_sum_requires_exact_agreement_with_the_recorded_decision(self):
        from unittest.mock import patch
        from polyarb.follow_clocks import measure
        refs=[dict(file='f',tape_session='s',seq=i) for i in (2,3)]
        row=dict(id='a',refs=refs,status='stale_book',synchronized=False)
        tick=dict(at=100,stream=dict(connection_session='conn'),rows=[row])
        trace={('conn','f','s',2,'a'):(55,98),('conn','f','s',3,'b'):(99,99)}
        limits=dict(max_book_age_seconds=30,max_book_skew_seconds=2)
        with patch('polyarb.follow_clocks.receipts',return_value=trace):
            args=(None,dict(at='round'),limits,[tick]*30,{'a':['a','b']})
            result=measure(*args)
            self.assertEqual(result['counts'],dict(old_on_receipt=30))
            self.assertEqual(result['first_pair_reference'],dict(old_on_receipt=1))
            self.assertEqual(result['distinct_leg_refs'],2)
            self.assertEqual(result['leg_old'],1)
            row['status']='asynchronous_books'
            with self.assertRaisesRegex(ValueError,'clock_disagreement'):
                measure(*args)

    def test_version_and_no_tape_fail_closed(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from polyarb.follow_clocks import replay
        from polyarb.store import Store
        with TemporaryDirectory() as tmp:
            store=Store(Path(tmp))
            rid='live-'+'a'*12
            with patch('polyarb.follow_clocks.inputs',return_value=({'clock_pin':'old'},{},[],{})):
                result=replay(store,rid,'new')
                self.assertEqual(result,dict(state='unknown',reason='round_changed'))
                self.assertEqual(replay(store,rid,'old'),dict(state='unknown',reason='no_saved_tape'))
            self.assertEqual(replay(store,'invalid')['state'],'unknown')
