"""External findings at ab42af2. All role inputs are explicit protocol fixtures."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import engine_loop as e


def command(s):
    return "python3 -B -c 'from polyarb.worker import "+s+"'"


def receipt(cmd, observed):
    tests = [dict(command=e.COMMANDS[0],exit=0,output='Ran 11 tests in 1.1s\n\nOK'),
             dict(command=e.COMMANDS[1],exit=0,output='PASS all four resealed mutations rejected')]
    events=[dict(type='item.completed',item=dict(type='command_execution',command=c,
            exit_code=0,aggregated_output=s)) for c,s in
            [(e.SUITE,tests[0]['output']),(e.PROBE,tests[1]['output']),(cmd,observed)]]
    return events, tests


class ExternalProbe(unittest.TestCase):
    def test_ordinary_input_cannot_be_counterexample(self):
        normal=command('elapsed_credit; print(elapsed_credit(5,5))')
        self.assertFalse(e.independent_probe(normal,'(5, 0)'))

    def test_plausible_command_cannot_launder_arbitrary_text(self):
        for body in ('schedule; print(schedule(100,86400,300,60))',
                     'readiness; print(readiness(42))','score; print(score(1))'):
            with self.subTest(body=body), self.assertRaises(e.Reject):
                e.review_checks(*receipt(command(body),'arbitrary text'))

    def test_replayed_defect_is_authentic_but_not_a_pass(self):
        # A genuinely broken candidate should produce a reproducible negative observation.
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/'polyarb').mkdir()
            (p/'polyarb/__init__.py').touch()
            (p/'polyarb/worker.py').write_text('def elapsed_credit(wall,mono): return (wall,0)\n')
            cmd=command('elapsed_credit; print(elapsed_credit(8,2))')
            events,tests=receipt(cmd,'(8, 0)')
            with patch.object(e,'ROOT',p):
                try:
                    result=e.review_checks(events, tests)
                except e.Reject:
                    self.fail('real candidate divergence discarded as a missing invocation')
            self.assertTrue(result['independent']['counterexample'])
            self.assertEqual(result['independent']['expected'],'(0.0, 1)')
            self.assertEqual(result['independent']['observed'],'(8, 0)')


class ImpactRepository(unittest.TestCase):
    """Minimal, temporary Git history. No invocation of a real agent."""
    def git(self,*args):
        return subprocess.check_output(['git','-c','user.name=Test','-c','user.email=test@invalid',
            '-c','commit.gpgsign=false','-c','core.hooksPath=/dev/null',*args],cwd=self.repo).decode().strip()

    def commit(self):
        self.git('add','engineering','core.py','dep.py')
        self.git('commit','-qm','fixture')
        return self.git('rev-parse','HEAD')

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo=Path(tmp.name)
        self.git('init','-q')
        self.entry=dict(id='A',allow=['core.py'],acceptance=['never return True'])
        self.queue=self.repo/'engineering/queue.json'
        e.save(self.queue,[self.entry,dict(id='B')])
        for name in ['core.py','dep.py']:
            (self.repo/name).write_text('def value(): return False\n')
        self.sha=self.commit()
        self.home=self.repo/'local'
        d=self.home/'first'
        outcome=dict(candidate=self.sha,verdict='pass',checks=['test','edge'],findings=[])
        e.save(d/'review.response.json',outcome)
        e.save(d/'review.execution.json',dict(candidate=self.sha,
               response_digest=e.digest((d/'review.response.json').read_bytes()),
               checks=dict(suite={},mutations={},independent={})))
        e.save(d/'tests.json',[{'exit':0} for _ in e.COMMANDS])
        e.save(self.home/'state.json',dict(A=dict(phase='accepted_unit',sha=self.sha,folder='first',
            requirements=e.digest(json.dumps(self.entry,sort_keys=True).encode()))))
        self.before=(self.home/'state.json').read_bytes()
        self.enterContext(patch.multiple(e,ROOT=self.repo,HOME=self.home))

    def reopens(self):
        self.commit()
        try:
            task,state=e.next_job()
        except e.Reject as exc:
            self.fail('requires revalidation, not a permanent block: '+str(exc))
        self.assertEqual(task['id'],'A')
        self.assertEqual(state['A']['phase'],'revalidate')
        self.assertEqual((self.home/'state.json').read_bytes(),self.before)

    def test_modified_core_invalidates_accepted_ancestor(self):
        (self.repo/'core.py').write_text('def value(): return True\n')
        self.reopens()

    def test_dependency_outside_developer_allow_invalidates(self):
        (self.repo/'dep.py').write_text('def value(): return True\n')
        self.reopens()

    def test_changed_criteria_are_eligible_for_fresh_review(self):
        self.entry['acceptance'].append('retain unknown input')
        e.save(self.queue,[self.entry,dict(id='B')])
        self.reopens()
