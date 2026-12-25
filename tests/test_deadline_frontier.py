"""Research leads in the catalog are never rule proofs."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from polyarb.catalog_study import verified_frontier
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
