import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from polyarb.continuous import DepthState
from polyarb.util import load_config, utc
from scripts.summarize_quote_transports import DepthDiagnostics, event_result, event_timing, summarize, synchronized_times, timing_failures
import test_workbench


class QuoteTransportSummaryTests(unittest.TestCase):
    def test_paired_counts_separate_unavailable_and_gains_from_two_arms(self):
        def obs(rest,ws):
            return {'results':{'rest':rest,'websocket':ws}}
        valid={'status':'no_positive_size','ages':[2.,2.1]}
        stale={'status':'stale_book','ages':[33.,31.],'exchange_gap':2.}
        sync_blocked={'status':'asynchronous_books','methods':['POST /books']*2,
                      'receipt_gap':0.,'exchange_gap':3.,'ages':[5.,2.]}
        results=summarize([obs(valid,stale),obs(sync_blocked,valid),
                           obs(stale,stale),obs({'status':'market_metadata_unavailable'},stale)])
        self.assertEqual(results['observations'],4)
        self.assertEqual(results['counts']['rest_only_priced'],1)
        self.assertEqual(results['counts']['websocket_only_priced'],1)
        self.assertEqual(results['counts']['both_arms_same_exchange_timestamps'],1)
        self.assertEqual(results['counts']['asynchronous_rest_from_same_response'],1)
        self.assertEqual(results['counts']['rest_metadata_usable'],3)

    def test_timing_rejects_stale_future_and_different_receipts(self):
        ids=('a','b')
        depth=DepthState(ids)
        depth.last_exchange.update(a=99.,b=98.)
        depth.receipts.update(a=99.,b=98.)
        cfg=load_config()
        self.assertTrue(synchronized_times(depth,ids,100.,cfg))
        self.assertFalse(synchronized_times(depth,ids,130.,cfg))
        self.assertFalse(synchronized_times(depth,ids,98.,cfg))
        depth.receipts['b']=96.
        self.assertFalse(synchronized_times(depth,ids,100.,cfg))

    def test_trigger_never_uses_future_observed_rest_constraints(self):
        fixture=test_workbench.WorkbenchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        a,b=fixture.a,fixture.b
        futures={key:[dict(row,received_at=fixture.now+1)] for key,row in fixture.books.items()}
        with patch('scripts.summarize_quote_transports.require_checked'):
            status=event_result(DepthState(futures),fixture.now,a,b,fixture.cfg,futures)
        self.assertEqual(status,'no_pre_event_rest_constraints')

    def test_delay_report_refuses_a_changed_archive_or_unsealed_wal(self):
        from scripts.report_decision_delay import verify_archive

        root=Path(self.enterContext(TemporaryDirectory()))
        (root/'websocket'/'tape').mkdir(parents=True)
        names=('summary.json','rounds.ndjson','metadata.ndjson','lab.sqlite3','websocket/tape/one.jsonl.gz')
        for name in names:
            (root/name).write_bytes(b'sealed')
        pins={name:hashlib.sha256(b'sealed').hexdigest() for name in names}
        verify_archive(root,pins)
        (root/'lab.sqlite3-wal').write_bytes(b'not closed')
        with self.assertRaisesRegex(ValueError,'unsealed'):
            verify_archive(root,pins)
        (root/'lab.sqlite3-wal').unlink()
        (root/'rounds.ndjson').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'frozen manifest'):
            verify_archive(root,pins)

    def test_delayed_trigger_cannot_use_constraints_received_after_signal(self):
        fixture=test_workbench.WorkbenchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        middle={key:[dict(row,received_at=fixture.now+.5)] for key,row in fixture.books.items()}
        with patch('scripts.summarize_quote_transports.require_checked'):
            status=event_result(DepthState(middle),fixture.now+1,fixture.a,fixture.b,
                                fixture.cfg,middle,signal_at=fixture.now)
        self.assertEqual(status,'no_pre_event_rest_constraints')

    def test_delay_respects_observed_depth_boundary_and_one_check_budget(self):
        fixture=test_workbench.WorkbenchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        root=Path(self.enterContext(TemporaryDirectory()))
        tape=root/'websocket'/'tape'
        tape.mkdir(parents=True)
        now=fixture.now
        markets={m['id']:m for m in (fixture.a,fixture.b)}
        pair=list(markets)
        rows=[dict(at=utc(now+offset),slot=slot,pair=pair,
                   results={'websocket':{'status':'no_positive_size'}})
              for slot,offset in enumerate((0,20))]
        report=dict(interval_seconds=20,pairs=[pair])
        (root/'metadata.ndjson').write_text(json.dumps(dict(received_at=utc(now-1),markets=markets))+'\n')

        def frame(seq,offset,tokens):
            books=[dict(fixture.books[tid]['raw'],event_type='book',timestamp=str(int((now+offset)*1000)))
                   for tid in tokens]
            return dict(kind='events',received_at=utc(now+offset),events=books,seq=seq,
                        connection_session='connection',tape_session='tape')

        subscription=dict(kind='subscription',at=utc(now),tokens=list(fixture.books),seq=1,
                          connection_session='connection',tape_session='tape')
        cases=(
            ('elapsed_without_observed_replacement',2,[],[frame(4,5,[])],'no_positive_size',0),
            ('replacement_before_decision',2,[frame(3,2.25,[next(iter(fixture.books))])],
             [frame(4,5,[])],'trigger_depth_replaced',0),
            ('gap_before_decision',2,[dict(kind='gap',at=utc(now+2.25),seq=3,
              connection_session='connection',tape_session='tape')],
             [frame(4,5,[])],'trigger_stream_interrupted',0),
            ('terminal_trace_too_short',2,[],[],'trigger_observation_ended',0),
            ('scheduled_endpoint_would_pass',19.5,[],[frame(4,21,[])],None,1),
        )
        for name,offset,updates,end,status,fallbacks in cases:
            with self.subTest(name=name):
                data=[subscription,frame(2,offset,fixture.books),*updates,*end]
                with gzip.open(tape/'synthetic.jsonl.gz','wt') as stream:
                    for record in data:
                        stream.write(json.dumps(record)+'\n')
                with patch('scripts.summarize_quote_transports.prior_constraints',return_value={}), \
                     patch('scripts.summarize_quote_transports.event_result',return_value='no_positive_size') as decision:
                    result=event_timing(root,report,rows,fixture.cfg,heldout=True,delay_ms=1000)
                self.assertEqual(result['one_check_policy']['scheduled_fallbacks'],fallbacks)
                self.assertEqual(result['one_check_policy']['slots'],1)
                statuses=[r['status'] for r in result['event_receipts']]
                self.assertEqual(statuses,[] if status is None else [status])
                if status=='no_positive_size':
                    self.assertEqual(decision.call_args.args[1],now+3)
                    self.assertEqual(decision.call_args.kwargs['signal_at'],now+2)
                else:
                    decision.assert_not_called()
                if name=='replacement_before_decision':
                    observed=[]

                    def see_repriced(latest, when, *_args, **_kw):
                        observed.append((latest.refs[next(iter(fixture.books))]['seq'],when))
                        return 'no_positive_size'

                    with patch('scripts.summarize_quote_transports.prior_constraints',return_value={}), \
                         patch('scripts.summarize_quote_transports.event_result',side_effect=see_repriced):
                        result=event_timing(root,report,rows,fixture.cfg,heldout=True,
                                            delay_ms=1000,decision_depth='latest')
                    self.assertEqual(observed,[(3,now+3)])
                    self.assertTrue(result['event_receipts'][0]['depth_replaced'])
                    self.assertEqual(result['one_check_policy']['triggered_checks'],1)

    def test_observed_synchronized_interval_and_repeat_are_distinct(self):
        cfg=load_config()
        pair=('a','b')
        depth=DepthState(pair)
        diagnostic=DepthDiagnostics()
        def book(size):
            return {'asks':[{'price':'0.30','size':size}]}
        depth.cache.update(a=book('10'),b=book('12'))
        def record(slot, now, a, b):
            depth.last_exchange.update(a=a,b=b)
            depth.receipts.update(a=a,b=b)
            flags=timing_failures(depth,pair,now,cfg)
            diagnostic.record((slot,*pair),depth,pair,now,flags)
        record(1,100,60,100)
        record(1,101,101,100)
        record(2,102,101,102)
        depth.cache['b']=book('11')
        record(2,103,103,102)
        record(3,150,103,150)
        row=diagnostic.report([pair],range(1,5),{})['by_pair'][0]
        self.assertEqual(row['with_synchronized_book_seen'],2)
        self.assertEqual(row['without_observed_frame'],1)
        self.assertEqual(row['failed_intervals_by_flag'],{'exchange_skew':1,'receipt_skew':1,'stale_a':1})
        self.assertEqual(row['relevant_updates'],5)
        self.assertEqual(row['changed_ask_ladder_updates'],1)
        self.assertEqual(row['distinct_synchronized_ask_ladders'],2)
