"""Synthetic archive fault injection. No market or model calls."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

import test_workbench
from polyarb.demo import DEMO_NOW
from polyarb.util import Blocked, digest, dumps
from polyarb.workbench import verify_history_row


class ArchivedGates(TestCase):
    def setUp(self):
        self.fx=test_workbench.WorkbenchTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.enterContext(patch('polyarb.certificates.utc',return_value=DEMO_NOW))

    def price(self):
        return json.loads(dumps(self.fx.run_sample()))

    def blocked(self,age=31,watch=None):
        book=self.fx.books['demo-150-no']
        book['raw']['timestamp']=int((self.fx.now-age)*1000)
        book.pop('snapshot_id')
        book['snapshot_id']=digest(book)
        return json.loads(dumps(self.fx.run_sample(watch=watch)))

    def test_proof_of_each_leg_does_not_authorize_a_different_batch(self):
        priced=self.price()
        a,b=priced['markets'].values()
        batch={'market_ids':['100','101'],'pages':a['_clarification_check']['pages']}
        for market in (a,b):
            market['_clarification_batch']=deepcopy(batch)
        self.assertEqual(verify_history_row(priced),priced)
        for change in ('missing','other','split','malformed'):
            with self.subTest(change=change):
                row=deepcopy(priced)
                a,b=row['markets'].values()
                if change=='missing':
                    del b['_clarification_batch']
                elif change=='other':
                    a['_clarification_batch']['market_ids'][1]='500'
                elif change=='split':
                    a['_clarification_batch']['market_ids'][1]='500'
                    b['_clarification_batch']['market_ids'][0]='600'
                else:
                    b['_clarification_batch']['pages'][0]['count']=False
                with self.assertRaises(Blocked):
                    verify_history_row(row)

    def test_per_market_trace_needs_the_actual_pair_and_both_reads(self):
        row=self.price()
        row['metadata_reads']=[dict(stage='market_rules',state='ok',market_ids=['100','101']),
                               dict(stage='clarifications',state='ok',market_ids=['101']),
                               dict(stage='clarifications',state='ok',market_ids=['100'])]
        self.assertEqual(verify_history_row(row),row)
        for change in ('missing','unknown','duplicate','shape','market','failed'):
            with self.subTest(change=change):
                trial=deepcopy(row)
                trace=trial['metadata_reads']
                if change=='missing':
                    trace.pop()
                elif change=='unknown':
                    trace[1]['market_ids']=['500']
                elif change=='duplicate':
                    trace[1]['market_ids']=['100']
                elif change=='shape':
                    trace[1:]=[dict(stage='clarifications',state='ok',market_ids=['100','101'])]
                elif change=='market':
                    trace[0]['market_ids'].reverse()
                    trace[0]['market_ids'][1]='500'
                else:
                    trace[1]['state']='timeout'
                with self.assertRaises(Blocked):
                    verify_history_row(trial)

    def test_replay_failure_reason_clocks_legs_and_certificate(self):
        row=self.blocked(watch=lambda *a,**kw:dict(status='retake_watch_timeout'))
        self.assertEqual(row['reason'],'stale_book')
        self.assertEqual(verify_history_row(row),row)
        for change in ('age','skew','method','reason','first','proof','book','receipt','retake','hash','late'):
            with self.subTest(change=change):
                trial=deepcopy(row)
                if change=='age':trial['timing'][0]['age_seconds']=0
                if change=='skew':trial['exchange_skew_seconds']=0
                if change=='method':trial['records'][1]['method']='stream'
                if change=='reason':trial['reason']='asynchronous_books'
                if change=='first':trial['initial_quote']['records'].reverse()
                if change=='proof':trial['review']['certificate_id']='changed'
                if change=='book':trial['records'].pop()
                if change=='receipt':trial['initial_quote']['decision_epoch']-=1
                if change=='retake':trial['retake']['status']='initial_books_passed'
                if change=='hash':trial['records'][0]['raw']['asks'][0]['size']='100000'
                if change=='late':trial['finished_at']='2000-01-01T00:00:00+00:00'
                with self.assertRaises(Blocked):
                    verify_history_row(trial)

    def test_both_real_gate_directions_and_strict_age_boundary(self):
        row=self.blocked(3)
        self.assertEqual(row['reason'],'asynchronous_books')
        self.assertEqual(verify_history_row(row),row)
        row['reason']='stale_book'
        with self.assertRaises(Blocked):
            verify_history_row(row)
        for age,reason in ((30,'asynchronous_books'),(31,'stale_book')):
            r=self.blocked(age)
            self.assertEqual(r['reason'],reason)
            self.assertEqual(verify_history_row(r),r)

    def test_success_cannot_be_relabelled_as_a_time_failure(self):
        fake=self.price()
        fake.update(status='blocked',reason='stale_book',result=None,requested=None)
        with self.assertRaises(Blocked):
            verify_history_row(fake)

    def test_retake_can_be_blocked_on_the_new_books(self):
        def watch(*args,**kwargs):
            # A real retake returns new objects. Do not mutate the first snapshot.
            self.fx.client.orders=deepcopy(self.fx.books)
            book=self.fx.client.orders['demo-150-no']
            book['raw']['timestamp']=int((self.fx.now-3)*1000)
            book.pop('snapshot_id')
            book['snapshot_id']=digest(book)
            return dict(status='synchronized_signal')
        row=self.blocked(watch=watch)
        self.assertEqual(row['initial_quote']['reason'],'stale_book')
        self.assertEqual(row['reason'],'asynchronous_books')
        self.assertEqual(verify_history_row(row),row)
        row['initial_quote']['reason']='asynchronous_books'
        with self.assertRaises(Blocked):
            verify_history_row(row)

    def test_replay_is_derived_on_read_and_never_becomes_a_price(self):
        history=self.fx.history
        row=self.blocked()
        row.pop('metadata_reads',None)
        row['archive_replay']={'state':'price'}
        history.save(row)
        report=history.read(row['id'],include_replay=True)['archive_replay']
        self.assertEqual(report['state'],'timing_failure')
        self.assertEqual(report['first_gate'],'stale_book')
        self.assertTrue(report['exchange_block'])
        self.assertFalse(report['receipt_block'])
        self.assertTrue(report['legs'][0]['old_at_send'])
        self.assertEqual(report['metadata_scope'],'unrecorded')
        with self.assertRaisesRegex(Blocked,'no_archived_price'):
            history.reprice(row['id'],'12')
        self.assertEqual(history.read(row['id']),row)
        row['reason']='unclassified'
        self.assertIsNone(verify_history_row(row,include_replay=True)['archive_replay'])
