"""Exercise a complete public-style revision chain with offline mock endpoints."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from polyarb.certificates import checked_market
from polyarb.demo import DEMO_NOW, DemoClient
from polyarb.evidence import export, verify
from polyarb.ledger import code_version, save_plan
from polyarb.logic import deterministic_review
from polyarb.paper import execute, make_plan
from polyarb.pipeline import scan
from polyarb.pricing import Book, quote
from polyarb.settlement import settle
from polyarb.store import Store
from polyarb.util import Blocked, digest, utc


class TerminalReview(unittest.TestCase):
    def setUp(self):
        from test_m3_calibration import Settlement
        self.mock = mock = Settlement()
        mock.setUp()
        self.addCleanup(mock.doCleanups)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = s = Store(tmp.name)
        self.path = Path(tmp.name)/'export.json'
        self.client = client = mock.client
        cfg = client.cfg
        scan(s, None, cfg, demo=True)
        now = DEMO_NOW + 1
        with patch.object(client, 'refresh', side_effect=lambda mid: dict(mock.markets[mid], _fetched_at=utc(now))), \
                patch('polyarb.certificates.utc', return_value=utc(now)):
            a, b = [checked_market(client, mid) for mid in ('1', '2')]
        raw, _ = DemoClient(s).books(['demo-150-no', 'demo-100-yes'])
        records = []
        for rec, m, token in zip(raw.values(), (a, b), ('n0', 'y1')):
            rec['raw'].update(asset_id=token, market=m['conditionId'])
            rec.update(origin='live')
            rec.pop('snapshot_id')
            rec['snapshot_id'] = s.evidence('book', rec)
            records.append(rec)
        ba, bb = Book.parse(records[0], a, 'no'), Book.parse(records[1], b, 'yes')
        q = quote(a, b, ba, bb, 20, now, cfg)
        proof = deterministic_review(a, b, now)
        plan = make_plan('mock', {'id': 'cross'}, proof, 20, a, b, ba, bb, q, cfg)
        plan.update(config=cfg, decision_at=now, code_id=code_version(),
                    metadata_snapshot_a=s.evidence('market', a), metadata_snapshot_b=s.evidence('market', b))
        save_plan(s, plan)
        self.tid = execute(s, plan, 'lenient', a, b, *records, now, now, cfg)['id']

    def export(self):
        return json.loads(export(self.store, self.path).read_text())

    def test_ir01_hold_pay_correct_reverse(self):
        for dispute, conflict, y1, y2, credit in ((True, False, 0, 1, 0), (False, True, 0, 1, 0),
                                                  (False, False, 0, 1, 40), (False, False, 1, 1, 20),
                                                  (False, False, 1, 0, 0)):
            self.mock.dispute, self.mock.conflict = dispute, conflict
            self.mock.winners.update({'1': y1, '2': y2})
            row = settle(self.store, self.client, self.tid)
            self.assertEqual(row['settlement']['payout'], credit)
            b = self.export()
            self.assertEqual(verify(b)['cash_checks'], 1)
        self.assertEqual(len(b['settlement_revisions']), 5)
        for key, value in [('cash_delta', 0), ('prior', None), ('A', 0), ('issue', None), ('signature', '')]:
            with self.subTest(key=key):
                forged = deepcopy(b)
                t = forged['trades'][0]
                entry = t['settlement']
                del forged['settlement_revisions'][entry.pop('revision')]
                entry[key] = value
                entry['revision'] = digest(entry)
                forged['settlement_revisions'][entry['revision']] = entry
                forged['plan_timelines']['mock'][-1]['body'] = entry
                self.reject(forged)
        self.assertEqual(verify(b)['replayed_revisions'], 5)

    def test_ir01_rehash_terminal_and_revision(self):
        self.mock.dispute = False
        settle(self.store, self.client, self.tid)
        b = self.export()
        entry = b['trades'][0]['settlement']
        del b['settlement_revisions'][entry.pop('revision')]
        terminal = b['terminal_evidence'].pop(entry['evidence_id'])
        terminal['records']['1']['clob']['tokens'][0]['winner'] = True
        entry['evidence_id'] = digest(terminal)
        b['terminal_evidence'][entry['evidence_id']] = terminal
        entry['revision'] = digest(entry)
        b['settlement_revisions'][entry['revision']] = entry
        b['plan_timelines']['mock'][-1]['body'] = entry
        self.reject(b)

    def reject(self, bundle):
        del bundle['manifest']
        bundle['manifest'] = digest(bundle)
        with self.assertRaises(Blocked):
            verify(bundle)
