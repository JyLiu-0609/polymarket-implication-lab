import copy
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from polyarb.continuous import DepthState,Tape
from polyarb.forward import evaluate,save_tick,report,init_tables
from polyarb.store import Store
from polyarb.util import Blocked,load_config,dec,utc
from polyarb.markets import rule_hash
from polyarb.logic import deterministic_review
from polyarb.demo import fixtures
from polyarb.paper import make_plan

class ContinuousTests(unittest.TestCase):
    def full(self,stamp=10000):
        return {'event_type':'book','asset_id':'t','timestamp':str(stamp),'asks':[{'price':'.5','size':'20'}],'bids':[]}
    def test_reset_and_out_of_order_never_expose_untrusted_depth(self):
        s=DepthState(['t']);s.reset('one');s.ingest([self.full()],10,{'seq':1})
        constraints={'t':{'raw':{'min_order_size':'5','tick_size':'.01'}}}
        rec=s.capture(constraints)['t']
        self.assertFalse(rec['request_latency_measured']);self.assertEqual(rec['received_at'],10)
        s.ingest([{'event_type':'last_trade_price','asset_id':'t','timestamp':'20000'}],20,{'seq':2})
        self.assertEqual(s.capture(constraints)['t']['received_at'],10)
        with self.assertRaisesRegex(Blocked,'out_of_order'):
            s.ingest([self.full(9000)],21,{'seq':3})
        self.assertEqual(s.capture(constraints),{})
        s.reset('two');self.assertEqual(s.capture(constraints),{})
        with self.assertRaisesRegex(Blocked,'before_full'):
            s.ingest([{'event_type':'price_change','timestamp':'22000','price_changes':[{'asset_id':'t','price':'.5','size':'5','side':'SELL'}]}],22,{})
    def test_checkpoint_immutable_and_tick_invalidates(self):
        s=DepthState(['t']);s.ingest([self.full()],10,{})
        c={'t':{'raw':{'min_order_size':'5','tick_size':'.01'}}}
        snap=s.capture(c);snap['t']['raw']['asks'].clear()
        self.assertTrue(s.capture(c)['t']['raw']['asks'])
        with self.assertRaisesRegex(Blocked,'resnapshot'):
            s.ingest([{'event_type':'tick_size_change','asset_id':'t'}],11,{})
    def test_tape_flush_replay_and_storage_cap(self):
        with tempfile.TemporaryDirectory() as d:
            t=Tape(d,10000);ref=t.append({'kind':'events','events':[self.full()]});t.close()
            rows=[json.loads(x) for x in gzip.open(Path(d)/ref['file'],'rt')]
            self.assertEqual(rows[0]['seq'],ref['seq']);self.assertEqual(rows[0]['events'][0],self.full())
            # Trace back through the same public full/delta tape used by inspection.
            from polyarb.forward import reconstruct
            # Use the actual expected study/tape directory layout.
            with tempfile.TemporaryDirectory() as base:
                from shutil import copy2
                (Path(base)/'tape').mkdir();copy2(Path(d)/ref['file'],Path(base)/'tape'/ref['file'])
                state=reconstruct(Store(base),ref,'t')
                self.assertEqual(state['asks'][0]['size'],'20')
            tiny=Tape(d,1)
            with self.assertRaisesRegex(Blocked,'storage_limit'):
                tiny.append({'anything':1})
            tiny.close()

class ForwardTests(unittest.TestCase):
    def test_atomic_stats_distinguish_observations_and_episodes(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(d);init_tables(store)
            for i,pos in enumerate([False,True,True,False,True]):
                row={'pair':'p','status':'valid','decision':'positive_conditional_quote' if pos else 'no_positive_size',
                     'at':'2026-12-06T01:00:00+00:00','best':{'net_floor':str(i),'quantity':'10'}}
                save_tick(store,'session',100+i*10,10 if i else 0,[row],{'state':'connected','updated_at':utc(100+i*10),'connections':1,'reconnects':0})
            r=report(store)
            self.assertEqual(r['positive_observations'],3);self.assertEqual(r['sampled_positive_episodes'],2)
            self.assertEqual(r['observed_sampling_seconds'],40);self.assertEqual(r['best_primary_quote']['net_floor'],'4')
            self.assertEqual(r['realized_pnl'],'0');self.assertFalse(r['shadow_eligible_for_paper'])
    def test_changed_rules_block_even_with_live_books(self):
        a,b=fixtures()[-2:];review=deterministic_review(a,b,1)
        cohort={'pairs':[{'id':'x','a':a['id'],'b':b['id'],'review':review}]}
        rows=evaluate(cohort,{a['id']:{**a,'clarifications':[{'content':'new'}]},b['id']:b},{},100,load_config(),100)
        self.assertIn('reaudit',rows[0]['reason'])
        rows=evaluate(cohort,{}, {},701,load_config(),100)
        self.assertEqual(rows[0]['reason'],'stale_market_metadata_or_constraints')
    def test_shadow_quote_cannot_be_paper_plan(self):
        a,b=fixtures()[-2:];review=deterministic_review(a,b,1)
        with self.assertRaisesRegex(Blocked,'sensitivity_quote'):
            make_plan('r',{'id':'c'},review,10,a,b,None,None,
                      {'minimum_policy':'shares_only_sensitivity_not_venue_acceptance'},load_config())

    def test_positive_primary_cycle_refreshes_and_records_two_scenarios(self):
        from polyarb.forward import paper_cycle
        from polyarb.demo import DemoClient,DEMO_NOW
        from unittest.mock import patch
        class State:
            def __init__(self,client):self.client=client
            def capture(self,constraints):return self.client.books(['demo-150-no','demo-100-yes'])[0]
        class Collector:
            constraints={}
            def capture(self,constraints):return self.state.capture(constraints)
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);client=DemoClient(s);collector=Collector();collector.state=State(client)
            from unittest.mock import Mock
            client.http=Mock()
            client.http.get.return_value=[]
            client.cfg=load_config()
            a,b=[dict(m,clarifications=[]) for m in fixtures()[-2:]]
            c={'id':'paper-proof','a':a['id'],'b':b['id'],'review':deterministic_review(a,b,DEMO_NOW)}
            cfg={**load_config(),'execution_delay_seconds':0}
            with patch('polyarb.forward.time.time',return_value=DEMO_NOW+2):
                paper_cycle(s,client,collector,{'pairs':[c]}, {},[{'pair':c['id'],'decision':'positive_conditional_quote'}],cfg,'test')
            self.assertEqual(client.http.get.call_count,4)
            trades=s.trades();self.assertEqual(len(trades),2)
            self.assertEqual({t['scenario'] for t in trades},{'conservative','lenient'})
            self.assertTrue(all(t['paper_only'] and dec(t['realized_pnl'])==0 for t in trades))
            self.assertTrue(all(t['execution_snapshot_a'] and t['execution_snapshot_b'] for t in trades))

    def test_primary_cash_policy_and_shadow_use_identical_books(self):
        from polyarb.demo import DemoClient,DEMO_NOW
        with tempfile.TemporaryDirectory() as d:
            store=Store(d);a,b=fixtures()[-2:]
            # True independent constraints: tiny yes price makes cash minimum restrictive.
            a={**a,'orderMinSize':'5'};b={**b,'orderMinSize':'500'}
            review=deterministic_review(a,b,DEMO_NOW)
            client=DemoClient(store);records=client.books(['demo-150-no','demo-100-yes'])[0]
            cfg={**load_config(),'max_shares':'20'}
            rows=evaluate({'pairs':[{'id':'p','a':a['id'],'b':b['id'],'review':review}]},
                          {a['id']:a,b['id']:b},records,DEMO_NOW+1,cfg,DEMO_NOW)
            self.assertEqual(rows[0]['status'],'blocked')
            self.assertIn('below_minimum_cash',rows[0]['reason'])
            self.assertEqual(rows[0]['shares_only_sensitivity']['decision'],'positive_conditional_quote')
            self.assertFalse(rows[0]['shares_only_sensitivity']['eligible_for_paper'])
            self.assertNotIn('decision',rows[0])

    def test_nonfinite_horizons_cannot_launch_collector(self):
        from polyarb.forward import run
        with tempfile.TemporaryDirectory() as d:
            store=Store(d)
            for hours,interval in [(float('inf'),10),(72,float('nan')),(0,10),(72,0)]:
                with self.assertRaisesRegex(Blocked,'positive_hours'):
                    run(store,load_config(),hours,interval)

    def test_published_real_capture_replays_exact_blocker(self):
        from polyarb.forward import replay_capture
        from polyarb.util import ROOT
        result=replay_capture(ROOT/'data'/'forward_validation_capture.json',load_config())
        self.assertTrue(result['matches_saved_status'])
        self.assertEqual(result['status'],'blocked')

    def test_resume_keeps_original_deadline_and_config(self):
        from polyarb.forward import run
        from polyarb.util import atomic_json,digest
        with tempfile.TemporaryDirectory() as d:
            store=Store(d);cohort={'pairs':[],'markets':{}};cohort['id']=digest(cohort)[:20]
            atomic_json(store.directory/'cohort.json',cohort)
            schedule={'cohort_id':cohort['id'],'end_epoch':1,'interval':10,'config':load_config(),'paper_enabled':False}
            store.put('forward','schedule',schedule)
            # Expired horizons do not connect, start new accounts or extend time.
            result=run(store,load_config(),hours=1000,interval=1,paper=True)
            self.assertEqual(store.get('forward','schedule'),schedule)
            self.assertFalse(result['status']['running']);self.assertEqual(result['ticks'],0)

    def test_retention_check_tolerates_concurrent_wal_removal(self):
        from polyarb.forward import directory_bytes
        from unittest.mock import Mock
        vanished=Mock();vanished.is_file.return_value=True;vanished.stat.side_effect=FileNotFoundError
        stable=Mock();stable.is_file.return_value=True;stable.stat.return_value.st_size=123
        root=Mock();root.rglob.return_value=[vanished,stable]
        self.assertEqual(directory_bytes(root),123)

    def test_report_reads_one_snapshot_during_concurrent_tick(self):
        from unittest.mock import patch
        from polyarb.util import atomic_json
        with tempfile.TemporaryDirectory() as d:
            reader=Store(d);writer=Store(d);init_tables(reader)
            atomic_json(reader.directory/'cohort.json',{'id':'frozen','pairs':[{'id':'p'}]})
            row={'pair':'p','status':'blocked','reason':'stale_book'}
            save_tick(writer,'session',100,0,[row],{})
            original=reader.connect;inserted=False
            class Connection:
                def __init__(self):self.db=original()
                def __enter__(self):self.db.__enter__();return self
                def __exit__(self,*args):return self.db.__exit__(*args)
                def __getattr__(self,key):return getattr(self.db,key)
                def execute(self,sql,*args):
                    nonlocal inserted
                    if sql.startswith('SELECT status,reason') and not inserted:
                        inserted=True
                        save_tick(writer,'session',110,10,[row],{})
                        # A new paper commit must not leak into an older report.
                        from polyarb.util import dumps
                        trade={'scenario':'conservative','origin':'synthetic','status':'pending_resolution',
                               'plan':{'quote':{'buffer':'0.1'}},'realized_pnl':'0','unhedged_shares':'0'}
                        with writer.connect() as db:
                            db.execute('INSERT INTO accounts VALUES(?,?,?)',('live:conservative','990','1000'))
                            db.execute('INSERT INTO trades VALUES(?,?,?,?,?)',('t','live:conservative',dumps(trade),'10',110))
                    return self.db.execute(sql,*args)
            with patch.object(reader,'connect',side_effect=Connection):
                result=report(reader)
            self.assertTrue(inserted)
            self.assertEqual(result['ticks'],1)
            self.assertEqual(sum(x['count'] for x in result['counts']),1)
            self.assertEqual(sum(x['observations'] for x in result['per_pair']),1)
            self.assertEqual(result['latest_tick'],1)
            self.assertEqual(result['paper_trades'],0)
            self.assertEqual(result['accounts'],[])
            after=report(writer)
            self.assertEqual(after['ticks'],2)
            self.assertEqual(after['paper_trades'],1)
            self.assertEqual(after['accounts'][0]['cash'],'990')

    def test_legacy_connected_coverage_excludes_expired_stream_heartbeats(self):
        from polyarb.util import utc
        with tempfile.TemporaryDirectory() as d:
            store=Store(d);init_tables(store)
            row={'pair':'p','status':'blocked','reason':'stale_book'}
            for at,credit,updated in [(100,0,100),(110,10,110),(120,10,1)]:
                save_tick(store,'session',at,credit,[row],{'state':'connected','updated_at':utc(updated),'connections':1,'reconnects':0})
            result=report(store)
            self.assertEqual(result['observed_sampling_seconds'],10)
            with store.connect() as db:
                self.assertEqual([x[0] for x in db.execute('SELECT covered FROM forward_ticks ORDER BY seq')],[0,10,10])
