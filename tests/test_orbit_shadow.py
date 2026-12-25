import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.observe_orbit_shadow import blocked, decisions, eligible_signal, load_plan, run, summarize


class ShadowPolicyTests(unittest.TestCase):
    def setUp(self):
        self.case=dict(pair=['12','15'],anchor='sample earnings',event='201',rules=['a'*64,'b'*64])
        self.plan=dict(seconds=60,interval=20,cases=[self.case])
        self.cfg=dict(max_book_age_seconds=30,max_book_skew_seconds=2)

    def test_rejected_event_displaces_priceable_endpoint(self):
        scheduled=dict(status='no_positive_size',source='scheduled',attempted=True)
        event=dict(status='position_limit',source='trigger',attempted=True)
        row=dict(pair=self.case['pair'],decisions=decisions(scheduled,event))
        result=summarize(self.plan,[row])['totals']
        self.assertEqual((result['scheduled_attempts'],result['policy_attempts']), (1,1))
        self.assertEqual((result['periodic_priced'],result['policy_priced'],result['lost']), (1,0,1))

    def test_no_event_shares_endpoint_and_unknown_is_not_gain(self):
        outcome=blocked('scheduled_capture_gap')
        row=dict(pair=self.case['pair'],decisions=decisions(outcome,None))
        self.assertEqual(row['decisions']['policy'],outcome)
        result=summarize(self.plan,[row])
        self.assertEqual(result['planned_pair_intervals'],3)
        self.assertEqual(result['totals']['gained'],0)
        self.assertEqual(result['pairs']['12:15']['both_arms']['policy']['scheduled_capture_gap'],1)
        self.assertEqual(result['totals']['policy_attempts'],0)

    def test_signal_checks_both_clocks_same_connection_and_slot(self):
        a=dict(raw={'timestamp':100.},received_at=100.5,connection_session='one')
        b=dict(raw={'timestamp':101.},received_at=101.5,connection_session='one')
        for left,right,opened,now,expected in (
            (a,b,101.,102.,True),
            (a,b,102.,102.,False),
            (a,{**b,'connection_session':'other'},101.,102.,False),
            (a,{**b,'received_at':103.},101.,102.,False),
            (a,{**b,'raw':{'timestamp':110.}},101.,102.,False),
            (a,b,101.,132.,False),
        ):
            with self.subTest(left=left,right=right,now=now):
                self.assertEqual(eligible_signal({'a':left,'b':right},('a','b'),opened,now,self.cfg),expected)

    def test_repeating_token_or_family_fails_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'plan.json'
            file.write_text(json.dumps(self.plan))
            self.assertEqual(load_plan(file),self.plan)
            for alternative in (
                {**self.case,'pair':['21','24']},
                {**self.case,'anchor':'another','pair':['12','24'],'event':'215'},
                {**self.case,'anchor':'another','pair':['21','24']},
            ):
                file.write_text(json.dumps({**self.plan,'cases':[self.case,alternative]}))
                with self.assertRaises(ValueError):
                    load_plan(file)

    @patch('scripts.observe_orbit_shadow.setup',side_effect=AssertionError('public setup must not run after stop'))
    def test_stop_never_opens_market_feed(self,frozen):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'trial'
            run(self.plan,directory,lambda:True,self.cfg)
            result=json.loads((directory/'summary.json').read_text())
            self.assertEqual(result['outcome'],'emergency_stop')
            self.assertEqual(result['capture_calls'],0)
            self.assertEqual(result['totals']['intervals'],0)
            frozen.assert_not_called()
            with self.assertRaises(FileExistsError):
                run(self.plan,directory,lambda:True,self.cfg)


class ShadowEvidenceTests(unittest.TestCase):
    def test_partial_prefix_requires_flag_and_keeps_full_denominator(self):
        from scripts.check_orbit_shadow import require_slots
        cases=[dict(pair=['12','15']),dict(pair=['18','21'])]
        plan=dict(seconds=60,interval=20,cases=cases)
        rows=[dict(slot=slot,**case) for slot in range(3) for case in cases]
        self.assertEqual(require_slots(plan,rows,'closed',False),6)
        self.assertEqual(require_slots(plan,rows[:4],'clock_discontinuity',True),6)
        for incomplete,outcome,allow in (
            (rows[:4],'clock_discontinuity',False),
            (rows[:4],'closed',True),
            (rows[:3],'clock_discontinuity',True),
            ([*rows[:2],*rows[:2]],'clock_discontinuity',True),
        ):
            with self.subTest(outcome=outcome,allow=allow,size=len(incomplete)):
                with self.assertRaises(ValueError):
                    require_slots(plan,incomplete,outcome,allow)

    def test_receipt_audit_keeps_complete_window_only_and_detects_missed_signal(self):
        from polyarb.continuous import DepthState
        from scripts.check_orbit_shadow import ReceiptAudit
        from test_workbench import WorkbenchTests

        fixture=WorkbenchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        decision=blocked('scheduled_capture_gap')
        rows=[dict(pair=['100','101'],slot=0,decisions=decisions(decision,None))]
        runtime=dict(markets=[fixture.a,fixture.b],constraints=fixture.books)
        observer=ReceiptAudit(fixture.now,20,rows,{'100:101':runtime},fixture.cfg)
        state=DepthState(fixture.books,check_sequences=True)
        state.reset('live')
        a,b=(dict(r['raw'],event_type='book',timestamp=int((fixture.now+3)*1000))
             for r in fixture.books.values())
        for frame,events,receipt in (
            (1,[a],fixture.now+3), (2,[b],fixture.now+3.2),
            (3,[a],fixture.now+20),
        ):
            ref={'seq':frame}
            state.ingest(events,receipt,ref)
            observer(state,ref,receipt)
        report=observer.report()['100:101']
        self.assertEqual(report['states'],{'waiting_for_depth':1,'timely_depth':1})
        self.assertEqual([leg['updates'] for leg in report['legs']],[1,1])
        self.assertEqual(report['windows_with_cue_without_recorded_trigger'],1)

    def test_attribution_rejects_a_tape_without_the_first_record(self):
        import gzip
        from scripts.check_orbit_shadow import reconcile_tape

        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            tape=directory/'websocket'/'tape'
            tape.mkdir(parents=True)
            file=tape/'20261225T00-test.jsonl.gz'
            with gzip.open(file,'wt') as stream:
                stream.write(json.dumps(dict(kind='subscription',at='2026-12-25T00:00:00+00:00',
                    connection_session='live',tape_session='test',seq=2))+'\n')
            with self.assertRaisesRegex(ValueError,'tape sequence missing'):
                reconcile_tape(directory,{}, {},lambda *_:None)

    def test_book_trace_rejects_unrecorded_depth(self):
        from copy import deepcopy
        from polyarb.continuous import DepthState, Tape
        from scripts.check_orbit_shadow import reconcile_tape, ref_key
        constraints={'sample':dict(raw=dict(min_order_size='5',tick_size='.01',neg_risk=False))}
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            tape=Tape(directory/'websocket'/'tape')
            state=DepthState(constraints,check_sequences=True)
            state.reset('connection')
            tape.append(dict(kind='subscription',at='2026-12-25T00:00:00+00:00',
                             tokens=['sample'],connection_session='connection'))
            event=dict(event_type='book',asset_id='sample',market='market',
                       timestamp='1798156801000',asks=[dict(price='0.50',size='25')],bids=[])
            ref=tape.append(dict(kind='events',received_at=1798156801.,connection_session='connection',
                                 events=[event]))
            state.ingest([event],1798156801.,ref)
            tape.close()
            recorded=state.capture(constraints)['sample']
            self.assertEqual(reconcile_tape(directory,{ref_key(ref):{'correct':recorded}},constraints),1)
            altered=deepcopy(recorded)
            altered['raw']['asks'][0]['size']='200'
            with self.assertRaisesRegex(ValueError,'book differs'):
                reconcile_tape(directory,{ref_key(ref):{'altered':altered}},constraints)
            with self.assertRaisesRegex(ValueError,'missing frame'):
                reconcile_tape(directory,{ref_key({**ref,'seq':99}):{'correct':recorded}},constraints)
