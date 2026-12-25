import unittest
from unittest.mock import patch

from polyarb.continuous import DepthState
from polyarb.util import load_config
from scripts.summarize_quote_transports import event_result, summarize, synchronized_times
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
