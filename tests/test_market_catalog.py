import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

from polyarb.catalog_study import deadline_pairs, verified_frontier
from polyarb.market_catalog import connection, get, refresh_page, save
from polyarb.research_explorer import candidate_list, market_list, nominations
from polyarb.store import Store
from polyarb.util import ROOT, Blocked, load_config, utc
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

    def test_latest_cursor_is_separate_and_does_not_overwrite_catalog_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'meta.sqlite3'
            cfg=load_config()
            with connection(path) as db:
                refresh_page(db,Http(dict(markets=[market(30)],next_cursor='old')),cfg)
                h=Http(dict(markets=[market(99),market(30)],next_cursor='new'))
                result=refresh_page(db,h,cfg,feed='latest')
                self.assertEqual(h.requests[0][1]['ascending'],'false')
                self.assertNotIn('after_cursor',h.requests[0][1])
                self.assertEqual(result['new_to_index_this_cycle'],1)
                self.assertEqual(get(db,'gamma')['next_cursor'],'old')
                self.assertEqual(get(db,'gamma_latest')['next_cursor'],'new')
                self.assertEqual(db.execute("SELECT generation FROM markets WHERE id='30'").fetchone()[0],1)
            with connection(path) as db:
                h=Http(dict(markets=[market(29),market(28)],next_cursor='newer'))
                result=refresh_page(db,h,cfg,feed='latest')
                self.assertEqual(h.requests[0][1]['after_cursor'],'new')
                self.assertEqual(result['rows_this_cycle'],4)
                self.assertEqual(result['new_to_index_this_cycle'],3)
                self.assertEqual(result['last_id'],'28')
                persistent=market(99)
                save(db,[persistent,market(12)],cfg,time.time(),time.time(),'collector_pool')
                self.assertEqual([row['id'] for row in market_list(db,feed='latest')['rows']],['99','30','29','28'])
                self.assertEqual(market_list(db,feed='latest',search='12')['total'],0)
                self.assertEqual(market_list(db,search='12')['total'],1)
                with self.assertRaisesRegex(Blocked,'market_not_retained'):
                    market_list(db,market_id='12',feed='latest')

    def test_latest_rejects_reordered_or_overlapping_pages_without_moving_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg=load_config()
            with connection(Path(tmp)/'meta.sqlite3') as db:
                refresh_page(db,Http(dict(markets=[market(50),market(49)],next_cursor='a')),cfg,feed='latest')
                for ids in [(48,52),(49,48)]:
                    h=Http(dict(markets=[market(i) for i in ids],next_cursor='b'))
                    with self.assertRaisesRegex(Blocked,'latest_id_order'):
                        refresh_page(db,h,cfg,feed='latest')
                    self.assertEqual(get(db,'gamma_latest')['next_cursor'],'a')
                    self.assertEqual(db.execute('SELECT count(*) FROM markets').fetchone()[0],2)

    def test_latest_rescan_restarts_from_head_and_retains_overlap_as_known(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg=load_config()
            with connection(Path(tmp)/'meta.sqlite3') as db:
                refresh_page(db,Http(dict(markets=[market(50),market(49)],next_cursor='a')),cfg,feed='latest')
                h=Http(dict(markets=[market(51),market(50)],next_cursor='b'))
                result=refresh_page(db,h,cfg,feed='latest',restart=True)
                self.assertNotIn('after_cursor',h.requests[0][1])
                self.assertEqual(result['cycle_pages'],1)
                self.assertEqual(result['new_to_index_this_cycle'],1)
                self.assertEqual(result['first_id'],'51')
                self.assertEqual([row['id'] for row in market_list(db,feed='latest')['rows']],['51','50'])

    def test_tagged_latest_samples_use_independent_cursors_and_deduplicate_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'meta.sqlite3'
            cfg=load_config()
            with connection(path) as db:
                pol=dict(market(105),tags=[{'id':'2'}])
                econ=dict(market(101),tags=[{'id':'101'}])
                h=Http(dict(markets=[pol],next_cursor='politics'))
                a=refresh_page(db,h,cfg,feed='latest',tag=2)
                self.assertEqual(h.requests[0][1]['tag_id'],2)
                self.assertEqual(a['tag_matches_this_cycle'],1)
                h=Http(dict(markets=[dict(pol,tags=[{'id':'2'},{'id':'101'}]),econ],next_cursor='economy'))
                refresh_page(db,h,cfg,feed='latest',tag=101)
                self.assertNotIn('after_cursor',h.requests[0][1])
                self.assertEqual(market_list(db,feed='latest')['total'],2)
                self.assertEqual(get(db,'gamma_latest_tag:2')['next_cursor'],'politics')
                refresh_page(db,Http(dict(markets=[market(107)],next_cursor='new')),cfg,
                             feed='latest',tag=2,restart=True)
                self.assertEqual(market_list(db,feed='latest')['total'],3)
                self.assertEqual(get(db,'gamma_latest_tag:101')['next_cursor'],'economy')
                self.assertIsNone(get(db,'gamma_latest'))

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

    def test_verified_frontier_persists_only_unquoted_families_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            source=Store(path/'collector')
            cfg=load_config()
            now=1798190000.
            run=dict(id='frozen-run',config=cfg)
            real=json.loads((ROOT/'data/v1_rule_cases.json').read_text())['markets']
            twins=[]
            for market_,mid,question,title in zip(real,('10001','10002','10003'),
                 ('Will US unemployment reach at least 5.5% in 2026?',
                  'Will NVIDIA guide Q1 FY2028 revenue above $142.5B?',
                  'WTI Crude Oil (WTI) closes above $77 on December 28?'),
                 ('5.5%','Above $142.5B','$77')):
                twins.extend((market_,dict(market_,id=mid,question=question,groupItemTitle=title)))
            with connection(path/'index.sqlite3') as db:
                save(db,twins,cfg,now,now,'gamma_keyset')
                with self.assertRaisesRegex(Blocked,'frontier_quote_history_unavailable'):
                    verified_frontier(db,Store.readonly(source.directory),run,now=now)
                with source.connect() as log:
                    log.execute('CREATE TABLE quoted_groups (family TEXT PRIMARY KEY, first_run TEXT)')
                    log.execute("INSERT INTO quoted_groups VALUES ('events:138976','previous')")
                first=verified_frontier(db,Store.readonly(source.directory),run,now=now)
                again=verified_frontier(db,Store.readonly(source.directory),run,now=now)
                self.assertEqual(first['by_topic'],{'business':1,'energy':1})
                self.assertEqual(again['persisted_event_families'],0)
                self.assertEqual(again['retained_event_families'],2)
                self.assertEqual(nominations(db,status='proven')['total'],2)

    def test_retained_frontier_never_labels_stale_or_unreviewed_rules_as_priceable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            source=Store(path/'collector')
            with source.connect() as log:
                log.execute('CREATE TABLE quoted_groups (family TEXT PRIMARY KEY, first_run TEXT)')
            cfg=load_config()
            now=1798190000.
            earlier=now-cfg['catalog_ttl_seconds']-5
            run=dict(id='frozen-run',config=cfg)
            proved=json.loads((ROOT/'data/v1_rule_cases.json').read_text())['markets'][0]
            variant=dict(proved,id='8000001',question='Will US unemployment reach at least 5.5% in 2026?',groupItemTitle='5.5%')
            films=[dict(market(i,f'Will the film score at least {score} on Rotten Tomatoes?'),
                        events=[{'id':'film'}],endDate=utc(now+3000))
                   for i,score in ((91,95),(92,90))]
            with connection(path/'index.sqlite3') as db:
                save(db,[proved,variant,*films],cfg,now,earlier,'gamma_keyset')
                initial=verified_frontier(db,Store.readonly(source.directory),run,now=now)
                broad=verified_frontier(db,Store.readonly(source.directory),run,now=now,include_retained=True)
                self.assertEqual(initial['searched_markets'],0)
                self.assertEqual(broad['by_status'],{'needs_evidence':1,'unreviewed':1})
                self.assertEqual(nominations(db,status='proven')['total'],0)
                self.assertEqual(nominations(db,status='quote_pending')['total'],0)
                detail=nominations(db,key=nominations(db,status='needs_evidence')['rows'][0]['id'])
                self.assertEqual(detail['review']['reason'],'retained_rules_require_current_refresh')
                self.assertIsNone(detail['last_request'])
                self.assertEqual(verified_frontier(db,Store.readonly(source.directory),run,
                    now=now,include_retained=True)['persisted_event_families'],0)
