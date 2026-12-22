import tempfile
import unittest
from unittest.mock import patch
from polyarb.worker import schedule, score
from polyarb.util import utc


class ReceiptTests(unittest.TestCase):
    def test_ir02_exchange_time_cannot_be_refreshed_by_receipt(self):
        plan = schedule(100, 86400, 300, 60)
        rows = [dict(slot=5, at=1600, published=1700, stream={})]
        for exchange in (100, 'bad', None, 1702):
            with self.subTest(exchange=exchange):
                pulse = dict(state='running', at=1701,
                             last_book_success=dict(at=utc(1700), latest_exchange_at=exchange))
                self.assertFalse(score(plan, rows, pulse, 1701)['ready'])

    def test_ir02_stream_expires_at_first_constraint(self):
        from polyarb.worker import score
        plan = schedule(100, 86400, 300, 60)
        tick = dict(at=1700, pairs=1, priceable_until=1701.5, receipt_at=1699, latest_exchange_at=1698)
        pulse = dict(state='running', at=1701, last_book_success={'at': 100}, latest_tick=tick)
        rows = [dict(slot=5, at=1600, published=1700, stream={})]
        self.assertTrue(score(plan, rows, pulse, 1701)['quote_priceable'])
        self.assertFalse(score(plan, rows, pulse, 1701.51)['quote_priceable'])
        self.assertFalse(score(plan, rows, dict(pulse, at=1600), 1701)['market_data_ready'])
        self.assertFalse(score(plan, rows, dict(pulse, latest_tick={}), 1701)['ready'])

    def test_ir03_record_clock_deltas_without_runtime_credit(self):
        from polyarb import worker
        from polyarb.store import Store
        with tempfile.TemporaryDirectory() as d:
            s = Store(d)
            pulse = dict(state='running', at=100, runtime=25, anomalies=0)
            worker.heartbeat_sample(s, pulse, 100, 10, 580, 13)
            worker.heartbeat_sample(s, pulse, 580, 13, 583, 16)
            self.assertEqual(pulse['anomalies'], 1)
            self.assertEqual(pulse['runtime'], 28)
            self.assertEqual(s.all('clock_anomaly'), [
                dict(start=100, end=580, wall_delta=480, monotonic_delta=3, credit=0)])
