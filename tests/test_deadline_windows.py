"""Catalog pair review is evidence triage, never pricing admission."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from polyarb.market_catalog import connection,save
from polyarb.util import load_config,epoch
from test_market_catalog import market


class DeadlineWindows(unittest.TestCase):
    def setUp(self):
        self.a,self.b=market(100),market(101)
        for m,label,end,created in [(self.a,'January 31, 2027','2027-02-01T04:59:00Z','2026-12-11T12:00:00.102Z'),
                                    (self.b,'June 30, 2027','2027-07-01T03:59:00Z','2026-12-11T12:00:00.502Z')]:
            m.update(groupItemTitle=label,question=f'Will the act become law by {label}?',
                     description='This market resolves Yes if X occurs by the specified date, 11:59 PM ET.',
                     endDate=end,createdAt=created,events=[{'id':'200','title':'Law?'}],
                     fallbackResolutionType='equal_split',resolutionMechanism='oracle')

    def review(self,a=None,b=None):
        from polyarb.deadline_windows import screen
        return screen(a or self.a,b or self.b)

    def test_calendar_and_reverse_counterexample(self):
        row=self.review(self.b,self.a)
        self.assertEqual((row['a'],row['b']),('100','101'))
        self.assertEqual(row['state'],'read_terms')
        self.assertEqual(row['reverse_counterexample_payout'],0)
        self.assertFalse(row['admission'])
        self.assertIsNone(row['priceable'])

    def test_creation_relative_gap_is_unknown_not_rejected(self):
        for m in self.a,self.b:
            m['description']='Event between market creation and the specified date, 11:59 PM ET.'
        r=self.review()
        self.assertEqual(r['state'],'history_needed')
        self.assertEqual(r['gap'],[self.a['createdAt'],self.b['createdAt']])
        self.a['createdAt']='2026-12-12T00:00:00Z'
        self.assertEqual(self.review()['state'],'nested_time_only')
        del self.a['createdAt']
        self.assertEqual(self.review()['state'],'unknown_start')

    def test_substitutions_scope_and_exceptions_never_create_a_proof(self):
        for key,value,reason in [('endDate','2027-07-01T04:59:00Z','date_mismatch'),
                                 ('question','Another law by June 30, 2027?','different_subject'),
                                 ('fallbackResolutionType','none','policy_mismatch'),
                                 ('resolutionSource','different','policy_mismatch'),
                                 ('voidPolicy','void','policy_mismatch'),
                                 ('description','different','different_body'),
                                 ('events',[dict(id='2')],'different_event'),
                                 ('groupItemTitle','June 31, 2027','date_mismatch')]:
            with self.subTest(key=key):
                item=self.review(self.a,dict(self.b,**{key:value}))
                self.assertEqual(item['state'],reason)
                self.assertIsNone(item['reverse_counterexample_payout'])
                self.assertFalse(item['admission'])

    def test_common_reference_to_creation_is_not_a_window(self):
        for m in (self.a,self.b):m['description']+=' Territory as of market creation.'
        self.assertEqual(self.review()['state'],'read_terms')
        self.assertIsNone(self.review()['gap'])

    def test_same_deadline_and_missing_clock(self):
        b=dict(self.a,id='201')
        self.assertEqual(self.review(self.a,b)['state'],'date_mismatch')
        self.b.pop('endDate')
        self.assertEqual(self.review()['state'],'date_mismatch')

    def test_multiple_variants_one_event_and_distinct_directions(self):
        from polyarb.deadline_windows import scan
        now=epoch('2026-12-23T00:00:00Z')
        c=deepcopy(self.b)
        c.update(id='102',groupItemTitle='July 31, 2027',endDate='2027-08-01T03:59:00Z',
                 question='Will the act become law by July 31, 2027?')
        with TemporaryDirectory() as d,connection(Path(d)/'x') as db:
            self.assertEqual(scan(db)['rows'],[])
            save(db,[self.a,self.b,c,dict(self.a,id='107',negRisk=True)],load_config(),now,now,'test')
            data=scan(db)
            self.assertEqual((data['eligible'],data['events'],len(data['rows'])),(3,1,3))
            self.assertEqual(len({(r['a'],r['b']) for r in data['rows']}),3)
            self.assertEqual(len(data['markets']),3)
            self.assertTrue(all(r['admission'] is False for r in data['rows']))

    def test_do_not_extend_a_historical_gap_past_early_expiry(self):
        for m in (self.a,self.b):
            m['description']='Event between market creation and the specified date, 11:59 PM ET.'
        self.b['createdAt']='2027-03-01T11:00:00Z'
        self.assertEqual(self.review()['gap'][1],self.a['endDate'])

    def test_same_missing_resolver_is_not_a_match(self):
        for m in (self.a,self.b):
            del m['fallbackResolutionType']
        self.assertEqual(self.review()['state'],'unknown_policy')

    def test_queue_compaction_has_a_budget_and_does_not_drop_directions(self):
        from polyarb.deadline_windows import allocate
        rows=[{'a':a,'b':b,'event':str(event),'state':'read_terms'}
              for a,b,event in [('a','b',1),('a','c',1),('d','e',2),('f','g',3)]]
        ranked=[dict(a=x,b=y) for x,y in [('b','a'),('a','b'),('a','c'),('d','e'),('f','g')]]
        result=allocate(rows,ranked,3)
        self.assertEqual(result['ordinary'],[0,1,2])
        self.assertEqual(result['event_first'],[0,2,3])
        self.assertEqual(result['waiting'],[1])
        self.assertEqual(result['retrieved'],4)

    def test_missing_timezone_and_missing_year_are_not_imputed(self):
        self.a['endDate']='2027-02-01T04:59:00'
        self.assertEqual(self.review()['state'],'date_mismatch')
        self.a.update(endDate='2027-02-01T04:59:00Z',groupItemTitle='January 31')
        self.assertEqual(self.review()['state'],'date_mismatch')

    def test_non_utc_creation_offsets_compared_as_instants(self):
        for m in (self.a,self.b):
            m['description']='Event between market creation and the specified date, 11:59 PM ET.'
        self.a['createdAt']='2026-12-11T13:00:00.102+01:00'
        self.assertEqual(self.review()['state'],'history_needed')

    def test_rule_not_recognized_when_only_time_of_day_matches(self):
        for m in (self.a,self.b):
            m['description']='Only the closing value at 11:59 PM ET on the last day counts.'
        self.assertEqual(self.review()['state'],'different_body')
