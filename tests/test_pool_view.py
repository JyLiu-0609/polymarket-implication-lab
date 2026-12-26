import json
import sqlite3
import unittest
from polyarb.research_explorer import pool_list
from polyarb.markets import rule_hash
from polyarb.util import Blocked, utc


class PoolView(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row

    def prepare(self):
        self.db.executescript('''
            CREATE TABLE discovery_pool(id TEXT PRIMARY KEY,body TEXT,seen REAL);
            CREATE TABLE discovery_seen(id TEXT PRIMARY KEY,rule_hash TEXT);
        ''')
        for n in range(1,23):
            m=dict(id=str(n),question='100%_literal' if n==7 else 'Will meteor '+str(n)+' hit?',
                   description='Retained conditions',events=[dict(id='555' if n==7 else '1555',title='title',private='x')],
                   _fetched_at=utc(1234+n),submitted_by='not public',active=True,negRisk=False)
            self.db.execute('INSERT INTO discovery_pool VALUES(?,?,?)',(m['id'],json.dumps(m),1234+n))
            self.db.execute('INSERT INTO discovery_seen VALUES(?,?)',(m['id'],rule_hash(m)))

    def test_absence_is_unknown_and_invalid_filters_fail(self):
        self.assertIsNone(pool_list(self.db)['total'])
        self.prepare()
        for q in [dict(category='sports'),dict(status='eligible'),dict(page=-1),dict(search='x'*101)]:
            with self.assertRaises(Blocked):
                pool_list(self.db,**q)

    def test_search_by_id_event_and_title_and_load_same_version_without_metadata_index(self):
        self.prepare()
        self.db.execute('PRAGMA query_only=ON')
        result=pool_list(self.db,search='MEteor')
        self.assertEqual((result['total'],len(result['rows'])),(21,20))
        self.assertEqual([x['id'] for x in pool_list(self.db,search='meteor',page=1)['rows']],['1'])
        for term in ['7','555','%_']:
            rows=pool_list(self.db,search=term)['rows']
            self.assertIn('7',[x['id'] for x in rows])
            if term!='7':
                self.assertEqual(len(rows),1)
        item=pool_list(self.db,search='555')['rows'][0]
        self.assertEqual(item['status'],'pool_archive')
        detail=pool_list(self.db,market_id='7',expected=item['version'])
        self.assertEqual(detail['rules']['description'],'Retained conditions')
        self.assertNotIn('private',json.dumps(detail))
        self.assertNotIn('submitted_by',detail['rules'])
        with self.assertRaises(Blocked):
            pool_list(self.db,market_id='7',expected='old')

    def test_changed_archive_cannot_supply_a_detail(self):
        self.prepare()
        self.db.execute("UPDATE discovery_seen SET rule_hash='wrong' WHERE id='7'")
        with self.assertRaises(Blocked):
            pool_list(self.db,market_id='7')
        self.db.execute("UPDATE discovery_pool SET body=json_set(body,'$.id','111') WHERE id='3'")
        with self.assertRaises(Blocked):
            pool_list(self.db,market_id='3')
