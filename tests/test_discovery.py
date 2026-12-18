import json
import tempfile
import unittest
from unittest.mock import patch
from polyarb.store import Store
from polyarb.util import Blocked,load_config
from polyarb.markets import MarketClient
from polyarb.discovery import select,reviewed,report,queue,inspect


class DiscoveryTests(unittest.TestCase):
    def test_withdrawal_archives_proof_and_corrects_view_without_mutating_run(self):
        from polyarb.util import ROOT
        from polyarb.discovery import recheck
        from polyarb.pipeline import latest
        x=json.loads((ROOT/'data/withdrawn_team_signal.json').read_text());a,b=x['a'],x['b']
        cs,_=select([{'a':a['id'],'b':b['id'],'retrieval':'topic','priority':5}],[],[a,b],self.cfg,self.s)
        c=cs[0]
        old={'status':'proven','reason':'identical_explicit_full_rules_and_resolution_parameters'}
        reviewed(self.s,c,old)
        candidate={**c,'id':'old-candidate','review':old,'status':'positive_conditional_quote',
                   'curve':{'decision':'positive_conditional_quote'}}
        original={'id':'old-run','finished_at':x['sampled_at'],'candidates':[candidate],
                  'valid_quotes':1,'positive_snapshot_quotes':1,'quote_reasons':{'positive_conditional_quote':1}}
        self.s.put('run','old-run',original);self.s.put('latest','run',{'id':'old-run'})
        self.s.put('run_markets','old-run',{a['id']:a,b['id']:b})
        result=recheck(self.s)
        self.assertEqual(result['withdrawn_keys'],[c['queue_key']])
        self.assertEqual(inspect(self.s,c['queue_key'])['candidate']['status'],'needs_review')
        self.assertEqual(len(self.s.all('withdrawn_discovery_proof')),1)
        self.assertEqual(recheck(self.s)['withdrawn_keys'],[])
        view=latest(self.s)
        self.assertEqual(view['positive_snapshot_quotes'],0)
        self.assertEqual(view['valid_quotes'],0)
        self.assertEqual(view['quote_reasons']['positive_conditional_quote'],0)
        self.assertEqual(view['quote_reasons']['saved_relation_proof_withdrawn'],1)
        self.assertTrue(view['candidates'][0]['proof_withdrawn'])
        self.assertNotIn('curve',view['candidates'][0])
        self.assertEqual(self.s.get('run','old-run'),original)
        self.assertEqual(latest(self.s),view)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(self.tmp.name)
        self.cfg={**load_config(),'seed_market_ids':[],'page_size':1,'max_markets':1}

    def test_bounded_scans_resume_across_processes_and_deduplicate(self):
        class API:
            calls=[]
            def get(self,url,p):
                self.calls.append(p.copy())
                return ({'markets':[{'id':'1','description':'one'}],'next_cursor':'next'}
                        if not p.get('after_cursor') else {'markets':[{'id':'2','description':'two'}],'next_cursor':None})
        api=API()
        a=MarketClient(api,self.s,self.cfg).catalog('first')
        b=MarketClient(api,Store(self.tmp.name),self.cfg).catalog('second')
        c=MarketClient(api,self.s,self.cfg).catalog('third')
        self.assertEqual([p.get('after_cursor') for p in api.calls],[None,'next',None])
        self.assertEqual(b['discovery']['new_market_ids'],1)
        self.assertEqual(c['discovery']['new_market_ids'],0)
        self.assertEqual({m['id'] for m in b['markets']},{'1','2'})
        self.assertEqual(b['discovery']['unique_market_ids_seen'],2)
        self.assertTrue(b['discovery']['reached_end_this_scan'])
        self.assertFalse(b['whole_market_coverage'])

    def test_network_failure_keeps_next_page_and_metadata_rule_changes_count(self):
        class API:
            fail=False;calls=[]
            def get(self,url,p):
                self.calls.append(p.get('after_cursor'))
                if self.fail:raise Blocked('network')
                return {'markets':[{'id':'1','description':str(len(self.calls))}],'next_cursor':str(len(self.calls))}
        api=API();c=MarketClient(api,self.s,self.cfg)
        c.catalog('one');api.fail=True
        failed=c.catalog('two');api.fail=False
        resumed=c.catalog('three')
        self.assertEqual(api.calls,[None,'1','1'])
        self.assertEqual(failed['errors'],['network'])
        self.assertEqual(resumed['discovery']['changed_rule_ids'],1)

    def test_queue_covers_new_families_and_changed_rules_invalidate_key(self):
        markets=[];pairs=[]
        for group in range(4):
            for leg in range(3):
                markets.append({'id':f'{group}-{leg}','description':'rules','events':[{'id':str(group)}]})
            for leg in (1,2):
                pairs.append({'a':f'{group}-0','b':f'{group}-{leg}','priority':0,'retrieval':'shared_event'})
        cfg={**self.cfg,'candidate_limit':2}
        first,_=select(pairs,[],markets,cfg,self.s)
        for c in first:reviewed(self.s,c,{'status':'needs_review','reason':'unproven'})
        second,_=select(pairs,[],markets,cfg,self.s)
        self.assertTrue({c['family'] for c in first}.isdisjoint({c['family'] for c in second}))
        old=first[0]['queue_key']
        changed=[{**m,'description':'changed'} if m['id']==first[0]['a'] else m for m in markets]
        selected,_=select([first[0]],[],changed,{**cfg,'candidate_limit':1},self.s)
        self.assertNotEqual(selected[0]['queue_key'],old)
        self.assertEqual(report(self.s)['cross_market_queue_counts'][0]['status'],'needs_review')
        # The original complete rules survive changed metadata and pool eviction.
        self.assertEqual(inspect(self.s,old)['frozen_markets']['a']['description'],'rules')
        self.assertEqual(inspect(self.s,selected[0]['queue_key'])['frozen_markets']['a']['description'],'changed')
        pending=queue(self.s,'unreviewed',0,2)
        self.assertEqual(len(pending['rows']),2)
        self.assertGreater(pending['total'],2)
        with self.assertRaises(Blocked):queue(self.s,limit=101)

    def test_pool_retention_does_not_recount_evicted_ids_as_new(self):
        class API:
            n=0
            def get(self,url,p):
                self.n+=1
                return {'markets':[{'id':str(1 if self.n==3 else self.n)}],'next_cursor':str(self.n)}
        c=MarketClient(API(),self.s,{**self.cfg,'discovery_pool_limit':1})
        c.catalog('one');c.catalog('two');third=c.catalog('three')
        self.assertEqual(len(third['markets']),1)
        self.assertEqual(third['discovery']['new_market_ids'],0)
        self.assertEqual(third['discovery']['unique_market_ids_seen'],2)

    def test_capacity_and_storage_limits_are_visible(self):
        markets=[{'id':str(i),'description':'x','events':[{'id':str(i//2)}]} for i in range(6)]
        pairs=[{'a':str(i),'b':str(i+1),'retrieval':'topic','priority':5} for i in (0,2,4)]
        selected,cov=select(pairs,[],markets,{**self.cfg,'discovery_queue_limit':2,'candidate_limit':2},self.s)
        self.assertEqual(len(selected),2);self.assertEqual(cov['queue_admission_deferred'],1)
        with patch('polyarb.forward.directory_bytes',return_value=100):
            with self.assertRaisesRegex(Blocked,'discovery_storage_limit'):
                MarketClient(None,self.s,{**self.cfg,'discovery_storage_limit_bytes':100}).catalog('blocked')

    def test_old_pool_rules_are_revalidated_before_orderbooks(self):
        from polyarb.demo import DemoClient
        from polyarb.pipeline import scan
        from polyarb.util import utc
        class Changed(DemoClient):
            book_calls=0
            def refresh(self,mid):
                return {**super().refresh(mid),'description':'material new terms','_fetched_at':utc()}
            def books(self,tokens):
                self.book_calls+=1
                return super().books(tokens)
        client=Changed(self.s)
        with patch('polyarb.pipeline.MarketClient',return_value=client):
            r=scan(self.s,None,{**self.cfg,'max_book_pairs':2,'candidate_limit':20},paper=False)
        self.assertEqual(client.book_calls,0)
        self.assertTrue(any(c.get('quote_error')=='metadata_revalidation:rules_changed_before_quote' for c in r['candidates']))
        self.assertEqual(r['positive_snapshot_quotes'],0)

    def test_only_explicit_cursor_rejection_restarts_the_catalog(self):
        class API:
            reject=False
            def get(self,url,p):
                if self.reject and p.get('after_cursor'):raise Blocked('HTTP 422')
                return {'markets':[{'id':'1'}],'next_cursor':'next'}
        api=API();c=MarketClient(api,self.s,self.cfg)
        c.catalog('first');api.reject=True
        r=c.catalog('second')
        self.assertEqual(r['discovery']['cursor_reset_reason'],'HTTP 422')
        self.assertEqual(r['discovery']['new_market_ids'],0)

    def test_shared_event_retrieves_both_directions_without_promoting_to_proof(self):
        from polyarb.audit import discover
        ms=[{'id':'a','question':'Alpha?','description':'A rules','events':[{'id':'event'}]},
            {'id':'b','question':'Beta?','description':'B rules','events':[{'id':'event'}]}]
        rows,_=discover(ms,{**self.cfg,'candidate_limit':10},self.s)
        directions={(r['a'],r['b']) for r in rows if r['a']!=r['b']}
        self.assertEqual(directions,{('a','b'),('b','a')})
        self.assertEqual(queue(self.s,'unreviewed')['total'],2)

    def test_confirmed_watchlist_is_reserved_and_rotates_independently_of_review_age(self):
        ms=[{'id':str(i),'description':str(i),'events':[{'id':str(i//2)}]} for i in range(6)]
        pairs=[{'a':str(i),'b':str(i+1),'retrieval':'topic','priority':5} for i in (0,2,4)]
        cfg={**self.cfg,'candidate_limit':2,'max_book_pairs':2}
        first,_=select(pairs,[],ms,cfg,self.s)
        for c in first:reviewed(self.s,c,{'status':'proven','reason':'test_only'})
        chosen,cov=select(pairs,[],ms,cfg,self.s)
        watch=[c for c in chosen if c.get('watchlist_recheck')]
        self.assertEqual(len(watch),1);self.assertEqual(cov['confirmed_watchlist_rechecks'],1)
        self.assertTrue(any(c['a']=='4' for c in chosen))
        self.s.put('discovery_quote',watch[0]['queue_key'],{'at':100,'run':'test'})
        next_rows,_=select(pairs,[],ms,cfg,self.s)
        self.assertNotEqual(next(c['queue_key'] for c in next_rows if c.get('watchlist_recheck')),watch[0]['queue_key'])

    def test_old_semantic_rotation_cannot_evict_a_watchlist_quote(self):
        from polyarb.pipeline import scan
        from polyarb.demo import DemoClient
        from polyarb.discovery import init
        init(self.s)
        rows=[{'a':'demo-150','b':'demo-100','retrieval':'known','priority':0,'queue_key':'watch','watchlist_recheck':True},
              {'a':'701491','b':'701496','retrieval':'new','priority':0,'queue_key':'new'},
              {'a':'demo-150','b':'demo-150','retrieval':'control','priority':2,'queue_key':'control'}]
        self.s.put('rotation','semantic',1)
        with patch('polyarb.pipeline.MarketClient',return_value=DemoClient(self.s)),patch('polyarb.pipeline.discover',return_value=(rows,{})):
            result=scan(self.s,None,{**self.cfg,'max_book_pairs':2},paper=False)
        states={c['queue_key']:c['status'] for c in result['candidates']}
        self.assertNotEqual(states['watch'],'deferred_by_book_budget')
        self.assertNotEqual(states['new'],'deferred_by_book_budget')
        self.assertEqual(states['control'],'deferred_by_book_budget')

    def test_public_real_capture_replays_costs_and_frozen_rule_identity(self):
        from pathlib import Path
        from polyarb.discovery import replay
        from polyarb.util import ROOT
        path=ROOT/'data/broad_discovery_capture.json'
        result=replay(path)
        self.assertTrue(result['matches_saved'])
        self.assertEqual(result['decision'],'no_positive_size')
        capture=json.loads(path.read_text());capture['a']['description']='different resolution rule'
        changed=Path(self.tmp.name)/'changed.json';changed.write_text(json.dumps(capture))
        with self.assertRaisesRegex(Blocked,'capture_rule_proof_mismatch'):replay(changed)
