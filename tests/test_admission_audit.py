"""Synthetic boundaries only. No process, live data, or model calls."""
import json
import sqlite3
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from polyarb.admission import replay, search
from polyarb.markets import rule_hash
from polyarb.util import Blocked, digest, utc


def sample():
    a = dict(id='1', question='Will the Hawks make the 2027 NBA Playoffs?',
             description='This market will resolve to "Yes" if the listed team clinches a spot in the '
                         '2027 NBA Playoffs per the rules of the NBA. Otherwise, the associated market will resolve to "No".',
             resolutionSource='NBA', events=[dict(id='30')], conditionId='c1',
             endDate=utc(500), _fetched_at=utc(60), negRisk=False, active=True,
             acceptingOrders=True, closed=False, outcomes=['Yes','No'], clobTokenIds=['a','b'], liquidityNum=200)
    b = dict(a,id='2',conditionId='c2',clobTokenIds=['c','d'])
    key = digest(['1','2',rule_hash(a),rule_hash(b)])
    cfg = dict(discovery_queue_limit=1,background=True,catalog_ttl_seconds=40,
               min_liquidity=100,min_volume_24h=0,topics=[])
    return dict(eligible=[a,b],now=100,queue=[key],past=[],prior=[],config=cfg)


class Audit(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row

    def run_samples(self,*samples):
        return replay(self.db,[(s,digest(s)) for s in samples])

    def test_deferred_positive_reverse_history_and_filtering(self):
        s = sample()
        s['past']=[['1','2']]
        self.run_samples(s)
        self.assertEqual(search(self.db)['total'],2)
        result=search(self.db,stage='deferred',search='Hawks',status='proven')
        record,=result['rows']
        detail=search(self.db,key=record['id'])
        self.assertTrue(detail['prior_pair'])
        self.assertEqual([detail[x]['id'] for x in 'ab'],['2','1'])
        self.assertEqual(detail['review']['status'],'proven')
        self.assertEqual(search(self.db,search='%')['total'],0)
        self.assertEqual(search(self.db,stage='fresh')['total'],0)
        with self.assertRaises(Blocked):
            search(self.db,stage='anything')

    def test_transient_is_admissible_not_stored_and_revisions_are_new(self):
        s=sample()
        s['eligible'][0]['question']='Revised title'
        with patch('polyarb.admission.retrieve',return_value=([
                dict(a='1',b='2',priority=0,retrieval='template'),
                dict(a='2',b='1',priority=4,retrieval='shared_event')],[])):
            self.run_samples(s)
        self.assertEqual(search(self.db,stage='queued')['total'],0)
        self.assertEqual(search(self.db,stage='transient')['total'],1)
        self.assertEqual(search(self.db,stage='deferred',status='needs_review')['total'],1)

    def test_proof_freshness_and_changed_artifact(self):
        s=sample()
        self.run_samples(s)
        self.assertEqual(search(self.db,stage='fresh')['total'],2)
        key=search(self.db)['rows'][0]['id']
        self.db.execute("UPDATE directions SET status='rejected'")
        with self.assertRaises(Blocked):
            search(self.db,key=key)

    def test_cross_event_focus_deduplicates_snapshots_and_prior_member(self):
        def changed():
            s=sample()
            a,b=s['eligible']
            a.update(question='Will port traffic reach 20?',resolutionSource='https://example.test/',
                     description='This market resolves to "Yes" if transit calls through the port reach 20 in June.')
            b.update(question='Will average port traffic reach 25?',resolutionSource=a['resolutionSource'],
                     description='This market resolves to "Yes" if transit calls through the port average 25 in May.',
                     events=[dict(id='31')])
            return s
        first=changed()
        first['prior']=['events:31,48']
        second=changed()
        second['now']=101
        for m in second['eligible']:m['_fetched_at']=utc(61)
        third=dict(second,now=102,eligible=[dict(m,_fetched_at=utc(62)) for m in second['eligible']])
        self.run_samples(first,second,third)
        self.assertEqual(search(self.db,stage='deferred')['total'],6)
        row,=search(self.db,stage='focus')['rows']
        self.assertEqual(search(self.db,key=row['id'])['last_review'],utc(101))

    def test_roster_does_not_become_a_prior_price(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'H4'
            path.mkdir()
            data=dict(mode='LIVE_PUBLIC_DATA',started=utc(70),ended=utc(90),pairs=[['42','43']])
            (path/'summary.json').write_text(json.dumps(data))
            markets={mid:dict(id=mid,events=[dict(id='30')]) for mid in data['pairs'][0]}
            (path/'metadata.ndjson').write_text(json.dumps(dict(received_at=utc(80),markets=markets)))
            s=sample()
            result=replay(self.db,[(s,digest(s))], previous=[path])
            self.assertEqual(result['previous_overlap'],2)
            self.assertEqual(result['fresh_proven'],2)
            row=search(self.db,stage='fresh')['rows'][0]
            detail=search(self.db,key=row['id'])
            self.assertEqual(detail['previous'],['H4'])
            self.assertFalse(detail['prior_pair'])
            from polyarb.admission import earlier_events
            for when in (75,90):
                with self.assertRaises(Blocked):
                    earlier_events([path],when)
            with self.assertRaises(Blocked):
                self.run_samples(s)

    def test_exact_leg_artifacts_and_reading_order(self):
        from polyarb.admission import reading
        self.assertIsNone(reading('0'*64))
        self.run_samples(sample())
        key=search(self.db)['rows'][0]['id']
        self.db.execute("UPDATE legs SET body=json_set(body,'$.missingDataPolicy','change')")
        with self.assertRaises(Blocked):
            search(self.db,key=key)

    def test_input_binding_retention_and_saturation(self):
        for s in (dict(sample(),queue=[]),dict(sample(),queue=['x']),
                  dict(sample(),now=101),dict(sample(),now=59),
                  dict(sample(),past=[['1']]),dict(sample(),prior=None)):
            with self.subTest(s=s),self.assertRaises(Blocked):
                self.run_samples(s)
        with self.assertRaises(Blocked):
            replay(self.db,[(sample(),'0'*64)])
        with self.assertRaises(Blocked):
            self.run_samples(sample(),sample())
        with self.assertRaises(Blocked):
            search(self.db)
