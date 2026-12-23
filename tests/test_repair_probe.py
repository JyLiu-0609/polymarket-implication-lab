"""Replay the reviewer instructions and the actual assignment form at 2639347."""
import shlex
import unittest

from scripts import engine_loop as loop


def command(body):
    return "python3 -B -c " + shlex.quote("from polyarb.worker import elapsed_credit; " + body)


class ReviewerProbe(unittest.TestCase):
    example = 'result=elapsed_credit(6,1); print(result)'

    def check(self, body, reply):
        suite = 'Ran 291 tests in 2.4s\n\nOK\n'
        mutations = 'PASS all four resealed mutations rejected by the CLI at business checks'
        frozen = [dict(command=c, exit=0, output=o)
                  for c, o in zip(loop.COMMANDS, [suite, mutations])]
        wrapped = '/bin/zsh -c '+shlex.quote(command(body))
        events = [dict(type='item.completed', item=dict(type='command_execution',
                       command=c, exit_code=0, aggregated_output=o))
                  for c, o in [(loop.SUITE, suite), (loop.PROBE, mutations), (wrapped, reply)]]
        return loop.review_checks(events, frozen)

    def test_requested_assignment(self):
        self.assertTrue(loop.independent_probe(command(self.example)))
        self.assertIn('independent', self.check(self.example, '(0.0, 1)\n'))

    def test_printed_call_remains_supported(self):
        self.assertIsNotNone(loop.observation(command('print(elapsed_credit(6, 5))'), '(5, 0)', loop.ROOT))
        with self.assertRaises(loop.Reject):
            self.check('print(elapsed_credit(6, 5))', '(5, 0)')
        self.assertIn('independent', self.check('print(elapsed_credit(12, 11))', '(11, 0)'))

    def test_keyword_free_literal_assignment(self):
        self.assertIn('independent', self.check('x = elapsed_credit(3.5, 5.5); print(x)', '(0.0, 1)'))

    def test_wrong_observation(self):
        for text in ('(1, 0)', 'ignored', '(0.0, True)', '(0.0, 1)\nother'):
            with self.subTest(text=text), self.assertRaises(loop.Reject):
                self.check('print(elapsed_credit(6,1))', text)

    def test_output_must_be_exact_binding(self):
        for body in ('x=elapsed_credit(6,1); print(999)',
                     'x=elapsed_credit(6,1); print(y)',
                     'x=elapsed_credit(6,1); print(x.__class__)',
                     'x=elapsed_credit(6,1); x=7; print(x)',
                     'x=y=elapsed_credit(6,1); print(x)',
                     'print=elapsed_credit(6,1); print(print)',
                     'elapsed_credit=elapsed_credit(6,1); print(elapsed_credit)',
                     'x=elapsed_credit(6,f()); print(x)',
                     'x=elapsed_credit(6,1); print(x, file=f)'):
            with self.subTest(body=body):
                self.assertFalse(loop.independent_probe(command(body)))
        self.assertFalse(loop.independent_probe(command(self.example) + ' && echo fake'))
