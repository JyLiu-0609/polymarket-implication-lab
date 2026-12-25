"""Research leads in the catalog are never rule proofs."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from polyarb.catalog_study import threshold_nomination, verified_frontier
from polyarb.market_catalog import connection, save
from polyarb.research_explorer import nominations
from polyarb.store import Store
from polyarb.util import load_config

RULES=Path(__file__).with_name('anduril_rule_pair.json')
AT=1798190000.


class DeadlineFrontierTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.source=Store(self.root/'source')
        self.cfg=load_config()
        self.view=Store.readonly(self.source.directory)
        self.run=dict(id='catalog-as-of',config=self.cfg)
        self.markets=json.loads(RULES.read_text())
        with self.source.connect() as db:
            db.execute('CREATE TABLE quoted_groups (family TEXT PRIMARY KEY)')

    def add(self,db,markets):
        save(db,markets,self.cfg,AT,AT,'collector_pool')

    def test_shared_official_rule_deadlines_become_only_a_research_lead(self):
        with connection(self.root/'index') as db:
            self.add(db,self.markets)
            result=verified_frontier(db,self.view,self.run,now=AT,include_retained=True)
            self.assertEqual(result['by_status'],{'unreviewed':1})
            self.assertEqual(result['proof_checks'],{})
            row=nominations(db)['rows'][0]
            detail=nominations(db,key=row['id'])
            self.assertEqual(detail['reason'],'shared_rule_deadline_candidate')
            self.assertEqual(detail['a']['id'],'7818374')
            self.assertEqual(detail['b']['id'],'7818375')
            self.assertIsNone(detail['last_request'])
            self.assertEqual(nominations(db,status='quote_pending')['total'],0)
            again=verified_frontier(db,self.view,self.run,now=AT,include_retained=True)
            self.assertEqual(again['persisted_event_families'],0)

    def test_exact_duplicate_deadline_anchor_counts_once_across_event_ids(self):
        copies=[dict(m,id=str(91000+i),events=[{'id':'90000','title':'Anduril IPO dates'}])
                for i,m in enumerate(self.markets)]
        with connection(self.root/'index') as db:
            self.add(db,[*self.markets,*copies])
            result=verified_frontier(db,self.view,self.run,now=AT,include_retained=True)
            self.assertEqual(result['persisted_event_families'],1)
            self.assertEqual(nominations(db)['total'],1)

    def test_already_quoted_alias_blocks_identical_deadline_anchor(self):
        alias=dict(self.markets[0],id='91001',events=[{'id':'90000','title':'Anduril IPO dates'}])
        with self.source.connect() as db:
            db.execute("INSERT INTO quoted_groups VALUES ('events:90000')")
        with connection(self.root/'index') as db:
            self.add(db,[*self.markets,alias])
            result=verified_frontier(db,self.view,self.run,now=AT,include_retained=True)
            self.assertEqual(result['persisted_event_families'],0)
            self.assertEqual(nominations(db)['total'],0)

    def test_different_resolution_terms_do_not_collide(self):
        self.markets[1]['description']+=' A secondary listing also qualifies.'
        with connection(self.root/'index') as db:
            self.add(db,self.markets)
            result=verified_frontier(db,self.view,self.run,now=AT,include_retained=True)
            self.assertEqual(result['persisted_event_families'],0)

    def test_opt_in_cross_event_deadline_binds_both_ids_without_proving(self):
        self.markets[1]['events']=[{'id':'90001','title':'Second listing event'}]
        with connection(self.root/'index') as db:
            self.add(db,self.markets)
            self.assertEqual(verified_frontier(db,self.view,self.run,now=AT,include_retained=True)
                             ['persisted_event_families'],0)
            result=verified_frontier(db,self.view,self.run,now=AT,include_retained=True,expand_retrieval=True)
            self.assertEqual(result['by_status'],{'unreviewed':1})
            key=next(iter(result['placements']))
            self.assertEqual(key,'events:'+','.join(sorted((self.markets[0]['events'][0]['id'],'90001'))))
            detail=nominations(db,key=nominations(db)['rows'][0]['id'])
            self.assertEqual(detail['retrieval'],'cross_event_deadline_review_frontier')
            self.assertIsNone(detail['last_request'])
            self.assertEqual(nominations(db,status='quote_pending')['total'],0)
            self.assertEqual(verified_frontier(db,self.view,self.run,now=AT,include_retained=True,
                             expand_retrieval=True)['persisted_event_families'],0)

    def test_cross_event_alias_cannot_reopen_a_previously_quoted_component_event(self):
        self.markets[1]['events']=[{'id':'90001','title':'Second listing event'}]
        with self.source.connect() as db:
            db.execute("INSERT INTO quoted_groups VALUES ('events:90000,90001')")
        with connection(self.root/'index') as db:
            self.add(db,self.markets)
            result=verified_frontier(db,self.view,self.run,now=AT,include_retained=True,expand_retrieval=True)
            self.assertEqual(result['persisted_event_families'],0)

    def test_opt_in_suffix_and_rank_keep_metric_direction_and_rule_boundaries(self):
        def lead(title,description='An exact published rule with the same complete decision procedure.'):
            return threshold_nomination(dict(question=title,description=description),expanded=True)
        lower=lead('Result of Test 2027: 2.5% or lower?')
        upper=lead('Result of Test 2027: 3.0% or lower?')
        high=lead('Result of Test 2027: 3.0% or higher?')
        first,last=(lead(f'Test place in the top {number} by June 30, 2027?') for number in (5,10))
        self.assertEqual(lower[0],upper[0])
        self.assertGreater(lower[1],upper[1])
        self.assertNotEqual(high[0],upper[0])
        self.assertEqual(first[0],last[0])
        self.assertGreater(first[1],last[1])
        self.assertNotEqual(first[0],lead('Test place in the top 10 by June 30, 2027?',
                                         'A changed source or fallback.')[0])
        self.assertIsNone(lead('Top 5 or at least 40?'))

    def test_confirmed_tag_can_recover_unknown_sector_lead_without_declaring_proof(self):
        class Fixture:
            def get(self,url,query):
                return dict(markets=markets)

        from polyarb.market_catalog import refresh_page
        markets=[]
        for i,m in enumerate(self.markets):
            date=('June 30, 2027','December 31, 2027')[i]
            markets.append(dict(m,question=f'Will the prototype pass by {date}?',
                 description=f'This resolves Yes if the specific prototype passes by {date}, 11:59 PM ET.',
                 events=[{'id':'5501','title':'Prototype milestones'}],tags=[{'id':'1401'}]))
        markets.sort(key=lambda m:int(m['id']),reverse=True)
        with connection(self.root/'index') as db:
            refresh_page(db,Fixture(),self.cfg,now=AT,feed='latest',tag=1401)
            ordinary=verified_frontier(db,self.view,self.run,now=AT,include_retained=True,expand_retrieval=True)
            self.assertEqual(ordinary['persisted_event_families'],0)
            scoped=verified_frontier(db,self.view,self.run,now=AT,include_retained=True,expand_retrieval=True,
                                     tagged_sample=True)
            self.assertEqual(scoped['by_status'],{'unreviewed':1})
            detail=nominations(db,key=nominations(db)['rows'][0]['id'])
            self.assertEqual(detail['family'],'events:5501')
            self.assertEqual(detail['official_tags'],[1401])
            self.assertEqual(detail['status'],'unreviewed')
            self.assertIsNone(detail['last_request'])

    def test_treasury_thresholds_only_normalize_two_matching_clauses_for_nominations(self):
        def lead(amount,extra='',condition='less than'):
            market={
                'question':f'Will the 2-year Treasury yield dip below {amount}% in 2027?',
                'description':f'The rate is {condition} {amount}% on a trading date. '
                              f'This market resolves when the rate is lower than {amount}%. '+extra,
            }
            return threshold_nomination(market,expanded=True)
        self.assertEqual(lead('4.60')[0],lead('4.75')[0])
        self.assertGreater(lead('4.60')[1],lead('4.75')[1])
        self.assertIsNone(lead('4.60',condition='not higher than'))
        self.assertNotEqual(lead('4.60','A different publication cutoff.')[0],lead('4.75')[0])
