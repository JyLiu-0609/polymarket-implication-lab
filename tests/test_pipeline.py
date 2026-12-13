import copy,json,tempfile,unittest
from pathlib import Path
from polyarb.util import Blocked,load_config,ROOT,dec,utc
from polyarb.store import Store
from polyarb.http import Http
from polyarb.pipeline import scan,latest,export
from polyarb.audit import Reviewer,validate_answer
from polyarb.markets import rule_hash,MarketClient
from polyarb.paper import execute

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(self.tmp.name);self.cfg=load_config()
    def test_demo_complete_cycle_partial_fill_and_idempotency(self):
        r=scan(self.s,Http(self.cfg,self.s),self.cfg,demo=True,paper=True)
        self.assertEqual(len(r['trades_this_run']),2)
        quoted_books=[self.s.get('book',key) for c in r['candidates'] if c.get('curve') for key in c['book_ids']]
        self.assertEqual(r['latest_valid_pair_at'],utc(max(book['received_at'] for book in quoted_books)))
        stages={e['stage'] for e in self.s.timeline(r['id'])}
        self.assertTrue({'discovered','reviewed','quoted','planned','paper_execution','synthetic_settlement','finished'}<=stages)
        trades={t['scenario']:t for t in self.s.trades()}
        conservative=trades['conservative'];lenient=trades['lenient']
        self.assertEqual(dec(conservative['fills_a']['filled']),20)
        self.assertEqual(dec(conservative['fills_b']['filled']),10)
        self.assertEqual(dec(conservative['unhedged_shares']),10)
        self.assertEqual(conservative['status'],'unhedged_partial')
        self.assertEqual(dec(conservative['realized_pnl']),0)
        self.assertEqual(dec(lenient['realized_pnl']),dec('1.9050'))
        cash=self.s.accounts()
        # Rerun the fixed normal entry: same paper plans must not debit again.
        scan(self.s,Http(self.cfg,self.s),self.cfg,demo=True,paper=True)
        self.assertEqual(self.s.accounts(),cash);self.assertEqual(len(self.s.trades()),2)
        s2=Store(self.tmp.name);self.assertEqual(len(s2.trades()),2)
        p=Path(self.tmp.name)/'export.json';export(s2,p)
        bundle=json.loads(p.read_text());self.assertTrue(bundle['books'])
        from polyarb.pricing import Book
        from polyarb.demo import fixtures
        a,b=fixtures()[-2:]
        books=list(bundle['books'].values())
        self.assertTrue(any(Book.parse(rec,a,'no').snapshot_id for rec in books if rec['raw']['asset_id']=='demo-150-no'))
    def trade_setup(self):
        r=scan(self.s,Http(self.cfg,self.s),self.cfg,demo=True,paper=True)
        t=self.s.trades()[0];p=t['plan'];markets=self.s.get('run_markets',r['id'])
        ra=self.s.get('book',t['execution_snapshot_a']);ra['snapshot_id']=t['execution_snapshot_a']
        rb=self.s.get('book',t['execution_snapshot_b']);rb['snapshot_id']=t['execution_snapshot_b']
        return p,markets[p['a']],markets[p['b']],ra,rb
    def test_changed_rules_and_emergency_stop_block(self):
        p,a,b,ra,rb=self.trade_setup()
        with self.assertRaisesRegex(Blocked,'rules_changed'):
            execute(self.s,p,'lenient',{**a,'description':'changed'},b,ra,rb,ra['received_at'],rb['received_at'],self.cfg)
        self.s.put('control','emergency_stop',True)
        with self.assertRaisesRegex(Blocked,'emergency_stop'):
            execute(self.s,p,'lenient',a,b,ra,rb,ra['received_at'],rb['received_at'],self.cfg)
    def test_second_leg_stale_records_exposure_and_cancel(self):
        p,a,b,ra,rb=self.trade_setup();p={**p,'id':'new-stale-plan','quantity':'15'}
        # Separate isolated account store; force the second book too old.
        with tempfile.TemporaryDirectory() as d:
            s=Store(d)
            t=execute(s,p,'conservative',a,b,ra,rb,ra['received_at'],rb['received_at']+40,self.cfg)
            self.assertEqual(t['second_leg_error'],'stale_book')
            self.assertEqual(t['unhedged_shares'],15)
            self.assertEqual(t['canceled_remainders']['b'],15)
    def test_model_schema_exact_evidence(self):
        a={'description':'exact A'};b={'description':'exact B'}
        x={'direction':'A=>B','relation':'implies','verdict':'supported','evidence_a':'exact A','evidence_b':'exact B',
           'rationale':'source','assumptions':['binary'],'counterexample_attempt':'attempt','open_questions':[]}
        validate_answer(x,a,b)
        for change in [{'evidence_a':'invented'},{'direction':'B=>A'},{'assumptions':[]},{'open_questions':'none'}]:
            with self.assertRaises(Blocked):validate_answer({**x,**change},a,b)
        validate_answer({**x,'relation':'not_implied','verdict':'rejected'},a,b)
        for change in [{'relation':'independent','verdict':'rejected'},{'relation':'not_implied','verdict':'supported'}]:
            with self.assertRaises(Blocked):validate_answer({**x,**change},a,b)
    def test_live_model_interface_cache_and_rule_invalidation(self):
        # Fake only the transport; exercise actual prompt, schema, cache and hashes.
        import os
        from unittest.mock import patch
        class Fake:
            calls=0
            def request(self,url,data,headers):
                self.calls+=1
                self.last=(url,data)
                answer={'direction':'A=>B','relation':'implies','verdict':'supported','evidence_a':'A text','evidence_b':'B text',
                        'rationale':'test','assumptions':['test'],'counterexample_attempt':'attempt','open_questions':[]}
                return {'choices':[{'message':{'content':json.dumps(answer)}}],'usage':{'total_tokens':30}}
        f=Fake();a={'id':'a','description':'A text','question':'A'};b={'id':'b','description':'B text','question':'B'}
        with patch.dict(os.environ,{'LLM_MODEL':'test-model','LLM_API_KEY':'fake-test-key'},clear=False):
            rev=Reviewer(f,self.s,self.cfg)
            self.assertEqual(rev.review(a,b,1)['status'],'needs_human_review')
            self.assertTrue(rev.review(a,b,1)['cache_hit']);self.assertEqual(f.calls,1)
            rev.review({**a,'question':'updated'},b,1);self.assertEqual(f.calls,2)
            self.assertEqual(f.last[1]['response_format'],{'type':'json_object'})
    def test_pagination_checkpoint_resumes_after_failure(self):
        class Fake:
            calls=0
            def get(self,url,params):
                self.calls+=1
                if self.calls==1:return {'markets':[{'id':'1'}],'next_cursor':'cursor1'}
                raise Blocked('network_interrupted')
        f=Fake();cfg={**self.cfg,'catalog_mode':'ranked','max_markets':3,'page_size':1,'seed_market_ids':[],'catalog_ttl_seconds':0}
        c=MarketClient(f,self.s,cfg);r=c.catalog('test')
        self.assertEqual(len(r['markets']),1);self.assertTrue(r['errors'])
        # An incomplete scan must keep its checkpoint for the next attempt.
        checkpoints=self.s.all('checkpoint')
        self.assertTrue(any(x.get('cursor')=='cursor1' for x in checkpoints))
    def test_consumed_depth_cannot_create_a_second_trade(self):
        p,a,b,ra,rb=self.trade_setup()
        with self.assertRaisesRegex(Blocked,'already_consumed'):
            execute(self.s,{**p,'id':'different-plan-same-book'},'lenient',a,b,ra,rb,ra['received_at'],rb['received_at'],self.cfg)
    def test_existing_buffer_reserves_are_not_reused(self):
        p,a,b,ra,rb=self.trade_setup()
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);cfg={**self.cfg,'paper_capital':'36.4'}
            execute(s,{**p,'id':'first'},'lenient',a,b,ra,rb,ra['received_at'],rb['received_at'],cfg)
            ra=copy.deepcopy(ra);rb=copy.deepcopy(rb)
            ra['raw']['hash']='newA';rb['raw']['hash']='newB'
            with self.assertRaisesRegex(Blocked,'paper_cash_or_trade_limit'):
                execute(s,{**p,'id':'second'},'lenient',a,b,ra,rb,ra['received_at'],rb['received_at'],cfg)
            self.assertGreater(dec(s.accounts()[0]['reserved_buffer']),0)
    def test_fixed_demo_never_spends_live_model_calls(self):
        import os
        from unittest.mock import patch
        class NeverNetwork:
            def request(self,*args,**kwargs):
                raise AssertionError('offline demo attempted a model request')
        with patch.dict(os.environ,{'LLM_MODEL':'configured-model','LLM_API_KEY':'configured-key'}):
            r=scan(self.s,NeverNetwork(),self.cfg,demo=True,paper=True)
        self.assertEqual(r['ai']['mode'],'fixed_replay_no_live_model_calls')
        self.assertEqual(r['ai']['calls_this_scan'],0)

    def test_model_packet_keeps_additional_rule_context_and_resolution_mechanism(self):
        import os
        from unittest.mock import patch
        class Fake:
            def request(self,url,data,headers):
                self.packet=json.loads(data['messages'][1]['content'])
                answer={'direction':'A=>B','relation':'unknown','verdict':'needs_review',
                        'evidence_a':'A text','evidence_b':'B text','rationale':'Override unresolved',
                        'assumptions':['normal binary'],'counterexample_attempt':'Possible close override','open_questions':['Check override']}
                return {'choices':[{'message':{'content':json.dumps(answer)}}]}
        f=Fake()
        a={'id':'a','description':'A text','additionalContext':'A closing-price exception','resolutionMechanism':'oracle-A'}
        b={'id':'b','description':'B text'}
        with patch.dict(os.environ,{'LLM_PROVIDER':'openai_compatible','LLM_MODEL':'test','LLM_API_KEY':'test'}):
            r=Reviewer(f,self.s,self.cfg).review(a,b,1)
        self.assertEqual(r['status'],'needs_human_review')
        self.assertEqual(f.packet['A']['additionalContext'],a['additionalContext'])
        self.assertEqual(f.packet['A']['resolutionMechanism'],'oracle-A')
    def test_peak_exposure_counts_first_leg_and_existing_inventory(self):
        p,a,b,ra,rb=self.trade_setup()
        ra=copy.deepcopy(ra);rb=copy.deepcopy(rb)
        ra['raw']['hash']='new-peak-A';rb['raw']['hash']='new-peak-B'
        # Existing conservative exposure=10; new first leg=15; even a
        # successful second leg cannot erase the temporary 25-share breach.
        with self.assertRaisesRegex(Blocked,'peak_sequential_exposure_limit'):
            execute(self.s,{**p,'id':'peak-check','quantity':'15'},'conservative',a,b,ra,rb,ra['received_at'],rb['received_at'],self.cfg)
