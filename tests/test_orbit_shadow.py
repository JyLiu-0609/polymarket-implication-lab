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

    def test_recapture_cannot_reprice_a_different_stream_connection(self):
        from scripts.observe_orbit_shadow import check
        from unittest.mock import Mock

        original={'a':dict(received_at=101,connection_session='old'),
                  'b':dict(received_at=101,connection_session='old')}
        fresh={key:dict(received_at=102,connection_session='new',origin='live',tape_ref={'seq':2})
               for key in original}
        runtime=dict(markets=[{},{}],constraints=dict.fromkeys(original),proof={})
        with (patch('scripts.observe_orbit_shadow.require_checked'),
              patch('scripts.observe_orbit_shadow.tradable'),
              patch('scripts.observe_orbit_shadow.check_binding'),
              patch('scripts.observe_orbit_shadow.observe') as price):
            result=check('12:15',runtime,{'records':fresh},102,self.cfg,Mock(),'trigger',signal=original)
        self.assertEqual(result['status'],'trigger_session_changed')
        self.assertTrue(result['attempted'])
        price.assert_not_called()
        self.assertEqual(decisions({'status':'no_positive_size'},result)['policy'],result)

    def test_trigger_validates_age_at_actual_pricing_start_and_keeps_endpoint(self):
        from scripts.observe_orbit_shadow import measured_check
        from types import SimpleNamespace
        from unittest.mock import Mock

        frame=dict(records={},at=102.,elapsed=2.,capture_started_at=101.999,capture_ms=1.)
        clock=SimpleNamespace(time=lambda:104.,monotonic=lambda:4.)
        with (patch('scripts.observe_orbit_shadow.time',clock),
              patch('scripts.observe_orbit_shadow.check',return_value={'status':'stale_book'}) as price):
            row=measured_check('12:15',{},frame,102.,self.cfg,Mock(),'trigger',105.)
            self.assertEqual(price.call_args.args[3],104.)
            self.assertEqual(row['observation']['pricing_started_at'],104.)
            self.assertIsNone(measured_check('12:15',{},frame,102.,self.cfg,Mock(),'trigger',104.))
            self.assertEqual(price.call_count,1)
            from polyarb.util import Blocked
            clock.time=lambda:101.
            with self.assertRaisesRegex(Blocked,'clock_discontinuity'):
                measured_check('12:15',{},frame,102.,self.cfg,Mock(),'trigger',105.)
            self.assertEqual(price.call_count,1)

    def test_registered_recapture_mode_rejects_unrecognized_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'plan.json'
            for mode in ('same_frame',None,1):
                file.write_text(json.dumps(dict(self.plan,trigger_capture=mode)))
                with self.assertRaisesRegex(ValueError,'trigger capture'):
                    load_plan(file)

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


class ShadowRenewalTests(unittest.TestCase):
    def setUp(self):
        self.plan=dict(seconds=1800,interval=30,renew_every_slots=6,
                       cases=[dict(pair=['12','15'],anchor='sample earnings',event='201',
                                   rules=['a'*64,'b'*64])])
        pair='12:15'
        self.key=pair
        self.initial={pair:dict(constraints={'left':dict(raw=dict(min_order_size='5',tick_size='.01',neg_risk=False)),
                                             'right':dict(raw=dict(min_order_size='5',tick_size='.01',neg_risk=False))})}

    def test_long_plans_need_bounded_explicit_renewal(self):
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'plan.json'
            file.write_text(json.dumps(self.plan))
            self.assertEqual(load_plan(file),self.plan)
            for terms in (dict(renew_every_slots=0),dict(renew_every_slots=11),dict(seconds=3660)):
                file.write_text(json.dumps(dict(self.plan,**terms)))
                with self.assertRaises(ValueError):
                    load_plan(file)

    def test_late_and_failed_renewal_never_reuse_expired_inputs(self):
        from scripts.observe_orbit_shadow import renewed_inputs

        retired=set()
        live,reasons=renewed_inputs(self.initial,self.initial,{},retired,100,100.0001)
        self.assertEqual(live,{})
        self.assertEqual(reasons[self.key],'renewal_missed_deadline')
        live,reasons=renewed_inputs(self.initial,{}, {self.key:'market_metadata_unavailable'},retired,100,99)
        self.assertEqual(live,{})
        self.assertEqual(reasons[self.key],'market_metadata_unavailable')
        self.assertFalse(retired)
        live,reasons=renewed_inputs(self.initial,self.initial,{},retired,100,100)
        self.assertEqual(live,self.initial)
        self.assertEqual(reasons[self.key],'admitted')

    def test_constraint_change_retires_pair_without_readmission(self):
        from copy import deepcopy
        from scripts.observe_orbit_shadow import renewed_inputs

        changed=deepcopy(self.initial)
        changed[self.key]['constraints']['left']['raw']['tick_size']='.001'
        retired=set()
        live,reasons=renewed_inputs(self.initial,changed,{},retired,100,99)
        self.assertEqual(live,{})
        self.assertEqual(reasons[self.key],'renewal_terms_changed')
        self.assertEqual(retired,{self.key})
        live,reasons=renewed_inputs(self.initial,self.initial,{},retired,101,100)
        self.assertEqual(live,{})
        self.assertEqual(reasons[self.key],'renewal_terms_changed')

    def test_live_recapture_uses_new_books_and_audits_the_observation(self):
        self.virtual_window(recapture=True)

    def test_full_virtual_window_renews_both_arms_and_audit_replays_versions(self):
        self.virtual_window(recapture=False)

    def virtual_window(self, *, recapture):
        from hashlib import sha256
        from copy import deepcopy
        from decimal import Decimal
        from polyarb.continuous import DepthState, Tape
        from polyarb.markets import rule_hash
        from polyarb.trial_rule_approval import proposal_id
        from polyarb.util import Blocked, digest, utc
        from polyarb.workbench import sample
        from scripts import observe_orbit_shadow as observer
        from scripts.check_orbit_shadow import audit
        from test_workbench import TestClient, WorkbenchTests

        fixture=WorkbenchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        markets={m['id']:dict(m,events=[{'id':'201','title':'Synthetic common subject'}])
                 for m in (fixture.a,fixture.b)}

        class Clock:
            elapsed=0.
            def monotonic(self):
                return self.elapsed
            def time(self):
                return fixture.now+self.elapsed
            def sleep(self, seconds):
                self.elapsed+=max(seconds,.000001)

        clock=Clock()
        waves=[]
        test_case=self
        class Client:
            def __init__(self,http,store,cfg):
                waves.append(0)
                self.index=len(waves)-1
                self.store,self.cfg,self.http=store,cfg,self
            def refresh(self,mid):
                if self.index==1 and mid=='100':
                    raise Blocked('test_metadata_timeout')
                return dict(markets[mid],_fetched_at=utc(clock.time()))
            def get(self,url,query):
                return []
            def books(self,tokens,*,fallback):
                test_case.assertFalse(fallback)
                waves[self.index]+=1
                result={}
                for tid in tokens:
                    row=deepcopy(fixture.books[tid])
                    row.pop('snapshot_id',None)
                    row.update(sent_at=clock.time(),received_at=clock.time())
                    row['snapshot_id']=self.store.evidence('book',row)
                    result[tid]=row
                return result,{}

        class Collector:
            def __init__(self,tokens,directory,cfg,*,check_sequences):
                self.state=DepthState(tokens,check_sequences=check_sequences)
                self.tape=Tape(directory/'tape')
                self.status=dict(state='connected')
                self.fatal=None
                self.last=-1
                self.latest_capture=None
                self.replaced=False
            def start(self):
                self.state.reset('test-connection')
                self.tape.append(dict(kind='subscription',at=utc(clock.time()),
                    connection_session='test-connection',tokens=list(self.state.tokens)))
                return self
            def recover_if_stale(self):
                pass
            def capture(self,constraints,now):
                bucket=int(clock.monotonic()//15)
                replacing=recapture and not self.replaced and now==self.latest_capture and clock.monotonic()>=8
                self.latest_capture=now
                if bucket>self.last or replacing:
                    self.last=bucket
                    events=[dict(rec['raw'],event_type='book',timestamp=int(now*1000))
                            for rec in fixture.books.values()]
                    if replacing:
                        self.replaced=True
                        clock.sleep(.020)
                        events[0]['asks']=[dict(price='0.21',size='25')]
                    ref=self.tape.append(dict(kind='events',received_at=now,
                                             connection_session='test-connection',events=events))
                    self.state.ingest(events,now,ref)
                return self.state.capture(constraints)
            def stop(self):
                self.tape.close()

        with patch('polyarb.certificates.utc',return_value=utc(fixture.now)):
            receipt=sample('100','101',Decimal(20),fixture.cfg,
                TestClient(*markets.values(),{}),clock=lambda:fixture.now,rules_only=True)
        rule_pins=[rule_hash(m) for m in markets.values()]
        approval=dict(schema='orbit-independent-rule-review/1',decision='approve',
                      pair=['100','101'],rules=rule_pins,proposal=proposal_id(receipt['review']),
                      reviewed_at=utc(fixture.now-1),review_candidate='1'*40,evidence='synthetic fixture')
        approval_id=digest(approval)
        plan=dict(self.plan,cases=[dict(self.plan['cases'][0],pair=['100','101'],
            rules=rule_pins,business_review=approval_id)],registered_at=utc(fixture.now),
            implementation_sha256=sha256(Path(observer.__file__).read_bytes()).hexdigest(),
            config_digest=digest(observer.renewal_config(fixture.cfg)))
        if recapture:
            from polyarb.ledger import code_version
            plan.update(trigger_capture='latest_after_gate',pricing_code_id=code_version())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'long-observation'
            with (patch.object(observer,'time',clock),patch.object(observer,'MarketClient',Client),
                  patch.object(observer,'Collector',Collector),
                  patch.object(observer,'curated_reviews',return_value={approval_id:approval}),
                  patch('polyarb.certificates.utc',side_effect=lambda:utc(clock.time()))):
                run(plan,path,lambda:False,fixture.cfg)
            approval_source=Path(tmp)/'synthetic-registry.json'
            approval_source.write_text(json.dumps(dict(approvals=[approval])))
            with self.assertRaisesRegex(Blocked,'independent_rule_approval_missing'):
                audit(path)
            result=audit(path,depth_attribution=True,approval_source=approval_source)
            self.assertEqual(result['pair_intervals'],60)
            self.assertEqual((result['renewal_gap_slots'],result['renewal_waves']),(9,9))
            self.assertEqual(result['missing_pair_intervals'],0)
            self.assertEqual((result['totals']['scheduled_attempts'],result['totals']['policy_attempts']), (46,46))
            self.assertGreater(result['decisions_recomputed_from_books'],46)
            self.assertEqual(waves,[1,0,1,1,1,1,1,1,1,1])
            config_file=path/'config.json'
            before=config_file.read_text()
            config_file.write_text(json.dumps(dict(json.loads(before),max_book_skew_seconds=999)))
            with self.assertRaisesRegex(ValueError,'configuration differs'):
                audit(path,approval_source=approval_source)
            config_file.write_text(before)
            ledger=path/'decisions.ndjson'
            rows=[json.loads(x) for x in ledger.read_text().splitlines()]
            self.assertTrue(all(not rows[i]['decisions']['policy']['attempted'] for i in range(6,12)))
            self.assertTrue(rows[13]['decisions']['policy']['attempted'])
            self.assertTrue(rows[59]['decisions']['scheduled']['attempted'])
            if recapture:
                triggered=[r['decisions']['policy'] for r in rows if r['decisions']['policy']['source']=='trigger']
                first=triggered[0]
                measured=first['observation']
                self.assertNotEqual(first['book_snapshots'],measured['signal']['books'])
                self.assertAlmostEqual(measured['capture_ms'],20,places=2)
                self.assertAlmostEqual(measured['signal']['to_recapture_ms'],20,places=2)
                self.assertGreater(result['timing']['policy']['replaced_legs'],0)
                self.assertEqual(result['timing']['scheduled']['measured'],46)
                self.assertGreater(result['timing']['policy']['trigger_measured'],0)
                self.assertNotIn('signal',rows[59]['decisions']['scheduled']['observation'])
                pinned=path/'plan.json'
                original_plan=pinned.read_text()
                pinned.write_text(json.dumps(dict(plan,pricing_code_id='changed')))
                with self.assertRaisesRegex(ValueError,'pricing code differs'):
                    audit(path,approval_source=approval_source)
                pinned.write_text(original_plan)
                duration=measured['signal']['to_recapture_ms']
                measured['signal']['to_recapture_ms']=-1
                ledger.write_text(''.join(json.dumps(row)+'\n' for row in rows))
                with self.assertRaisesRegex(ValueError,'invalid signal-to-capture clock'):
                    audit(path,approval_source=approval_source)
                measured['signal']['to_recapture_ms']=duration
                measured['signal']['books']=list(first['book_snapshots'])
                ledger.write_text(''.join(json.dumps(row)+'\n' for row in rows))
                with self.assertRaisesRegex(ValueError,'replacement evidence'):
                    audit(path,approval_source=approval_source)
                measured['signal']['books'][0]='9'*64
                ledger.write_text(''.join(json.dumps(row)+'\n' for row in rows))
                with self.assertRaisesRegex(ValueError,'book evidence missing or changed'):
                    audit(path,approval_source=approval_source)
                return
            from polyarb.store import Store
            archived=Store(path)
            activation=archived.get('shadow','activation:12')
            archived.put('shadow','activation:12',dict(activation,finished_at=fixture.now+1000))
            with self.assertRaisesRegex(ValueError,'renewal admission differs'):
                audit(path,approval_source=approval_source)
            archived.put('shadow','activation:12',activation)
            rows[13]['rule_context']='setup'
            ledger.write_text(''.join(json.dumps(row)+'\n' for row in rows))
            with self.assertRaisesRegex(ValueError,'wrong renewal'):
                audit(path,approval_source=approval_source)


    @patch('polyarb.http.Http.request',return_value={'public':True})
    def test_renewal_http_checks_stop_before_sending_and_limits_attempts(self, request):
        from polyarb.util import Blocked
        from scripts.observe_orbit_shadow import ResearchHttp

        stopped=False
        client=ResearchHttp({},None,lambda:stopped,1)
        stopped=True
        with self.assertRaisesRegex(Blocked,'emergency_stop'):
            client.request('https://example.invalid/public')
        request.assert_not_called()
        stopped=False
        self.assertEqual(client.request('https://example.invalid/public'),{'public':True})
        with self.assertRaisesRegex(Blocked,'renewal_request_budget_exhausted'):
            client.request('https://example.invalid/public')
        self.assertEqual(request.call_count,1)


    @patch('scripts.observe_orbit_shadow.MarketClient',side_effect=AssertionError('admission must precede requests'))
    def test_live_candidate_requires_curated_review_before_creating_store_or_client(self,client):
        from polyarb.util import Blocked
        plan=dict(self.plan,registered_at='2026-12-26T00:00:00Z')
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'unapproved'
            short={k:v for k,v in plan.items() if k!='renew_every_slots'}
            short['seconds']=60
            for candidate in (plan,short):
                with self.assertRaisesRegex(Blocked,'independent_rule_approval_missing'):
                    run(candidate,folder,lambda:False,{},require_live_review=True)
                self.assertFalse(folder.exists())
            for current in (short,plan):
                with self.assertRaisesRegex(Blocked,'independent_rule_approval_missing'):
                    run(dict(current,trigger_capture='latest_after_gate'),folder,lambda:False,{})
                self.assertFalse(folder.exists())
            client.assert_not_called()
