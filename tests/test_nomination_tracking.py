"""Synthetic, local, no order books. Admission never follows from a catalog timestamp."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from polyarb.discovery import init
from polyarb.market_catalog import connection, put
from polyarb.markets import rule_hash
from polyarb.research_explorer import nominations
from polyarb.store import Store
from polyarb.util import Blocked, digest, utc
from test_market_catalog import market


class Tracking(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = Store(Path(root.name)/'scan')
        init(self.store)
        self.now = 1800000000
        self.run = dict(id='r', mode='LIVE_PUBLIC_DATA_PAPER_ONLY',
                        config={'catalog_ttl_seconds':300})
        self.store.put('latest','run',{'id':'r'})
        self.store.put('run','r',self.run)
        self.index = self.enterContext(connection(Path(root.name)/'index.db'))
        self.a, self.b = market(21), market(3)
        self.c = dict(a='21', b='3', family='events:9', retrieval='threshold_review_frontier')
        self.item = dict(as_of=utc(self.now-10), candidate=self.c, markets=[self.a,self.b],
                         catalog_observed_at=[utc(self.now-311),utc(self.now-310)],
                         review={'status':'unreviewed'})
        self.key = digest(['21','3',rule_hash(self.a),rule_hash(self.b)])
        self.insert(self.key,self.item)
        self.place = dict(at=self.item['as_of'], source_run='original', persisted_event_families=1,
                          placements={'events:9':dict(a='21',b='3',sector='business',status='unreviewed',
                                                     retrieval=self.c['retrieval'])})
        put(self.index,'verified_frontier',self.place)

    def insert(self,key,item):
        self.index.execute('INSERT OR REPLACE INTO nominations VALUES(?,?,?,?,?)',
                           (key,'business','unreviewed',self.now-10,json.dumps(item)))

    def pool(self,m,age=30,version=None):
        with self.store.connect() as db:
            db.execute('INSERT OR REPLACE INTO discovery_pool VALUES(?,?,?)',
                       (m['id'],json.dumps(m),self.now-age))
            db.execute('INSERT OR REPLACE INTO discovery_seen VALUES(?,?)',
                       (m['id'],version or rule_hash(m)))

    def read(self,detail=True,**kw):
        if detail:
            kw.setdefault('key',self.key)
        with Store.readonly(self.store.directory).snapshot() as view:
            return nominations(self.index,observer=view,now=self.now,**kw)

    def test_original_and_latest_are_distinct_and_ordered(self):
        self.pool(self.a,300)
        self.pool(self.b,301)
        row=self.read()
        self.assertEqual(row['status'],'unreviewed')
        state=row['tracking']
        self.assertEqual(state['state'],'stale')
        self.assertEqual(state['run'],'r')
        self.assertEqual([leg['id'] for leg in state['legs']],['21','3'])
        self.assertEqual([leg['archive_age'] for leg in state['legs']],[301,300])
        self.assertEqual([leg['pool_age'] for leg in state['legs']],[300,301])
        self.assertEqual([leg['clock'] for leg in state['legs']],['fresh','stale'])
        self.assertEqual(state['queue'],'absent')
        self.assertIsNone(state['pair_recorded'])
        self.assertNotIn('priceable',state)

    def test_both_fresh_still_needs_rule_review_and_no_implicit_request(self):
        self.pool(self.a)
        self.pool(self.b,0)
        with self.store.connect() as db:
            db.execute('CREATE TABLE quoted_pairs(lo,hi,first_run,last_at,PRIMARY KEY(lo,hi))')
            db.execute("INSERT INTO quoted_pairs VALUES('21','3','old',?)",(self.now-3,))
            db.execute("INSERT INTO discovery_queue(key,a,b,status) VALUES('reverse','3','21','proven')")
        state=self.read()['tracking']
        self.assertEqual((state['state'],state['queue'],state['pair_recorded']),('fresh','absent',True))
        self.assertEqual(self.read()['last_request'],None)
        self.assertEqual(self.read()['review']['status'],'unreviewed')
        with self.store.connect() as db:
            db.execute("INSERT INTO discovery_queue(key,a,b,status) VALUES(?,'21','3','needs_review')",(self.key,))
        self.assertEqual(self.read()['tracking']['queue'],'needs_review')

    def test_archived_seen_absent_and_not_indexed(self):
        with self.store.connect() as db:
            db.execute("INSERT INTO discovery_seen VALUES('21',?)",(rule_hash(self.a),))
        state=self.read()['tracking']
        self.assertEqual([x['presence'] for x in state['legs']],['seen_only','not_indexed'])
        self.assertEqual(state['state'],'absent')
        self.pool(self.a)
        self.assertEqual(self.read()['tracking']['state'],'partial')
        with self.store.connect() as db:
            db.execute('DROP TABLE discovery_pool')
        self.assertEqual(self.read()['tracking']['state'],'unknown')

    def test_inconsistent_metadata_never_counts_as_current(self):
        self.pool(self.b)
        for updated,age,version,expected in [
                (dict(self.a,description='Different fallback'),0,None,'changed'),
                (self.a,0,'x'*64,'unknown'),(self.a,-1,None,'unknown')]:
            with self.subTest(expected=expected,age=age):
                self.pool(updated,age,version)
                self.assertEqual(self.read()['tracking']['state'],expected)
        self.pool(self.a)
        with self.store.connect() as db:
            db.execute("UPDATE discovery_pool SET body='bad json' WHERE id='21'")
        self.assertEqual(self.read()['tracking']['state'],'unknown')
        self.pool(self.a)
        self.store.put('run','r',dict(self.run,config={}))
        self.assertIsNone(self.read()['tracking']['ttl'])
        self.assertEqual(self.read()['tracking']['state'],'unknown')

    def test_unknown_archive_clock_and_swapped_rule_versions(self):
        self.item.pop('catalog_observed_at')
        self.insert(self.key,self.item)
        self.assertIsNone(self.read()['tracking']['legs'][0]['archive_age'])
        self.item['catalog_observed_at']=[utc(self.now+20),utc(self.now-12)]
        self.insert(self.key,self.item)
        self.assertIsNone(self.read()['tracking']['legs'][0]['archive_age'])
        self.item['markets'].reverse()
        self.insert(self.key,self.item)
        self.assertEqual(self.read()['tracking']['state'],'invalid')
        self.assertEqual(self.read(False)['rows'][0]['tracking']['state'],'invalid')

    def test_frontier_excludes_other_same_time_rows_and_supports_search(self):
        self.insert('unrelated',dict(self.item,candidate=dict(self.c,family='events:77')))
        result=self.read(False,frontier=True)
        self.assertEqual((result['total'],result['frontier']['size']),(1,1))
        self.assertEqual(result['rows'][0]['id'],self.key)
        self.assertEqual(result['rows'][0]['tracking'],self.read(frontier=True)['tracking'])
        self.assertEqual(self.read(False,frontier=True,search='missing')['total'],0)
        with self.assertRaises(Blocked):
            self.read(frontier=True,key='unrelated')
        self.index.execute('DELETE FROM nominations WHERE key=?',(self.key,))
        with self.assertRaises(Blocked):
            self.read(False,frontier=True)

    def test_empty_and_missing_frontiers_are_different(self):
        self.index.execute("DELETE FROM checkpoint")
        with self.assertRaises(Blocked):
            self.read(False,frontier=True)
        put(self.index,'verified_frontier',dict(self.place,placements={},persisted_event_families=0))
        self.assertEqual(self.read(False,frontier=True)['total'],0)

    def test_batch_pin_binds_list_to_detail_and_detects_mislabelled_rows(self):
        pin=self.read(False,frontier=True)['frontier']['version']
        self.assertEqual(self.read(frontier=True,expected_batch=pin)['id'],self.key)
        put(self.index,'verified_frontier',dict(self.place,source_run='other'))
        with self.assertRaisesRegex(Blocked,'nomination_batch_changed'):
            self.read(frontier=True,expected_batch=pin)
        self.index.execute("UPDATE nominations SET sector='politics'")
        with self.assertRaisesRegex(Blocked,'nomination_batch_inconsistent'):
            self.read(False,frontier=True)

    def test_merged_archive_key_preserves_queue_binding_but_wrong_keys_do_not(self):
        collision=digest([self.key,self.item])
        self.insert(collision,self.item)
        with self.store.connect() as db:
            db.execute("INSERT INTO discovery_queue(key,a,b,status) VALUES(?,'21','3','rejected')",(self.key,))
        self.assertEqual(self.read(key=collision)['tracking']['queue'],'rejected')
        with self.assertRaisesRegex(Blocked,'nomination_batch_inconsistent'):
            self.read(False,frontier=True)
        self.item['markets'][0]['description']='not the recorded rule'
        self.insert(collision,self.item)
        self.assertEqual(self.read(key=collision)['tracking']['state'],'invalid')

    def test_collector_snapshot_and_unchanged_legacy_call(self):
        self.pool(self.a)
        with Store.readonly(self.store.directory).snapshot() as view:
            result=nominations(self.index,observer=view,now=self.now,frontier=True)
            self.assertEqual(result['rows'][0]['tracking']['state'],'partial')
            with view.connect() as db:
                self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0],1)
                self.assertEqual(db.total_changes,0)
        self.assertIsNone(nominations(self.index,key=self.key)['tracking'])
        self.assertEqual(self.read(False,page=1)['rows'],[])
        self.assertEqual(self.read(False,frontier=True,category='politics')['total'],0)
