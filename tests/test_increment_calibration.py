import unittest


class IncrementCalibration(unittest.TestCase):
    def test_frozen_synthetic_budget_and_reproducibility(self):
        from scripts.calibrate_increment import run
        report = run()
        self.assertEqual(report, run())
        self.assertEqual(report['source'], 'synthetic_fixed_nominations')
        self.assertEqual(report['model_calls'], 0)
        self.assertIsNone(report['real_increment'])
        for arm in ('control', 'fixed'):
            self.assertEqual(report[arm]['nominations'], 9)
            self.assertEqual(report[arm]['reviewed'], 9)
            self.assertEqual(report[arm]['pricing_attempts'], 2)
            self.assertEqual(len(report[arm]['rows']), 9)

    def test_full_control_and_reverse_hits_exclude_increment(self):
        from scripts.calibrate_increment import run
        report = run()
        rows = {tuple(r['direction']): r for r in report['fixed']['rows']}
        for pair, hit, truncated in [((160, 100), 'direct', False), ((150, 100), 'reverse', False),
                                     ((170, 100), 'direct', True), ((171, 100), 'reverse', True)]:
            self.assertEqual(rows[pair]['full_hit'], hit)
            self.assertEqual(rows[pair]['budget_only_omission'], truncated)
            self.assertFalse(rows[pair]['incremental_proof'])
        self.assertEqual(report['not_co_visible'], [[184, 100]])
        self.assertNotIn((184, 100), rows)

    def test_truth_unknown_late_and_counterexample(self):
        from scripts.calibrate_increment import run
        rows = {tuple(r['direction']): r for r in run()['fixed']['rows']}
        self.assertEqual(rows[100, 180]['counterexample'], 100)
        self.assertEqual(rows[100, 180]['review'], 'rejected')
        self.assertEqual(rows[182, 100]['review'], 'unknown')
        self.assertEqual(rows[183, 100]['review'], 'late')
        for pair in [(100, 180), (182, 100), (183, 100)]:
            self.assertFalse(rows[pair]['incremental_proof'])
            self.assertIsNone(rows[pair]['quote'])

    def test_real_price_gate_on_synthetic_evidence(self):
        from scripts.calibrate_increment import run
        report = run()
        rows = {tuple(r['direction']): r for r in report['fixed']['rows']}
        self.assertEqual(rows[180, 100]['quote'], 'positive_conditional_quote')
        self.assertEqual(rows[181, 100]['quote'], 'stale_book')
        self.assertIsNone(rows[160, 100]['quote'])
        self.assertEqual(report['fixed']['incremental_directions'], 2)
        self.assertEqual(report['fixed']['incremental_families'], 1)
        self.assertEqual(report['fixed']['incremental_priceable'], 1)
        self.assertEqual(report['fixed']['incremental_priceable_rate'], .5)
        self.assertEqual(report['fixed']['incremental_positive'], 1)
        self.assertEqual(report['fixed']['families_absent_from_full'], 0)
        self.assertEqual(report['fixed']['eligible_directions'], 5)
        self.assertIsNone(report['control']['incremental_priceable_rate'])

    def test_held_out_family_never_reviewed_or_priced(self):
        from unittest.mock import patch
        from scripts.calibrate_increment import run, FAMILY
        with patch('scripts.calibrate_increment.deterministic_review') as review:
            with self.assertRaises(ValueError):
                run(held_out={FAMILY})
            review.assert_not_called()

    def test_nonvisible_duplicate_and_false_proof_fail_closed(self):
        from unittest.mock import patch
        from scripts.calibrate_increment import freeze, score, FIXED
        snapshot = freeze()
        for pair in [(184, 100), FIXED[0]]:
            with self.assertRaises(ValueError):
                score(snapshot, FIXED[:-1] + (pair,))
        with patch('scripts.calibrate_increment.deterministic_review', return_value={'status': 'proven'}):
            with self.assertRaisesRegex(ValueError, 'oracle'):
                score(snapshot, FIXED)
