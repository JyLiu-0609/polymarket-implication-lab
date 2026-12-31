"""A full persistent queue must not turn a temporary recheck into a discovery."""
import tempfile
import unittest

from polyarb.discovery import reviewed, select
from polyarb.store import Store
from polyarb.util import load_config


class TemporaryReviewTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Store(folder.name)
        self.cfg=dict(load_config(),discovery_queue_limit=1,background=True)
        self.markets=[dict(id=k,description=k,events=[dict(id='abc')]) for k in 'abcd']
        self.row=dict(a='c',b='d',priority=-2,retrieval='verified_cross_sector')
        select([dict(self.row,a='a',b='b')],[],self.markets,self.cfg,self.db)

    def pick(self,row=None):
        rows,cov=select([row or self.row],[],self.markets,self.cfg,self.db)
        self.assertEqual(len(rows),1)
        return rows[0],cov['new_semantic_pairs_selected']

    def test_recheck_count_survives_restart_but_does_not_suppress_a_rule_check(self):
        a,n=self.pick()
        self.assertTrue(a['transient'])
        self.assertEqual(n,1)
        reviewed(self.db,a,dict(status='proven',reason='fixture'))
        self.db=Store(self.db.directory)
        b,n=self.pick()
        self.assertEqual(n,0)
        self.assertEqual(a['queue_key'],b['queue_key'])
        self.assertNotIn('review',b)
        self.assertFalse(b.get('watchlist_recheck'))
        reviewed(self.db,b,dict(status='rejected',reason='later_fixture'))
        self.assertEqual(self.pick()[1],0)
        with self.db.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_queue').fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='review_revision'").fetchone()[0],2)

    def test_version_direction_and_unreviewed_request(self):
        a,_=self.pick()
        self.assertEqual(self.pick()[1],1)  # selection alone never means reviewed
        reviewed(self.db,a,dict(status='needs_review',reason='unknown_fixture'))
        self.assertEqual(self.pick()[1],0)
        self.assertEqual(self.pick(dict(self.row,a='d',b='c'))[1],1)
        self.markets[-1]['description']='different settlement'
        changed,n=self.pick()
        self.assertNotEqual(a['queue_key'],changed['queue_key'])
        self.assertEqual(n,1)

    def test_old_requested_direction_does_not_gain_first_review_status(self):
        a,_=self.pick()
        self.db.put('discovery_quote',a['queue_key'],dict(stage='requested',at=50,run='old'))
        self.assertEqual(self.pick()[1],0)
        self.assertEqual(self.pick(dict(self.row,a='d',b='c'))[1],1)

    def test_revision_alone_survives_later_queue_admission(self):
        a,_=self.pick()
        self.db.put('review_revision','legacy',dict(key=a['queue_key'],previous=None,
                    review=dict(status='rejected',reason='old')))
        self.cfg['discovery_queue_limit']=2
        row,n=self.pick()
        self.assertFalse(row.get('transient'))
        self.assertEqual(n,0)
        self.assertNotIn('review',row)

    def test_reconcile_new_scope_and_preserve_old_review_body(self):
        from polyarb.discovery import check_selection
        from polyarb.util import Blocked
        row,n=self.pick()
        self.assertEqual(n,1)
        reviewed(self.db,row,dict(status='rejected',reason='fixture'))
        saved=self.db.all('review_revision')
        selected,coverage=select([self.row],[],self.markets,self.cfg,self.db)
        self.assertEqual(coverage['prior_outside_queue'],1)
        self.assertEqual(self.db.all('review_revision'),saved)
        check_selection(selected,coverage)
        with self.assertRaises(Blocked):
            check_selection(selected,dict(coverage,new_semantic_pairs_selected=1))
        for override in (dict(review_history='queue'),dict(rule_hash_a='changed'),dict(queue_key='unknown')):
            with self.assertRaises(Blocked):
                check_selection([dict(selected[0],**override)],coverage)

    def test_retained_scan_markers_only_before_selection(self):
        # Relative sequence of the four retained temporary reviews, 26 Dec Taipei.
        # Anonymous version labels. A later receipt cannot classify an earlier review.
        from polyarb.discovery import selection_history
        from polyarb.util import epoch
        rows=[('12:52:07.620931','V1'),('12:53:52.208087','V2'),
              ('12:53:52.208087','V1'),('12:55:36.904544','V2')]
        markers={'V1':'11:24:08.967538','V2':'12:54:26.857243'}
        stamp=lambda t:epoch('2026-12-26T'+t+'+08:00')
        result=[]
        for start,key in rows:
            if stamp(markers[key])<stamp(start):
                self.db.put('discovery_quote',key,dict(stage='requested',at=stamp(markers[key])))
            row=dict(queue_key=key,transient=True)
            counts=selection_history(self.db,[row],{key:dict(last_review=0)})
            result.append(counts['new_semantic_pairs_selected'])
            reviewed(self.db,row,dict(status='needs_review',reason='receipt_fixture'))
        self.assertEqual(result,[0,1,0,0])
