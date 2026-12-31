"""Frozen Workbench evidence. These fixtures never request public data."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
import json
import sqlite3

import test_workbench
from polyarb.demo import DEMO_NOW
from polyarb.util import Blocked, digest, dumps
from polyarb.workbench import verify_history_row


class RepriceTests(TestCase):
    def setUp(self):
        self.fx = test_workbench.WorkbenchTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.enterContext(patch('polyarb.certificates.utc', return_value=DEMO_NOW))
        for book in self.fx.books.values():
            book.pop('snapshot_id')
            book['snapshot_id'] = digest(book)
        self.history = self.fx.history
        self.row = json.loads(dumps(self.fx.run_sample()))

    def assertMismatch(self, row):
        with self.assertRaisesRegex(Blocked, 'workbench_price_history_mismatch'):
            verify_history_row(row)

    def test_curve_and_fills_are_recomputed_not_trusted(self):
        self.assertEqual(verify_history_row(deepcopy(self.row)), self.row)
        for path in (
            ('result','best','net_floor'), ('result','best','a','fees'),
            ('result','rows',0,'conditional_payout_floor'), ('requested','a','fills',0,'price'),
            ('requested','spend'), ('result','grid','feasible_max'), ('timing',0,'age_seconds'),
            ('result','best','snapshot_b'), ('review','certificate_id'), ('decision_epoch',),
            ('markets','100','description'), ('status',), ('exchange_skew_seconds',),
        ):
            with self.subTest(path=path):
                row = deepcopy(self.row)
                target = row
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = '999999'
                self.assertMismatch(row)

    def test_absent_swapped_and_rehashed_inputs_cannot_support_decision(self):
        for change in ('remove', 'swap', 'price', 'proof', 'decision', 'method', 'digest', 'extra', 'id'):
            row = deepcopy(self.row)
            if change == 'remove':
                row['records'].pop()
            elif change == 'swap':
                row['records'].reverse()
            elif change == 'price':
                book = row['records'][0]
                book['raw']['asks'][0]['size'] = '0.01'
                book.pop('snapshot_id')
                book['snapshot_id'] = digest(book)
            elif change == 'proof':
                row['review']['status'] = 'needs_review'
            elif change == 'decision':
                row['result'] = None
            elif change == 'method':
                row['records'][0]['method'] = 'other'
            elif change == 'digest':
                row['records'][0]['raw']['bids'] = [{'price':'0.01','size':'999999'}]
            elif change == 'extra':
                row['records'].append(row['records'][0])
            else:
                row['markets']['100']['id'] = '101'
            with self.subTest(change=change):
                self.assertMismatch(row)

    def test_failed_quantity_stays_a_failure_when_a_different_size_prices(self):
        row = json.loads(dumps(self.fx.run_sample(quantity='1')))
        self.assertEqual(row['quantity_error'], 'below_minimum_shares')
        self.history.save(row)
        self.assertEqual(self.history.read(row['id']), row)
        row['quantity_error'] = 'over_budget'
        self.assertMismatch(row)

    def test_read_only_alternative_uses_same_books_config_and_time(self):
        self.history.save(self.row)
        before = self.history.path.read_bytes()
        with patch('polyarb.workbench.public_client', side_effect=AssertionError('network')):
            calc = self.history.reprice(self.row['id'], '20')
            self.assertEqual(calc['quote'], self.row['requested'])
            self.assertEqual(calc['id'], self.row['id'])
            self.assertEqual(calc['decided_at'], self.row['decided_at'])
            self.assertEqual(calc['basis'], 'archived_sell_books')
            self.assertFalse(calc['quote']['execution_ready'])
            resized = self.history.reprice(self.row['id'], '20.01')
            self.assertEqual(resized['quote']['quantity'], '20.01')
            self.assertNotEqual(calc['quote']['spend'], resized['quote']['spend'])
            self.assertEqual(self.history.reprice(self.row['id'], '1')['reason'], 'below_minimum_shares')
            for q in ('0', '0.001', '100000', '-10', 'NaN', ''):
                with self.assertRaisesRegex(Blocked, 'invalid_workbench_quantity'):
                    self.history.reprice(self.row['id'], q)
        self.assertEqual(before, self.history.path.read_bytes())

    def test_unknown_and_rules_only_never_reprice(self):
        for row in (self.fx.run_sample(rules_only=True), self.fx.run_sample('101','100')):
            self.history.save(row)
            with self.assertRaisesRegex(Blocked, 'no_archived_price'):
                self.history.reprice(row['id'], '20')

    def test_misbound_summary_or_record_id_is_refused(self):
        self.history.save(self.row)
        with sqlite3.connect(self.history.path) as db:
            db.execute('UPDATE samples SET summary=?', (dumps({'status':'blocked'}),))
        with self.assertRaisesRegex(Blocked, 'workbench_history_identity_mismatch'):
            self.history.read(self.row['id'])
        other = dict(self.row, id='e'*32)
        from polyarb.workbench import history_summary
        with sqlite3.connect(self.history.path) as db:
            db.execute('UPDATE samples SET body=?,summary=?', (dumps(other), dumps(history_summary(other))))
        with self.assertRaisesRegex(Blocked, 'workbench_history_identity_mismatch'):
            self.history.read(self.row['id'])

    def test_successful_retake_requires_a_real_rejected_first_snapshot(self):
        valid = deepcopy(self.fx.books)
        bad = self.fx.books['demo-150-no']
        bad['raw']['timestamp'] = int((self.fx.now-31)*1000)
        bad.pop('snapshot_id')
        bad['snapshot_id'] = digest(bad)
        def watch(*args, **kwargs):
            self.fx.client.orders = valid
            return {'status':'synchronized_signal'}
        row = json.loads(dumps(self.fx.run_sample(watch=watch)))
        self.assertEqual(row['initial_quote']['reason'], 'stale_book')
        self.assertEqual(verify_history_row(row), row)
        row['initial_quote']['reason'] = 'asynchronous_books'
        self.assertMismatch(row)
        del row['initial_quote']
        self.assertMismatch(row)

    def test_enumeration_checks_boundaries_and_optimum(self):
        from scripts.check_workbench_grid import enumerate_grid
        row = deepcopy(self.row)
        row['config']['max_shares'] = '100'
        checks = enumerate_grid(row)
        self.assertEqual(checks['steps'],sum(checks['outcomes'].values()))
        self.assertEqual(checks['outcomes']['priced'],row['result']['grid']['feasible_count'])
        row['result']['best']['net_floor'] = '99999'
        with self.assertRaisesRegex(ValueError, 'disagree'):
            enumerate_grid(row)

    def test_price_filter_finds_older_study_without_conflating_pending_rules(self):
        self.history.save(self.row)
        for index in range(22):
            self.history.save(dict(id=f'{index:032x}',a='100',b='101',status='blocked',
                                   reason='no_current_independent_proof',finished_at='2026-12-27T00:00:00Z'))
        self.assertEqual(self.history.browse()['total'],23)
        priced=self.history.browse('100',priced_only=True)
        self.assertEqual(priced['total'],1)
        self.assertEqual(priced['rows'][0]['id'],self.row['id'])
        self.assertEqual(priced['rows'][0]['title_a'], self.fx.a['question'])
        self.assertEqual(self.history.browse('555',priced_only=True)['total'],0)
