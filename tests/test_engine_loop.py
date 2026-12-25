"""Protocol faults only. A fixture verdict is never evidence of actual review."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import engine_loop as loop


class EngineLoop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.sha = 'a'*40
        self.review = dict(candidate=self.sha, verdict='pass', checks=['Ran suite', 'unseen counterexample'],
                           findings=[])
        self.issue = dict(severity='blocker', location='file.py:1', evidence='observed value',
                          reproduce='steps', actual='wrong', expected='correct')

    def test_mismatch_and_malformed_cannot_pass(self):
        for bad in (dict(candidate='f'*40),dict(verdict='approve'),dict(checks=[]),
                    dict(findings=[self.issue]),dict(findings=[{'severity':'minor'}]),
                    dict(verdict='block'),dict(extra=1),dict(checks=[False])):
            with self.subTest(bad=bad),self.assertRaises(loop.Reject):
                loop.validate_review(dict(self.review,**bad),self.sha)
        loop.validate_review(self.review,self.sha)
        loop.validate_review(dict(self.review,verdict='block',findings=[self.issue]),self.sha)

    def test_failure_cannot_become_approval(self):
        for fail in [None, [], [0,1,0],[0], [False,False,False]]:
            with self.assertRaises(loop.Reject):
                loop.gate(fail,self.review,self.sha)
        self.assertEqual(loop.gate([0,0,0],self.review,self.sha),'accepted_unit')
        self.assertEqual(loop.gate([0,0,0],dict(self.review,verdict='block',findings=[self.issue]),
                                   self.sha),'repair')

    def test_interruption_does_not_refund_and_no_duplicate_lock(self):
        with self.assertRaises(KeyboardInterrupt):
            with loop.locked(self.root):
                with self.assertRaises(loop.Reject),loop.locked(self.root):
                    pass
                loop.reserve(self.root,'review',self.sha,100)
                raise KeyboardInterrupt()
        with loop.locked(self.root):
            for _ in range(2):
                loop.reserve(self.root,'review',self.sha,110)
            with self.assertRaises(loop.Reject):
                loop.reserve(self.root,'review',self.sha,120)
            with self.assertRaises(loop.Reject):
                loop.reserve(self.root,'developer',self.sha,5000)
            self.assertEqual(loop.reserve(self.root,'review',self.sha,86500)['reviews'],1)

    def test_timeouts_leave_no_fake_result(self):
        import sys
        with self.assertRaisesRegex(loop.Reject,'timeout'):
            loop.bounded([sys.executable,'-c','import time;time.sleep(9)'],self.root,.15)
        self.assertEqual(loop.bounded([sys.executable,'-c','print(123)'],self.root,4)[0],0)

    def test_missing_cli_execution_or_usage_fails(self):
        events=[dict(type='turn.completed',usage={'input_tokens':1})]
        with self.assertRaises(loop.Reject):
            loop.proof(events)
        ran = dict(type='item.completed',item=dict(type='command_execution',exit_code=0,
                   command='python3 -B -m unittest discover -s tests -q',aggregated_output='Ran 246 tests in 8s\nOK'))
        with self.assertRaises(loop.Reject):
            loop.proof([ran])
        with self.assertRaises(loop.Reject):
            loop.proof([ran,dict(type='turn.failed'),*events])
        self.assertTrue(loop.proof([ran,*events]))

    def test_accepted_task_does_not_reopen_on_next_selection(self):
        self.assertEqual(loop.select([{'id':'A'},{'id':'B'}],{'A':{'phase':'accepted_unit'}})['id'],'B')
        self.assertIsNone(loop.select([{'id':'A'}],{'A':{'phase':'accepted_unit'}}))
        self.assertEqual(loop.select([{'id':'A'},{'id':'B'}],{'A':{'phase':'repair'}})['id'],'A')
