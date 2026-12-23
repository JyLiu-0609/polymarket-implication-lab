import json
import unittest
from unittest.mock import patch

import test_publication_integrity as fixtures
import test_engine_loop as engine
from polyarb.util import digest
from scripts import engine_loop as loop


class Publication(unittest.TestCase):
    setUp = fixtures.PublicationIntegrity.setUp
    generate = fixtures.PublicationIntegrity.generate
    reject = fixtures.PublicationIntegrity.reject

    def timelines(self, bundle):
        return bundle['timeline'], bundle['plan_timelines'][bundle['run']['id']]

    def test_reidentified_quote(self):
        self.store = fixtures.Store(self.path.parent/'fresh')
        b = self.generate(False)
        run = b['run']
        c = next(c for c in run['candidates'] if c.get('curve'))
        old = c['id']
        c['a'], c['b'] = '701491', '1005343'
        c['id'] = digest([run['id'], c['a'], c['b']])[:16]
        for events in self.timelines(b):
            for e in events:
                if e['stage']=='quoted' and e['body']['candidate']==old:
                    e['body']['candidate'] = c['id']
        self.reject(b)

    def test_planned_identity(self):
        b = self.bundle
        for events in self.timelines(b):
            next(e for e in events if e['stage']=='planned')['body']['candidate'] = b['run']['candidates'][1]['id']
        self.reject(b)

    def test_planned_classification(self):
        for events in self.timelines(self.bundle):
            next(e for e in events if e['stage']=='planned')['body']['diagnostic'] = True
        self.reject(self.bundle)

    def test_disabled_retry(self):
        b = self.generate(False)
        b['run']['trades_this_run'] = self.bundle['run']['trades_this_run']
        for events in self.timelines(b):
            events[-1]['body']['paper_trades'] = 2
        self.reject(b)


class Review(unittest.TestCase):
    setUp = engine.EngineLoop.setUp

    def mocked_review(self, suite, probe):
        output = 'Ran 275 tests in 1.0s\n\nOK'
        work = self.root/'archive'
        work.mkdir()
        mutations = 'PASS all four resealed mutations rejected by the CLI at business checks'
        loop.save(self.root/'tests.json', [
            dict(command=loop.COMMANDS[0], exit=0, output=output),
            dict(command=loop.COMMANDS[1], exit=0, output=mutations)])
        events = [dict(type='thread.started', thread_id='fixture'),
                  dict(type='turn.completed', usage=dict(input_tokens=1)),
                  dict(type='item.completed', item=dict(type='agent_message', phase='final_answer',
                                                        text=json.dumps(self.review)))]
        for cmd, result in [(suite, output), (probe, '(0.0, 1)'),
                            ('python3 -B scripts/review_ir.py', mutations)]:
            events.append(dict(type='item.completed', item=dict(type='command_execution',
                          command=cmd, exit_code=0, aggregated_output=result)))

        def fake(args, *rest):
            if args[1]=='exec':
                loop.save(self.root/'review.response.json', self.review)
                return 0, '\n'.join(map(json.dumps, events)), ''
            return 0, 'logged in using chatgpt', ''

        with patch.object(loop, 'bounded', fake), patch.object(loop, 'HOME', self.root):
            report = loop.session('review', self.sha, work, self.root)
            loop.gate([0,0,0], report, self.sha)

    probe = """python3 -B -c 'from polyarb.worker import elapsed_credit; print(elapsed_credit(9,11))'"""

    def test_direct_execution_fixture(self):
        self.mocked_review("/bin/zsh -lc 'python3 -B -m unittest discover -s tests -q'", self.probe)

    def test_printf_suite(self):
        with self.assertRaises(loop.Reject):
            self.mocked_review("printf 'OK' # python3 -B -m unittest discover -s tests -q", self.probe)

    def test_print_only(self):
        with self.assertRaises(loop.Reject):
            self.mocked_review('python3 -B -m unittest discover -s tests -q', "python3 -B -c 'print(123)'")

    def test_unrelated_call(self):
        with self.assertRaises(loop.Reject):
            self.mocked_review('python3 -B -m unittest discover -s tests -q',
                               "python3 -B -c 'import polyarb; print(str(1))'")

    def test_shell_imitation(self):
        with self.assertRaises(loop.Reject):
            self.mocked_review("printf 'OK' # python3 -B -m unittest discover -s tests -q", 'echo python')

    def test_echo_probe(self):
        with self.assertRaises(loop.Reject):
            self.mocked_review('python3 -B -m unittest discover -s tests -q', 'echo python')

    def test_actual_nonlogin_cli_envelope(self):
        import shlex
        self.mocked_review("/bin/zsh -c 'python3 -B -m unittest discover -s tests -q'",
                           "/bin/zsh -c "+shlex.quote(self.probe))


class AttemptChronology(unittest.TestCase):
    setUp = fixtures.PublicationIntegrity.setUp
    generate = fixtures.PublicationIntegrity.generate
    reject = fixtures.PublicationIntegrity.reject
    timelines = Publication.timelines

    def test_ioc_needs_prior_plan_in_this_attempt(self):
        for events in self.timelines(self.bundle):
            events[:] = [e for e in events if e['stage']!='planned']
        self.reject(self.bundle)
