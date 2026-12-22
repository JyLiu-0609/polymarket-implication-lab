import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from polyarb.demo import DemoClient
from polyarb.evidence import export, verify
from polyarb.pipeline import scan
from polyarb.store import Store
from polyarb.util import Blocked, digest, load_config


class RawInputs(unittest.TestCase):
    def generate(self, lose_second=False):
        class Missing(DemoClient):
            def books(self, tokens):
                if tokens == ['demo-100-yes'] or getattr(self, 'missing', False):
                    self.missing = True
                    return {}, {}
                return super().books(tokens)

        with tempfile.TemporaryDirectory() as d:
            s = Store(d)
            with patch('polyarb.pipeline.DemoClient', Missing if lose_second else DemoClient):
                scan(s, None, load_config(), demo=True, paper=True)
            return json.loads(export(s, Path(d)/'test.json').read_text())

    def test_ir01_missing_leg_and_missing_mark_do_not_invent_a_hedge(self):
        b = self.generate(True)
        position = b['trades'][1]
        self.assertEqual(position['status'], 'unhedged_partial')
        self.assertEqual(float(position['unhedged_shares']), 20)
        self.assertIsNone(position['mark_pnl'])
        self.assertIn([position['id'], 'mark_unavailable'], verify(b)['unverified_fields'])
        position['mark_pnl'] = 0
        self.reject(b)

    def test_ir01_wrong_mark_reference_resealed(self):
        b = self.generate()
        position = b['trades'][1]
        source = b['mark_inputs'][position['id']]
        source['books'][0]['snapshot_id'] = 'different'
        position['mark_input_id'] = digest(source)
        self.reject(b)

    def test_ir01_plan_lost_from_journal(self):
        b = self.generate()
        b['run']['trades_this_run'].clear()
        self.reject(b)

    def test_ir01_no_undocumented_numeric_assurance(self):
        b = self.generate()
        b['accounts'][0]['profit_estimate'] = '100000'
        self.reject(b)

    def reject(self, b):
        del b['manifest']
        b['manifest'] = digest(b)
        with self.assertRaises(Blocked):
            verify(b)
