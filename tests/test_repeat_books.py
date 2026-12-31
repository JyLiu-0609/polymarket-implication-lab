"""Independent saved visits must remain separate outcomes, including rejected ones."""
from copy import deepcopy
import sqlite3
from unittest import TestCase
from unittest.mock import patch

from polyarb.util import Blocked, digest, dumps, utc
import test_workbench


class RepeatBooks(TestCase):
    def setUp(self):
        self.case=test_workbench.WorkbenchTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.history=self.case.history
        self.initial=self.case.now

    def visit(self,offset,ages=(0,0),*,edit=None,quantity='20',rules_only=False,reverse=False):
        c=self.case
        c.now=self.initial+offset
        for market in (c.a,c.b):
            market['_fetched_at']=utc(c.now)
        for key,age in zip(('demo-150-no','demo-100-yes'),ages):
            b=c.books[key]
            b.update(sent_at=c.now,received_at=c.now)
            b['raw']['timestamp']=str(round((c.now-age)*1000))
            if edit:edit(key,b)
            b.pop('snapshot_id')
            b['snapshot_id']=digest(b)
        with patch('polyarb.certificates.utc',return_value=utc(c.now)):
            row=c.run_sample(*(('101','100') if reverse else ('100','101')),quantity=quantity,rules_only=rules_only)
        self.history.save(row)
        return deepcopy(row)

    def read(self):
        from polyarb.repeat_books import history
        return history(self.history)

    def test_lag_switches_without_ask_change_and_recovers(self):
        left=self.visit(0,(40,0))
        right=self.visit(47,(0,4))
        last=self.visit(95,(2,0))
        result=self.read()
        self.assertEqual(result['comparable'],2)
        by_id={r['after']['id']:r for r in result['links']}
        first=by_id[right['id']]
        self.assertEqual(first['before']['id'],left['id'])
        self.assertEqual(first['before']['lag'],'a')
        self.assertEqual(first['after']['lag'],'b')
        self.assertEqual(first['after']['gate'],'asynchronous_books')
        self.assertTrue(all(v['same_asks'] and v['advance']>0 for v in first['legs']))
        self.assertIsNone(by_id[last['id']]['after']['lag'])
        self.assertTrue(by_id[last['id']]['after']['priced'])
        self.assertFalse(by_id[last['id']]['before']['priced'])

    def test_same_timestamp_and_depth_change_do_not_imply_tradability(self):
        self.visit(0,(31,0))
        def update(k,r):
            if k.endswith('no'):
                r['raw']['asks'][0]['size']='75'
        self.visit(10,(41,0),edit=update)
        link=self.read()['links'][0]
        self.assertEqual(link['legs'][0]['advance'],0)
        self.assertFalse(link['legs'][0]['same_asks'])
        self.assertFalse(link['after']['priced'])

    def test_never_cross_missing_proof_wrong_direction_or_different_size(self):
        self.visit(0)
        self.visit(1,rules_only=True)
        self.visit(4,reverse=True)
        self.visit(6,quantity='12')
        self.visit(12)
        d=self.read()
        self.assertEqual(d['comparable'],0)
        self.assertEqual(d['skipped'],{'quantity_changed':2})
        self.assertEqual(d['rule_only'],1)

    def test_overlapping_and_regressing_clocks_not_credited(self):
        self.visit(0)
        self.visit(0)
        self.visit(10,(15,0))
        d=self.read()
        self.assertEqual(d['skipped']['overlap'],1)
        self.assertEqual(d['skipped']['exchange_regression'],1)
        self.assertEqual(d['comparable'],0)

    def test_rule_and_policy_changes_are_not_spliced(self):
        self.visit(0)
        self.case.cfg['max_book_skew_seconds']=3
        self.visit(5)
        self.case.a['additionalContext']=None
        self.case.a['groupItemTitle']='different'
        self.visit(10)
        d=self.read()
        self.assertEqual(d['skipped'],{'policy_changed':1,'rules_changed':1})

    def test_rejected_tamper_and_no_fallback_to_an_older_success(self):
        self.visit(0)
        row=self.visit(12)
        self.visit(24)
        row['records'][0]['raw']['asks'][0]['size']='999'
        with sqlite3.connect(self.history.path) as db:
            db.execute('UPDATE samples SET body=? WHERE id=?',(dumps(row),row['id']))
        with self.assertRaises(Blocked):self.read()

    def test_unavailable_data_and_empty_history(self):
        self.assertEqual(self.read()['records'],0)
        self.visit(0)
        self.case.client.orders={}
        self.visit(7)
        self.case.client.orders=self.case.books
        self.visit(16)
        d=self.read()
        self.assertEqual(d['skipped'],{'no_verified_book':2})
        self.assertEqual(d['comparable'],0)

    def test_original_size_failure_is_not_a_recovery_at_that_size(self):
        self.visit(0,(40,0),quantity='1')
        row=self.visit(44,quantity='1')
        after=self.read()['links'][0]['after']
        self.assertTrue(after['priced'])
        self.assertFalse(after['requested_priced'])
        self.assertTrue(row['quantity_error'])
        self.assertEqual(after['size_error'],row['quantity_error'])
        self.assertIsNone(after['net_floor'])

    def test_same_timestamp_is_insufficient_to_establish_batch(self):
        self.visit(0)
        self.visit(18,edit=lambda k,r:r.update(method='GET /book'))
        self.assertEqual(self.read()['skipped'],{'not_same_batch':1})

    def test_changing_fees_precludes_comparison(self):
        self.visit(0)
        self.case.a.update(feesEnabled=True,feeSchedule={'exponent':1,'takerOnly':True,'rate':'0.047'})
        self.visit(16)
        self.assertEqual(self.read()['skipped'],{'policy_changed':1})

    def test_unrecorded_bids_not_counted_as_unchanged(self):
        self.visit(0,edit=lambda k,r:r['raw'].pop('bids',None))
        self.visit(20)
        link=self.read()['links'][0]
        self.assertTrue(all(leg['same_bids'] is None for leg in link['legs']))
        self.assertIsNotNone(link['after']['net_floor'])

    def test_original_link_binds_the_whole_decision(self):
        from polyarb.repeat_books import original
        self.visit(0)
        row=self.visit(14)
        ref=self.read()['links'][0]['after']
        saved=original(self.history,ref['id'],ref['revision'])
        self.assertEqual(saved['archive_replay']['state'],'price')
        row['code_id']='another frozen version'
        with sqlite3.connect(self.history.path) as db:
            db.execute('UPDATE samples SET body=? WHERE id=?',(dumps(row),row['id']))
        with self.assertRaisesRegex(Blocked,'identity_mismatch'):
            original(self.history,ref['id'],ref['revision'])
