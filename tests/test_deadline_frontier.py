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

    def test_balanced_replay_spends_a_known_curve_slot_on_a_pending_new_topic(self):
        def treasury(market, mid, event, tenor, amount):
            description = (
                f'The daily {tenor}-year Treasury par yield curve rate is less than {amount}% on a trading date. '
                f'This market resolves when the rate is lower than {amount}%.'
            )
            source = ('https://home.treasury.gov/resource-center/data-chart-center/interest-rates/'
                      'TextView?type=daily_treasury_yield_curve&field_tdr_date_value=2027')
            return dict(market,id=mid,events=[{'id':event}],
                        question=f'Will the {tenor}-year Treasury yield dip below {amount}% in 2027?',
                        description=description,resolutionSource=source,endDate='2028-01-01T04:59:00Z',
                        tags=[{'id':'100328','slug':'economy'}])

        markets = [treasury(self.markets[0],'90010','1001',2,'4.50'),
                   treasury(self.markets[0],'90011','1002',5,'4.50'),
                   treasury(self.markets[1],'90012','1002',5,'4.75')]
        for market,date in zip(self.markets,('June 30, 2027','December 31, 2027')):
            markets.append(dict(market,question=f'Will the prototype pass by {date}?',
                description=f'This resolves Yes if the specific prototype passes by {date}, 11:59 PM ET.',
                events=[{'id':'5501'}],tags=[{'id':'74','slug':'science'}]))

        with self.source.connect() as history:
            history.execute("INSERT INTO quoted_groups VALUES ('events:1001')")
        for balanced,event in ((False,'events:1002'),(True,'events:5501')):
            with connection(self.root/f'index-{balanced}') as db:
                self.add(db,markets)
                markers=[('gamma_latest_tag:'+m['tags'][0]['id'],m['id'],int(m['tags'][0]['id']))
                         for m in markets]
                db.executemany('INSERT INTO latest_members (scope,id,confirmed_tag) VALUES (?,?,?)',markers)
                result=verified_frontier(db,self.view,self.run,now=AT,limit=1,include_retained=True,
                                         expand_retrieval=True,tagged_sample=True,balance_portfolio=balanced)
                self.assertEqual(list(result['placements']),[event])
                self.assertEqual(result['by_status'],{'unreviewed':1})
                self.assertEqual(result['book_calls'],0)
                if balanced:
                    self.assertEqual(result['excluded']['existing_portfolio_subject'],1)
                    detail=nominations(db,key=nominations(db)['rows'][0]['id'])
                    self.assertEqual((detail['category'],detail['topic_source']),
                                     ('science','confirmed_topic_tag'))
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


class PortfolioFrontier(unittest.TestCase):
    def test_shared_confirmed_tag_is_scoped_and_ambiguous_topic_is_unknown(self):
        from polyarb.catalog_study import portfolio_topic

        a=dict(id='11',question='Will a prototype work in December?',tags=[{'id':'74','slug':'science'}])
        b=dict(a,id='12')
        self.assertEqual(portfolio_topic(a,b,{'11':{74},'12':{74}}),('science','confirmed_topic_tag'))
        self.assertEqual(portfolio_topic(a,b,{'11':{74},'12':set()}),('unknown','unclassified'))
        extra=[{'id':'74','slug':'science'},{'id':'1401','slug':'tech'}]
        self.assertEqual(portfolio_topic(dict(a,tags=extra),dict(b,tags=extra),
                         {'11':{74,1401},'12':{74,1401}}),('unknown','unclassified'))

    def test_us_treasury_tenors_share_year_only_under_official_daily_source(self):
        from polyarb.catalog_study import treasury_curve_subject

        source=('https://home.treasury.gov/resource-center/data-chart-center/interest-rates/'
                'TextView?type=daily_treasury_yield_curve&field_tdr_date_value=2027')
        one=dict(question='Will the 5-year Treasury yield hit 5.00% in 2027?',resolutionSource=source,
                 description='This uses the daily 5-year Treasury par yield curve rate.')
        two=dict(one,question='Will the 30-year Treasury yield dip below 4.00% in 2027?',
                 description='This uses the daily 30-year Treasury par yield curve rate.')
        self.assertEqual(treasury_curve_subject(one),'us_treasury_daily_curve:2027')
        self.assertEqual(treasury_curve_subject(one),treasury_curve_subject(two))
        self.assertIsNone(treasury_curve_subject(dict(two,resolutionSource=source.replace('2027','2028'))))
        self.assertIsNone(treasury_curve_subject(dict(two,description='A minute-by-minute traded yield.')))

    def test_topic_allocation_prefers_underrepresented_known_domains(self):
        from collections import Counter
        from polyarb.catalog_study import portfolio_order

        incoming=[('business',1),('business',2),('unknown',3),('technology',4),('science',5)]
        counts=Counter({'business':1})
        order=portfolio_order(incoming,counts)
        first=next(order);counts[first[0]]+=1
        second=next(order);counts[second[0]]+=1
        self.assertEqual([first,second],[('technology',4),('science',5)])
        self.assertEqual(list(order),[('business',1),('business',2),('unknown',3)])
