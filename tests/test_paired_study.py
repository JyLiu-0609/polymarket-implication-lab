import gzip
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def candidate(pair, family, priced=True):
    return dict(pair=pair, family=family, domain='sports', priced=priced, liquid=None,
                proof=True, direction=pair + 100, positive=False)


class PairedStudy(unittest.TestCase):
    def test_net_zero_hides_losses_and_replacements(self):
        from scripts.paired_study import compare
        rows = [[candidate(0, 1, False), candidate(1, 1), candidate(2, 2)]]
        arm = compare(rows, 2, ['family'])['arms']['family']
        self.assertEqual(arm['priced_pairs'],
                         dict(control=1, selected=1, retained=0, gained=1, lost=1))
        self.assertEqual(arm['priced_families'], arm['priced_pairs'])
        self.assertEqual(arm['proof_directions']['gained'], 1)
        self.assertEqual(arm['proofs_outside_logged_pool'], 0)

    def test_repeats_missing_families_and_unverified_directions(self):
        from scripts.paired_study import compare
        row = candidate(0, 0)
        rows = [[row], [dict(row, direction=400), dict(candidate(1, None), proof=None)]]
        report = compare(rows, 2, ['family'])
        arm = report['arms']['family']
        self.assertEqual(arm['priced_requests']['selected'], 3)
        self.assertEqual(arm['priced_pairs']['selected'], 2)
        self.assertEqual(arm['priced_families']['selected'], 1)
        self.assertEqual((arm['repeat_requests'], arm['unknown_family_requests']), (1, 1))
        self.assertEqual(arm['unknown_proof_requests'], 1)
        self.assertIsNone(arm['proof_directions'])
        self.assertIsNone(arm['proofs_outside_logged_pool'])
        rows[1][1]['proof'] = False
        self.assertEqual(compare(rows, 2, [])['arms']['observed']['proof_directions']['selected'], 2)
        del row['direction']
        self.assertIsNone(compare(rows, 2, [])['arms']['observed']['proof_directions'])

    def test_revisit_can_recover_pair_without_recovering_request(self):
        from scripts.paired_study import compare
        a, b = candidate(1, 10), candidate(2, 11)
        rows = [[a], [a, b], [a]]
        arm = compare(rows, 1, ['family'])['arms']['family']
        self.assertEqual(arm['priced_requests']['lost'], 1)
        self.assertEqual(arm['priced_pairs']['lost'], 0)
        self.assertEqual(arm['priced_pairs']['gained'], 1)

    def test_liquidity_rank_is_local_and_ties_stay_together(self):
        from scripts.paired_study import liquidity
        a = candidate(0, 0)
        groups = liquidity([[dict(a, liquid=1), a], [dict(a, liquid=i) for i in (1, 2, 2)]])
        self.assertEqual(groups['highest_available']['requests'], 3)
        self.assertEqual(groups['other_known']['requests'], 1)
        self.assertEqual(groups['unknown']['requests'], 1)

    def test_unobserved_activity_and_depth_are_not_zero(self):
        from scripts.paired_study import timing
        rest = dict(priced=False, status='orderbook_unavailable')
        groups = timing([dict(rest=rest, excluded='no_eligible_pairs'),
                         dict(rest=rest, trigger=[], periodic=[])])
        self.assertEqual(groups['no_window']['requests'], 1)
        self.assertEqual(groups['zero']['requests'], 1)
        self.assertEqual(groups['zero']['clock']['unknown'], 1)
        self.assertIsNone(groups['no_window']['trigger_checks'])
        self.assertIsNone(groups['zero']['median_exchange_skew_seconds'])
        self.assertEqual(groups['no_window']['depth_comparison_missing'], 1)
        self.assertIsNone(groups['no_window']['same_asks'])

    def test_ambiguous_order_gives_bounds_not_a_row_join(self):
        from scripts.paired_study import quality
        batch = [dict(candidate(i, 1, i == 0), liquid=rank)
                 for i, rank in enumerate([1, 2, 2, None])]
        observations = [dict(slot=3, rest=dict(priced=ok, clock=clock))
                        for ok, clock in [(False, 'exchange_skew_only'), (False, 'exchange_skew_only'),
                                          (True, 'within_time_limits'), (False, 'within_time_limits')]]
        fixture = dict(scope=dict(included=[3]), audited=[batch], observations=observations)
        for order in (observations, observations[::-1]):
            fixture['observations'] = order
            groups = quality(fixture)['liquidity_vs_initial_priceability']
            self.assertEqual(groups['highest_available']['clock_failure_bounds'], [1, 2])
            self.assertEqual(groups['other_known']['clock_failure_bounds'], [0, 0])
            self.assertEqual(groups['unknown']['clock_failure_bounds'], [0, 1])

    def test_reproducible_and_reconciles_to_direct_control(self):
        from scripts.paired_study import study
        fixture = json.loads(gzip.decompress((ROOT/'data'/'abc_development.json.gz').read_bytes()))
        report = study(fixture)
        for name, budget in [('broad', 12), ('audited', 4)]:
            control = [r for batch in fixture[name] for r in batch[:budget]]
            self.assertEqual(report[name]['budget'], len(control))
            for arm in report[name]['arms'].values():
                self.assertEqual(arm['requests']['selected'], len(control))
                for key in ['pair', 'family']:
                    metric = arm['priced_' + ('pairs' if key == 'pair' else 'families')]
                    self.assertEqual(metric['control'], len({r[key] for r in control if r['priced']}))
                    self.assertEqual(metric['retained'] + metric['lost'], metric['control'])
                    self.assertEqual(metric['retained'] + metric['gained'], metric['selected'])
        self.assertIsNone(report['broad']['arms']['family']['proof_directions'])
        self.assertEqual(report['quality']['position_mismatches'], 30)
        self.assertIsNone(report['quality']['request_timing_by_liquidity'])
        self.assertEqual(report, json.loads((ROOT/'docs'/'acceptance'/'paired-study.json').read_text()))
        fixture['observations'][0]['rest']['priced'] = True
        with self.assertRaises(ValueError):
            study(fixture)
