import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

from polyarb.catalog_study import deadline_pairs
from polyarb.market_catalog import connection, get, refresh_page
from polyarb.research_explorer import candidate_list, market_list
from polyarb.store import Store
from polyarb.util import Blocked, load_config, utc
from polyarb.discovery import init


def market(i, title=None):
    return dict(id=str(i),question=title or f'Market {i}',description='Complete contract rules.',
                active=True,closed=False,acceptingOrders=True,conditionId='condition',
                negRisk=False,outcomes=['Yes','No'],clobTokenIds=['111','222'],
                endDate=utc(time.time()+3000),liquidityNum=500,
                events=[{'id':str(200000+i),'title':title or f'Event {i}'}])


class Http:
    def __init__(self,*pages):
        self.pages=iter(pages)
        self.requests=[]

    def get(self,url,query):
        self.requests.append((url,dict(query)))
        page=next(self.pages)
        if isinstance(page,Exception):
            raise page
        return page


class MarketCatalog(unittest.TestCase):
    def test_cursor_survives_restart_and_bad_page_without_partial_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'meta.sqlite3'
            cfg=load_config()
            m=market(1,'Fed 100%')
            with connection(path) as db:
                h=Http(dict(markets=[m],next_cursor='a'))
                self.assertEqual(refresh_page(db,h,cfg)['cycle_pages'],1)
            with self.assertRaisesRegex(Blocked,'catalog_cursor_did_not_advance'):
                with connection(path) as db:
                    refresh_page(db,Http(dict(markets=[market(2)],next_cursor='a')),cfg)
            with connection(path,readonly=True) as db:
                self.assertEqual(get(db,'gamma')['next_cursor'],'a')
                self.assertEqual(market_list(db,search='%')['total'],1)
                self.assertEqual(market_list(db,search='200001')['total'],1)
                self.assertEqual(market_list(db,search='200002')['total'],0)
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute('DELETE FROM markets')
            with connection(path) as db:
                h=Http(dict(markets=[m,market(3)]))
                done=refresh_page(db,h,cfg)
                self.assertEqual(h.requests[0][1]['after_cursor'],'a')
                self.assertTrue(done['exhausted'])
                self.assertEqual(done['retained_this_cycle'],2)
            with connection(path,readonly=True) as db:
                self.assertEqual(market_list(db,market_id='1')['rules']['description'],m['description'])

    def test_legacy_queue_filters_include_unreviewed_and_frozen_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp)
            init(store)
            with store.connect() as db:
                db.executemany('INSERT INTO discovery_rules VALUES(?,?)',
                    [('a',json.dumps(market(1,'Is an election held?'))),('b',json.dumps(market(2)))])
                rows=[('x','1','2','events:3','shared_event',0,'unreviewed','pending',
                       json.dumps(dict(rule_hash_a='a',rule_hash_b='b')))]
                db.executemany('INSERT INTO discovery_queue VALUES(?,?,?,?,?,?,?,?,?)',rows)
                for key in ('priced','pending'):
                    db.execute('INSERT INTO discovery_queue VALUES(?,?,?,?,?,?,?,?,?)',
                               (key,'1','2','events:3','template',1,'proven','verified',rows[0][-1]))
            store.put('discovery_quote','priced',dict(at=time.time(),stage='requested'))
            with Store.readonly(tmp).snapshot() as view,view.connect() as db:
                self.assertEqual(candidate_list(db,search='election',status='unreviewed')['total'],1)
                self.assertEqual(candidate_list(db,market_id='2')['total'],3)
                pending=candidate_list(db,status='quote_pending')
                self.assertEqual([row['id'] for row in pending['rows']],['pending'])
                self.assertEqual(candidate_list(db,status='rejected')['total'],0)
                d=candidate_list(db,key='x')
                self.assertEqual(d['a']['description'],'Complete contract rules.')
                self.assertIsNone(d['last_request'])

    def test_deadline_retrieval_requires_two_events_and_never_sets_verdict(self):
        a=market(1,'Will the election occur by January 2, 2027?')
        b=market(2,'Will the election occur by February 3, 2027?')
        result=list(deadline_pairs({'1':a,'2':b}))
        self.assertEqual({(r['a'],r['b']) for r in result},{('1','2'),('2','1')})
        self.assertTrue(all('status' not in r for r in result))
        b['events']=a['events']
        self.assertEqual(list(deadline_pairs({'1':a,'2':b})),[])
