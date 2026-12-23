"""Deterministic dispatch and recovery checks. No CLI responses are approvals."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import engine_loop as e


class Dispatch(unittest.TestCase):
    def test_inconsistent_suite_with_zero_exit_cannot_advance(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad=[(0,'Ran 2 tests in 0.1s\nFAILED (failures=1)',''),
                 (0,'PASS all four resealed mutations rejected',''),(0,'PASS','')]
            with patch.object(e,'bounded',side_effect=bad),self.assertRaises(e.Reject):
                e.check_tests(Path(tmp),Path(tmp))

    def test_expired_window_persists_and_recovers_on_new_day(self):
        from scripts import dispatch as d
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for n in range(3):
                e.reserve(root,'review','c'*40,100+n)
            self.assertFalse(d.available(root,'review',110))
            self.assertTrue(d.available(root,'developer',110))
            self.assertFalse(d.available(root,'developer',2800))
            self.assertTrue(d.available(root,'review',86500))
            self.assertEqual(e.load(root/'1970-01-01.budget.json')['reviews'],3)

    def test_incomplete_dispatch_can_be_reclaimed_without_forging_success(self):
        from scripts import dispatch as d
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            e.save(root/'active.json',dict(phase='running',key='t1'))
            with e.locked(root):
                d.recover(root)
            self.assertEqual(e.load(root/'t1/interrupted.json')['phase'],'interrupted')
            self.assertEqual(e.load(root/'active.json')['phase'],'interrupted')

    def test_refuse_unscreened_or_modified_proposal(self):
        from scripts import dispatch as d
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            raw=b'print(0)\n'
            p=folder/'proposal/scripts/engine_loop.py'
            p.parent.mkdir(parents=True)
            p.write_bytes(raw)
            metadata=dict(parent='a'*40,files={'scripts/engine_loop.py':e.digest(raw)})
            e.save(folder/'proposal.json',metadata)
            with self.assertRaises(e.Reject):
                d.screen(folder,'a'*40,None)
            p.write_bytes(b'print(1)')
            with self.assertRaises(e.Reject):
                d.screen(folder,'a'*40,e.fingerprint(metadata))

    def test_priority_cannot_skip_active_blocker_or_unknown_dependency(self):
        from scripts import dispatch as d
        names=['integrity','diagnostics']
        self.assertEqual(d.order(names,{'integrity':{'phase':'repair'}},'diagnostics'),names)
        self.assertEqual(d.order(names,{},'diagnostics'),names)
        self.assertEqual(d.order(['one','two'],{},'two'),['two','one'])
        self.assertEqual(d.order(names,{},'invented'),names)
