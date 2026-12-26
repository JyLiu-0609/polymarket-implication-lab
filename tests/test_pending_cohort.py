"""Archived absence of a quote is not evidence of currently available supply."""
import json
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from polyarb.discovery import init
from polyarb.research_explorer import candidate_list
from polyarb.store import Store
from polyarb.util import Blocked


class PendingCohort(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(directory))
        init(self.store)
        self.db = self.enterContext(closing(self.store.connect()))
        self.enterContext(patch('time.time', return_value=1000))

    def add(self, key, a, b, end_a, end_b, family='events:10', category='rates'):
        for mid,end in ((a,end_a),(b,end_b)):
            market = dict(id=mid, question='Policy '+mid, endDate=end)
            self.db.execute('INSERT OR IGNORE INTO discovery_rules VALUES(?,?)',
                            (mid,json.dumps(market)))
            self.db.execute('INSERT OR IGNORE INTO discovery_seen VALUES(?,?)',(mid,mid))
        body=dict(rule_hash_a=a,rule_hash_b=b,review=dict(measurement=dict(family=category)))
        self.db.execute('INSERT INTO discovery_queue VALUES(?,?,?,?,?,?,?,?,?)',
                        (key,a,b,family,'template',100,'proven','stored',json.dumps(body)))

    def query(self, **kwargs):
        return candidate_list(self.db,status='quote_pending',**kwargs)

    def test_separate_controls_expired_rule_changes_and_unknown(self):
        self.add('baseline','0','0',2000,2000)
        self.add('ends_now','1','2',2000,1000)
        self.add('unknown','3','4','invalid',3000)
        self.add('changed','5','6',3000,3000)
        self.db.execute("UPDATE discovery_seen SET rule_hash='different' WHERE id='5'")
        self.add('future','7','8',1001,2000)
        self.add('quoted','9','10',1001,2000)
        self.db.execute("INSERT INTO objects VALUES('discovery_quote','quoted','{}',1000)")
        result=self.query()
        self.assertEqual(result['total'],5)
        self.assertEqual(result['backlog']['counts'],dict(baseline=1,past_end=1,unknown=1,changed=1,recheck=1))
        self.assertEqual(result['backlog']['pairs'],4)
        self.assertEqual(result['backlog']['groups'],1)
        self.assertIsNone(result['backlog']['unseen_groups'])
        self.assertEqual(self.query(pending='recheck')['rows'][0]['id'],'future')
        self.assertEqual(self.query(pending='past_end')['rows'][0]['id'],'ends_now')
        self.assertEqual(self.query(pending='past_end')['backlog'],result['backlog'])
        with self.assertRaises(Blocked):
            self.query(pending='anything')

    def test_unknown_is_not_fresh_and_frozen_version_does_not_imply_new_group(self):
        self.db.execute('CREATE TABLE quoted_groups(family TEXT PRIMARY KEY,first_run TEXT)')
        self.db.execute("INSERT INTO quoted_groups VALUES('events:10','old')")
        self.add('forward','1','2',1001,2000)
        self.add('reverse','2','1',2000,1001)
        self.add('new','3','4',2000,3000,'events:11','sports')
        self.add('missing','5','6',2000,3000,'unclassified')
        self.db.execute("DELETE FROM discovery_seen WHERE id='5'")
        result=self.query()
        self.assertEqual(result['backlog']['pairs'],3)
        self.assertEqual(result['backlog']['groups'],2)
        self.assertEqual(result['backlog']['unseen_groups'],1)
        self.assertEqual(result['backlog']['counts']['unknown'],1)
        self.assertEqual(self.query(category='rates')['backlog']['unseen_groups'],0)
        self.assertEqual(self.query(search='Policy 3')['backlog']['counts']['recheck'],1)
        self.assertEqual(self.query(market_id='1')['backlog']['pairs'],1)

    def test_filter_before_pagination_and_keep_empty_cohorts(self):
        for i in range(22):
            self.add('old'+str(i), str(100+i),'1',900,2000)
        self.add('new','8','9',2000,2000)
        self.assertEqual(len(self.query(pending='past_end',page=1)['rows']),2)
        self.assertEqual(self.query(pending='recheck')['total'],1)
        self.assertEqual(self.query(pending='baseline')['total'],0)
        self.assertEqual(self.query(pending='baseline')['backlog']['counts']['past_end'],22)
        self.assertEqual(self.query(category='other')['backlog']['pairs'],0)


class QueueCapacityTests(unittest.TestCase):
    def test_keep_missing_ids_out_of_exploration_pass_and_fill_in_order(self):
        from scripts.check_queue_capacity import unseen_first
        markets = {k:dict(events=[dict(id=v)] if v else []) for k,v in
                   [('a','1'),('b','2'),('c','2'),('d','3'),('e','4'),('f',None)]}
        rows = [dict(a=x,b=y) for x,y in [('a','d'),('b','f'),('b','c'),('b','e'),('d','e')]]
        self.assertEqual(unseen_first(rows,markets,['1'],2), [rows[2],rows[4]])
        self.assertEqual(unseen_first(rows,markets,['1'],4), [rows[2],rows[4],rows[0],rows[1]])
        self.assertEqual(unseen_first(rows,markets,['1'],0), [])

    def test_public_reproduction_and_complete_denominators(self):
        from scripts.check_queue_capacity import check_projection
        root = Path(__file__).resolve().parents[1]
        doc = json.loads((root/'docs/acceptance/orbit-queue-coverage-2026-12-26.json').read_text())
        sample = json.loads((root/'data/orbit-queue-projection-2026-12-26.json').read_text())
        r = doc['allocation']
        check_projection(sample,r)
        for name in ('prefix','unseen_first'):
            self.assertEqual(sum(r[name]['verdicts'].values()),r[name]['directions'])
            self.assertEqual(sum(r[name]['title_category'].values()),r[name]['directions'])
        self.assertIsNone(r['pricing'])
        self.assertEqual(sum(r['scope']['excluded'].values())+r['scope']['eligible'],r['scope']['catalog_size'])
        sample['rows'].pop()
        with self.assertRaisesRegex(ValueError,'wrong projection'):
            check_projection(sample,r)
