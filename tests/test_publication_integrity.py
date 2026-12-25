"""New counterexamples from the independent c9fe826 review."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from polyarb.evidence import export, verify
from polyarb.pipeline import scan
from polyarb.store import Store
from polyarb.util import Blocked, digest, load_config


class PublicationIntegrity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.path = Path(tmp.name)/'bundle.json'
        self.cfg = load_config()
        self.bundle = self.generate()

    def generate(self, paper=True):
        scan(self.store, None, self.cfg, demo=True, paper=paper)
        return json.loads(export(self.store,self.path).read_text())

    def reject(self,b):
        b.pop('manifest')
        b['manifest'] = digest(b)
        with self.assertRaises(Blocked):
            verify(b)

    def test_resealed_quote_totals(self):
        for field in ('positive_snapshot_quotes','valid_quotes','quote_attempts','quote_reasons','review_counts'):
            with self.subTest(field=field):
                b = deepcopy(self.bundle)
                b['run'][field] = 999999
                self.reject(b)

    def test_missing_candidate_even_with_recounted_totals(self):
        b = self.bundle
        b['run'].update(candidates=[],valid_quotes=0,positive_snapshot_quotes=0,
                        quote_attempts=0,review_counts={},quote_reasons={})
        for timeline in (b['timeline'], b['plan_timelines'][b['run']['id']]):
            timeline[-1]['body'].update(valid_quotes=0,positive_quotes=0)
        self.reject(b)

    def test_hidden_current_run_postings(self):
        b = self.bundle
        b['run']['trades_this_run'].clear()
        for timeline in (b['timeline'], b['plan_timelines'][b['run']['id']]):
            timeline.pop()
        self.reject(b)

    def test_wrong_direction(self):
        c = next(x for x in self.bundle['run']['candidates'] if x.get('curve'))
        c['a'],c['b'] = c['b'],c['a']
        self.reject(self.bundle)

    def test_repeated_synthetic_id_with_and_without_new_trades(self):
        self.assertEqual(verify(self.generate())['cash_checks'],2)
        evidence = self.generate(False)
        self.assertEqual(evidence['run']['trades_this_run'],[])
        self.assertEqual(verify(evidence)['cash_checks'],2)
        self.assertEqual(len(self.store.trades()),2)
