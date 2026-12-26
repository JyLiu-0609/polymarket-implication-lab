"""Offline developer challenges can never produce a market or pricing admission."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.review_queue_cases import (ANNOTATIONS, bind, read_cases, shared_subject_cue,
                                        write_preview)
from polyarb.market_catalog import FILE, connection
from polyarb.markets import rule_hash
from polyarb.research_explorer import nominations


class QueueChallenges(unittest.TestCase):
    def fixture(self):
        rules = 'This market will resolve to "Yes" if the listed team wins.'
        a, b = [dict(id=str(i), question='Will '+name+' win?', description=rules,
                     groupItemTitle=name, events=[dict(id='9')], _fetched_at='2026-12-25T22:11:00Z')
                for i, name in [(10, 'Red'), (20, 'Blue')]]
        return ([dict(a='10', b='20', retrieval='same_rule_text')], {'10':a, '20':b},
                dict(observed_at='2026-12-25T22:12:00Z', cases=[
                     dict(pair=['10','20'], versions=[rule_hash(a),rule_hash(b)],
                          kind='different_subject', sector='sports', finding='two teams',
                          scenario='Red wins and Blue loses.', open_question='Corrections?')]))

    def test_changed_subject_not_just_different_strikes(self):
        _,m,_=self.fixture()
        self.assertTrue(shared_subject_cue(m['10'],m['20']))
        for market in m.values():
            market['description']='If price reaches the listed amount, then Yes.'
        self.assertFalse(shared_subject_cue(m['10'],m['20']))
        m['10']['description']='If the listed player wins'
        self.assertFalse(shared_subject_cue(m['10'],m['20']))

    def test_excludes_omissions_and_unbound_cases(self):
        rows,m,notes=self.fixture()
        for field,value in [('pair',['20','10']),('versions',['x','y']),('scenario','')]:
            other=deepcopy(notes)
            other['cases'][0][field]=value
            with self.assertRaises(ValueError):
                bind(rows,m,1,other)
        with self.assertRaises(ValueError):
            bind(rows*2,m,1,notes)
        with self.assertRaises(ValueError):
            bind(rows,m,1,dict(notes, cases=[]))
        m['20']['fallbackResolutionType']='equal_split'
        with self.assertRaises(ValueError):
            bind(rows,m,1,notes)

    def test_unreviewed_roundtrip_and_no_overwrite(self):
        rows,m,notes=self.fixture()
        items=bind(rows,m,1,notes)
        with TemporaryDirectory() as tmp:
            preview=Path(tmp)/'test'
            write_preview(preview,items,1)
            with connection(preview/FILE,readonly=True) as db:
                key=nominations(db,search='10')['rows'][0]['id']
                detail=nominations(db,key=key)
            self.assertEqual(detail['status'],'unreviewed')
            self.assertIsNone(detail['last_request'])
            self.assertEqual(detail['developer_triage']['witnesses'][0]['paired_payout'],0)
            with self.assertRaises(FileExistsError):
                write_preview(preview,items,1)

    def test_scope_applies_before_paging_and_to_detail(self):
        from polyarb.util import Blocked
        rows,m,notes=self.fixture()
        items=bind(rows,m,1,notes)
        with TemporaryDirectory() as tmp:
            preview=Path(tmp)/'mixed'
            write_preview(preview,items,1)
            other=deepcopy(items[0])
            other['candidate'].pop('topic_source')
            with connection(preview/FILE) as db:
                for i in range(21):
                    db.execute('INSERT INTO nominations VALUES(?,?,?,?,?)',
                               (str(i),'other','unreviewed',2,json.dumps(other)))
                self.assertEqual(nominations(db)['total'],22)
                result=nominations(db,challenges=True)
                self.assertEqual((result['total'],result['categories']),(1,['sports']))
                self.assertEqual(nominations(db,search='Red',challenges=True)['total'],1)
                self.assertEqual(nominations(db,category='other',challenges=True)['total'],0)
                self.assertEqual(nominations(db,status='proven',challenges=True)['total'],0)
                key=result['rows'][0]['id']
                self.assertEqual(nominations(db,key=key,challenges=True)['challenge'],'different_subject')
                with self.assertRaises(Blocked):
                    nominations(db,key='1',challenges=True)

    def test_unresolved_never_invents_witness(self):
        rows,m,notes=self.fixture()
        notes['cases'][0].update(kind='conditional_lead',scenario='')
        item=bind(rows,m,1,notes)[0]
        self.assertEqual(item['review']['developer_triage']['witnesses'],[])
        self.assertEqual(item['review']['status'],'unreviewed')

    def test_published_cases_are_bound(self):
        raw=json.loads(ANNOTATIONS.read_text())
        self.assertEqual(len(read_cases(raw)['cases']),35)
        raw['cases'][0]['pair'].reverse()
        with self.assertRaises(ValueError):
            read_cases(raw)
