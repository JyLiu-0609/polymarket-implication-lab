"""Positive and negative controls for the bound review protocol (synthetic fixtures)."""
import tempfile
import unittest
from pathlib import Path

from scripts import engine_loop as e
import test_repair_external as ext
import test_repair_receipts as bound


class Control(unittest.TestCase):
    def test_ordinary_clock_result_is_not_an_independent_review(self):
        cmd=ext.command('elapsed_credit; print(elapsed_credit(5,5))')
        self.assertIsNotNone(e.observation(cmd,'(5, 0)',e.ROOT))  # true execution
        with self.assertRaises(e.Reject):
            e.review_checks(*ext.receipt(cmd,'(5, 0)'))

    def test_all_paths_sensitive_is_a_real_counterexample(self):
        t,r,b,c,report=bound.BoundReceipt.prepare(self)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'scripts').mkdir()
            (root/'scripts/__init__.py').touch()
            (root/'scripts/engine_loop.py').write_text('def impact(paths): return True\n')
            checks=e.review_checks(*ext.receipt(c,'True'),root=root,binding=b)
            phase,effective=e.adjudicate([0]*3,report,t['sha'],dict(checks=checks,candidate=t['sha']),t,r)
            self.assertEqual(phase,'repair')
            self.assertNotEqual(effective['findings'][0]['actual'],effective['findings'][0]['expected'])


class RealGitWithSyntheticReceipt(unittest.TestCase):
    setUp=ext.ImpactRepository.setUp
    git=ext.ImpactRepository.git
    commit=ext.ImpactRepository.commit

    def bind(self):
        self.entry['id']='integrity'
        e.save(self.queue,[self.entry,dict(id='B')])
        sha=ext.ImpactRepository.commit(self)
        first=self.home/'first'
        report=e.load(first/'review.response.json')
        report['candidate']=sha
        e.save(first/'review.response.json',report)
        ticket=dict(sha=sha,task=self.entry,requirements=e.fingerprint(self.entry))
        _,runs=ext.receipt('','')
        runs.append(dict(command=e.COMMANDS[2],exit=0,output='PASS studies'))
        binding=e.challenge(ticket,runs)
        probe=dict(binding=binding,edge=True,target='impact',counterexample=False,
                   observed='True',expected='True')
        rec=dict(candidate=sha,response_digest=e.digest((first/'review.response.json').read_bytes()),
                 checks=dict(suite={},mutations={},independent=probe))
        e.save(first/'review.execution.json',rec)
        e.save(first/'ticket.json',ticket)
        e.save(first/'tests.json',runs)
        e.save(self.home/'state.json',dict(integrity=dict(phase='accepted_unit',sha=sha,folder='first',
               requirements=ticket['requirements'],receipt=e.fingerprint(rec))))
        self.assertEqual(e.next_job()[0]['id'],'B')

    def test_reports_keep_but_dependency_revokes_current_receipt(self):
        self.bind()
        note=self.repo/'docs/notes.md'
        note.parent.mkdir()
        note.write_text('status only')
        self.git('add','docs')
        self.git('commit','-qm','notes')
        self.assertEqual(e.next_job()[0]['id'],'B')
        (self.repo/'dep.py').write_text('def value(): return True\n')
        ext.ImpactRepository.commit(self)
        task,state=e.next_job()
        self.assertEqual((task['id'],state['integrity']['reasons']),('integrity',['dependencies']))

    def test_tests_receipt_cannot_be_replaced(self):
        self.bind()
        p=self.home/'first/tests.json'
        rows=e.load(p)
        rows[0]['output']='replaced'
        e.save(p,rows)
        with self.assertRaises(e.Reject):
            e.next_job()
