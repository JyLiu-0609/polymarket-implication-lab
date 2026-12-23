"""Check evidence written even when execution or case binding goes wrong."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_repair_typed as fixtures
from scripts import engine_loop as engine


class TestExecutionLog(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)

    def test_failure_marks_the_remaining_checks_as_not_run(self):
        with patch.object(engine, 'bounded', return_value=(0, 'Ran 3 tests in 0.2s\nFAILED', '')) as run:
            with self.assertRaises(engine.Reject):
                engine.check_tests(self.work, self.work)
        run.assert_called_once()
        rows = engine.load(self.work/'tests.json')
        self.assertEqual([row.get('status') for row in rows], ['failed', 'not_run', 'not_run'])
        self.assertEqual(rows[0]['reason'], 'invalid_suite_summary')
        self.assertEqual((rows[0]['exit'], rows[0]['observed']['test_count']), (0, 3))
        self.assertIn('FAILED', rows[0]['output'])

    def test_executor_error_does_not_invent_an_exit_code(self):
        with patch.object(engine, 'bounded', side_effect=engine.Reject('timeout')):
            with self.assertRaises(engine.Reject):
                engine.check_tests(self.work, self.work)
        rows = engine.load(self.work/'tests.json', [])
        self.assertEqual([row.get('status') for row in rows], ['failed', 'not_run', 'not_run'])
        self.assertIsNone(rows[0]['exit'])
        self.assertEqual(rows[0]['reason'], 'timeout')


class ReviewExecutionLog(unittest.TestCase):
    setUp = fixtures.TypedProtocol.setUp

    def setUpLog(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Path(directory.name)

    def test_missing_reviewer_case_has_specific_failure(self):
        out = self.setUpLog()
        self.report['cases'].pop()
        with self.assertRaises(engine.Reject):
            engine.typed_execution(engine.ROOT, self.report, self.binding, None, out=out)
        report = engine.load(out/'review-cases.json')
        self.assertEqual(report['binding'], self.binding)
        self.assertEqual(report['status'], 'rejected')
        self.assertEqual(report['reason'], 'case_target_mismatch')
        self.assertEqual(report['missing'], ['disposition'])
        self.assertTrue(all(case['status'] == 'not_run' for case in report['cases']))

    def test_actual_execution_is_preserved_when_report_claim_does_not_match(self):
        out = self.setUpLog()
        actual = {'control': 'verified', 'mutation': 'verified'}

        def runner(_, args):
            case = next(c for c in self.report['cases'] if c['target'] == args[1])
            output = json.dumps(actual) if args[1] == 'coverage' else case['observed_json']
            return {'exit': 0, 'output': output}

        with self.assertRaises(engine.Reject):
            engine.typed_execution(engine.ROOT, self.report, self.binding, runner, out=out)
        report = engine.load(out/'review-cases.json')
        by_target = {row['target']: row for row in report['cases']}
        self.assertEqual(by_target['coverage']['actual'], actual)
        self.assertEqual(by_target['coverage']['status'], 'rejected')
        self.assertEqual(by_target['coverage']['reason'], 'review_observation_mismatch')
        self.assertTrue(by_target['coverage']['contradicted'])
        self.assertEqual(by_target['disposition']['status'], 'matched')

    def test_reproduced_defect_has_a_valid_receipt_and_blocks_acceptance(self):
        out = self.setUpLog()
        wrong = {'control': 'verified', 'mutation': 'verified'}
        self.report['cases'][1]['observed_json'] = json.dumps(wrong)

        def runner(_, args):
            case = next(c for c in self.report['cases'] if c['target'] == args[1])
            return {'exit': 0, 'output': case['observed_json']}

        replay = engine.typed_execution(engine.ROOT, self.report, self.binding, runner, out=out)
        report = engine.load(out/'review-cases.json')
        self.assertEqual(report['status'], 'recorded')
        self.assertEqual(report['cases'][1]['status'], 'contradiction')
        sha = self.ticket['sha']
        receipt = dict(candidate=sha, typed_execution=replay)
        self.assertEqual(engine.typed_adjudicate(self.runs, self.report, sha, receipt, self.ticket)[0], 'repair')
        for ticket in (dict(self.ticket, sha='b'*40), dict(self.ticket, requirements='c'*64)):
            with self.assertRaises(engine.Reject):
                engine.typed_adjudicate(self.runs, self.report, sha, receipt, ticket)
