import unittest
from types import SimpleNamespace

from polyarb.util import Blocked, dec
from scripts.receipt_diagnostic import join, ranks, size, positional_errors


class ReceiptDiagnostic(unittest.TestCase):
    def test_permuted_and_repeated_across_slots(self):
        a = [(1, 'a', 9), (1, 'b', 5), (2, 'a', 6)]
        b = [(1, 'b', 'stale'), (1, 'a', 'priced'), (2, 'a', 'unknown')]
        pairs, mismatches = join(a, b)
        self.assertEqual(mismatches, 2)
        self.assertEqual(pairs, [(9, 'priced'), (5, 'stale'), (6, 'unknown')])

    def test_duplicate_missing_extra_and_unknown_keys_fail_closed(self):
        a = [(0, 'a', 3), (1, 'a', 7)]
        for bad in (a[:1], a+a[:1], a+[(3, 'a', 6)]):
            for left, right in ((bad, a), (a, bad)):
                with self.assertRaises(Blocked):
                    join(left, right)
        for bad in ([], a+a[:1], [(0, None, 5)], [(None, 'a', 3)], [(0, '', 4)], [(True, 'a', 7)]):
            with self.assertRaises(Blocked):
                join(bad, bad)

    def test_positional_flag_counts_are_not_identity_checks(self):
        published = dict(audited=[[dict(priced=v) for v in (True, False, True, True)]],
                         observations=[dict(rest=dict(priced=v)) for v in (False, True, True, True)])
        self.assertEqual(positional_errors(published), 2)
        published['observations'].pop()
        with self.assertRaises(ValueError):
            positional_errors(published)

    def test_rank_uses_only_known_prior_values_with_stable_ties(self):
        self.assertEqual(ranks([2, 7, None, 7, 4, 2]), ['top4', 'top4', 'unknown', 'top4', 'top4', 'other'])
        self.assertEqual(ranks([None, None]), ['unknown', 'unknown'])

    def test_size_cause_is_distinct_from_exposure(self):
        cfg = dict(quantity_step='0.01', max_unhedged_shares=20, max_shares=1000,
                   fixed_cost='0.02', buffer_per_pair='0.005', budget_per_trade=100)
        def book(p, q):
            return SimpleNamespace(asks=[(dec(p), dec(q))], minimum_cash=dec(5), minimum_shares=dec(5))
        def outcome(a, b):
            return size([a, b], [dict(feesEnabled=False)]*2, cfg)
        self.assertEqual(outcome(book('.20', 30), book('.70', 30)), ('feasible', dec(25), True))
        self.assertEqual(outcome(book('.20', 30), book('.70', 24.999)), ('common_depth', dec(25), True))
        self.assertEqual(outcome(book('.05', 100), book('.95', 100)), ('budget', dec(100), True))
        self.assertEqual(outcome(book('.05', 90), book('.95', 100)), ('cash_minimum_unreachable', None, None))
        self.assertEqual(outcome(book('.25', 20), book('.70', 20)), ('feasible', dec(20), False))
        books = [book('.05', 100), book('.94', 100)]
        self.assertEqual(outcome(*books), ('feasible', dec(100), True))
        market = dict(feesEnabled=True, feeSchedule=dict(exponent=1, takerOnly=True, rate='.1'))
        self.assertEqual(size(books, [market]*2, cfg), ('budget', dec(100), True))
