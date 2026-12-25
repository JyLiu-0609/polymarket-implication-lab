import json
import tempfile
import time
import unittest

from polyarb.coverage import browse_events, compare_requests, report
from polyarb.discovery import init
from polyarb.store import Store
from polyarb.util import load_config, utc


class OrbitCoverage(unittest.TestCase):
    def test_separate_rolling_pool_and_frozen_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            writer=Store(tmp)
            init(writer)
            now=time.time()
            market=dict(id='a',question='Will inflation rise?',conditionId='condition',
                        description='Complete rules.',active=True,closed=False,events=[{'id':'731','title':'Inflation'}],
                        clobTokenIds=['yes','no'],outcomes=['Yes','No'],acceptingOrders=True,
                        negRisk=False,endDate=utc(now+900),liquidityNum=500)
            entries=[market,dict(market,id='b',question='Will inflation fall?'),
                     dict(market,id='c',question='Will the election be held?',events=[],liquidityNum=1),
                     dict(market,id='stale')]
            with writer.connect() as db:
                db.executemany('INSERT INTO discovery_pool VALUES(?,?,?)',
                    [(m['id'],json.dumps(m),now-900 if m['id']=='stale' else now) for m in entries])
            cfg=dict(load_config(),background=True)
            run=dict(id='frozen',config=cfg,catalog_count=40,eligible_count=11,candidates=[
                dict(id='proof',a='a',b='b',family='events:731',question_a=market['question'],
                     review={'status':'proven','measurement':{'family':'rates'}},
                     status='quote_blocked',first_quote=True)])
            with Store.readonly(tmp).snapshot() as view:
                data=report(view,run)
                listing=browse_events(view,run,'rates','inflation')
                self.assertEqual(listing['total'],1)
                self.assertEqual(listing['events'][0]['candidates'],1)
                self.assertEqual(listing['events'][0]['markets'],2)
                self.assertNotIn('contracts',listing['events'][0])
                detail=browse_events(view,run,'rates',event_id='731')['events'][0]
                self.assertEqual(len(detail['contracts']),3)
                self.assertEqual(detail['eligible'],2)
                self.assertEqual(detail['relations'][0]['id'],'proof')
                self.assertFalse(detail['relations'][0]['priced'])
                self.assertEqual(browse_events(view,run,'technology','inflation')['total'],0)
            self.assertEqual(data['scan']['catalog'],40)
            self.assertEqual(data['scan']['candidate_groups'],1)
            self.assertEqual(data['scan']['by_topic']['rates']['priced'],0)
            self.assertEqual((data['catalog']['markets'],data['catalog']['eligible'],data['catalog']['events']),(3,2,1))
            self.assertEqual(data['catalog']['by_topic']['rates']['eligible_events'],1)
            self.assertEqual(data['catalog']['by_topic']['politics']['excluded'],{'below_liquidity_filter':1})
            self.assertEqual(data['catalog']['by_topic']['politics']['missing'],1)
            with writer.connect() as db:
                db.execute('UPDATE discovery_pool SET seen=?',(now-900,))
            with Store.readonly(tmp).snapshot() as view:
                self.assertEqual(browse_events(view,run,'rates')['total'],0)
                historical=browse_events(view,run,'rates',event_id='731')['events'][0]
                self.assertEqual(historical['eligible'],0)
                self.assertEqual(historical['contracts'][0]['excluded'],'outside_catalog_freshness_window')
                self.assertEqual(historical['candidates'],1)

    def test_equal_budget_clipped_within_each_round(self):
        def row(group,first,valid):
            return ['a','b','rates',group,first,valid,False,False]
        data=compare_requests([{'survey':{'rows':[row('new',True,True),row('old',False,False),row('more',False,True)]}},
                               {'survey':{'rows':[row('alone',True,True)]}}])
        self.assertEqual(data['matched_requests_per_arm'],1)
        self.assertEqual(data['matched_rounds'],1)
        self.assertEqual((data['arms']['first']['priced'],data['arms']['revisit']['priced']),(1,0))
