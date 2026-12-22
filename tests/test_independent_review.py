"""Independent review reproductions. All evidence is generated in a private tempdir."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from polyarb.evidence import export, verify
from polyarb.pipeline import scan
from polyarb.store import Store
from polyarb.util import Blocked, digest, load_config
from polyarb.worker import schedule, score


def reseal(bundle):
    bundle.pop('manifest', None)
    bundle['manifest'] = digest(bundle)
    return bundle


class EvidenceReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            scan(store, None, load_config(), demo=True, paper=True)
            cls.bundle = json.loads(export(store, Path(directory)/'demo.json').read_text())

    def test_original_and_partial_fill(self):
        self.assertEqual(verify(self.bundle)['cash_checks'], 2)
        self.assertEqual({t['status'] for t in self.bundle['trades']},
                         {'settled_demo', 'unhedged_partial'})

    def test_ir01_resealed_business_fields(self):
        for path in ('paired_shares', 'unhedged_shares', 'realized_pnl', 'fills_a.filled',
                     'fills_b.filled', 'fills_b.unfilled', 'fills_b.vwap', 'fills_a.fees',
                     'fills_a.notional', 'payoff_table.0.payout', 'canceled_remainders.a',
                     'conditional_pending_payout_floor', 'plan.limit_b', 'settlement.A',
                     'second_leg_error', 'assumptions.depth_fraction'):
            with self.subTest(path=path):
                b = deepcopy(self.bundle)
                obj = b['trades'][0]
                *keys, name = path.split('.')
                for key in keys:
                    obj = obj[int(key) if key.isdigit() else key]
                obj[name] = 999999
                with self.assertRaises(Blocked):
                    verify(reseal(b))

    def test_ir01_cash_consistent_forgery(self):
        for field in ('fee', 'payout'):
            with self.subTest(field=field):
                b = deepcopy(self.bundle)
                t = b['trades'][0]
                row = next(r for r in b['accounts'] if r['id'] == t['account'])
                from decimal import Decimal
                amount = Decimal('1') if field == 'payout' else Decimal('-1')
                if field == 'fee':
                    for o, k in [(t['fills_a']['fills'][0], 'fee'), (t['fills_a'], 'fees'), (t, 'cash_spent')]:
                        o[k] = str(Decimal(o[k]) + 1)
                else:
                    t['settlement']['payout'] = str(Decimal(t['settlement']['payout']) + 1)
                for o, k in [(row, 'cash'), (row, 'available_cash'), (t, 'realized_pnl')]:
                    o[k] = str(Decimal(o[k]) + amount)
                with self.assertRaises(Blocked):
                    verify(reseal(b))

    def test_ir01_partial_mark_and_ledger(self):
        for field in ('mark_pnl', 'mark_value', 'unhedged_shares', 'paired_shares',
                      'conditional_pending_payout_floor', 'status', 'account'):
            with self.subTest(field=field):
                b = deepcopy(self.bundle)
                b['trades'][1][field] = 999999
                with self.assertRaises(Blocked):
                    verify(reseal(b))
        for key in ('accounts', 'trades', 'plans'):
            for action in ('remove', 'duplicate'):
                with self.subTest(key=key, action=action):
                    b = deepcopy(self.bundle)
                    if action == 'remove':
                        b[key].pop()
                    else:
                        b[key].append(b[key][0])
                    with self.assertRaises(Blocked):
                        verify(reseal(b))
        for field in ('reserved_buffer', 'available_cash'):
            b = deepcopy(self.bundle)
            b['accounts'][0][field] = 999999
            with self.assertRaises(Blocked):
                verify(reseal(b))


class ReadinessReview(unittest.TestCase):
    def sample(self, at, **kw):
        row = dict(slot=5, at=1600, published=1700, stream=dict(state='completed'))
        pulse = dict(state='running', at=1701, last_book_success={'at': at})
        pulse.update(kw)
        return score(schedule(100, 86400, 300, 60), [row], pulse, 1701)

    def test_ir02_reviewer_sample(self):
        r = self.sample(100)
        self.assertTrue(r['worker_alive'])
        self.assertFalse(r['ready'])

    def test_ir02_invalid_future_stale_boundary(self):
        for at in (None, 1702, True, 'bad', float('nan'), 1670.99):
            with self.subTest(at=at):
                self.assertFalse(self.sample(at)['ready'])
        self.assertTrue(self.sample(1671)['ready'])
        self.assertFalse(self.sample(1700, state='finished')['ready'])

    def test_ir02_three_states(self):
        sample = dict(at=1700, priceable_until=1702, pairs=1, receipt_at=1699, latest_exchange_at=1699)
        r = self.sample(1700)
        self.assertTrue(r['market_data_ready'])
        self.assertFalse(r['quote_priceable'])
        self.assertTrue(self.sample(1700, latest_tick=sample)['quote_priceable'])
        for invalid in (dict(pairs=0), dict(priceable_until=1700), dict(at=1702), dict(receipt_at=None)):
            self.assertFalse(self.sample(1700, latest_tick=dict(sample, **invalid))['quote_priceable'])

    def test_ir03_perfect_coverage_does_not_erase_clock_failure(self):
        plan = schedule(100, 86400, 300, 60)
        rows = [dict(slot=i, at=a, published=a+100, stream=dict(state='completed',
                     verified_intervals=[[a+j, a+j+2] for j in range(0, 60, 2)]))
                for i, a in enumerate(range(100, 86500, 300))]
        r = score(plan, rows, dict(state='finished', runtime=86400, anomalies=1), 86500)
        self.assertEqual(r['coverage_of_request'], 1)
        self.assertFalse(r['meets_duration_and_coverage'])
        self.assertEqual(r['clock_anomalies'], 1)
        self.assertIn('clock_anomaly', r['permanent_blockers'])
