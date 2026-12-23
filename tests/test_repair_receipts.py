"""Test doubles exercise the protocol. They cannot establish real agent approval."""
from pathlib import Path
import tempfile
import unittest

from scripts import engine_loop as e
from test_repair_external import receipt, command


class BoundReceipt(unittest.TestCase):
    def test_unsupported_or_forged_rank_output(self):
        text="python3 -B -c 'from scripts.receipt_diagnostic import ranks; print(ranks([1,2,3,4,4,None]))'"
        self.assertFalse(e.independent_probe(text,'this is not a list'))

    def prepare(self):
        task={'id':'integrity','acceptance':['impact follows dependencies']}
        ticket=dict(task=task,sha='a'*40,requirements=e.fingerprint(task))
        _,runs=receipt('', '')
        binding=e.challenge(ticket,runs)
        arg='["docs/'+binding['nonce']+'.md","polyarb/worker.py"]'
        cmd="python3 -B -c 'from scripts.engine_loop import impact; print(impact("+arg+"))'"
        report=dict(candidate=ticket['sha'],verdict='pass',findings=[],checks=['suite','impact'])
        return ticket,runs,binding,cmd,report

    def test_unchanged_criteria_and_fresh_negative_control_only(self):
        t,r,b,c,report=self.prepare()
        events,_=receipt(c,'True')
        checks=e.review_checks(events,r,binding=b)
        rec=dict(candidate=t['sha'],checks=checks)
        self.assertEqual(e.adjudicate([0]*3,report,t['sha'],rec,t,r)[0],'accepted_unit')
        with self.assertRaises(e.Reject):
            e.adjudicate([0]*3,report,t['sha'],rec,t,[dict(r[0],output='replaced'),r[1]])
        for cmd,out in [(c,'False'),(c,'ordinary'),(c.replace(b['nonce'],'wrong'),'True'),
                        (command('elapsed_credit; print(elapsed_credit(5,5))'),'(5, 0)')]:
            with self.subTest(cmd=cmd,out=out),self.assertRaises(e.Reject):
                e.review_checks(*receipt(cmd,out),binding=b)

    def test_real_failure_overrides_false_approval(self):
        t,r,b,c,report=self.prepare()
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/'scripts').mkdir()
            (d/'scripts/__init__.py').touch()
            (d/'scripts/engine_loop.py').write_text('def impact(paths):return False\n')
            checks=e.review_checks(*receipt(c,'False'),root=d,binding=b)
            rec=dict(candidate=t['sha'],checks=checks)
            phase,result=e.adjudicate([0]*3,report,t['sha'],rec,t,r)
            self.assertEqual(phase,'repair')
            self.assertEqual(result['findings'][0]['actual'],'False')
            self.assertEqual(report['verdict'],'pass')
            e.handoff(t['task'],t['sha'],result,d)
            self.assertEqual(e.load(d/'developer.json')['blockers'][0]['expected'],'True')

    def test_reproduced_clock_contradiction_cannot_be_discarded(self):
        t,r,b,c,report=self.prepare()
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/'polyarb').mkdir()
            (d/'polyarb/__init__.py').touch()
            (d/'polyarb/worker.py').write_text('def elapsed_credit(a,b): return (a,0)\n')
            events,_=receipt(command('elapsed_credit; print(elapsed_credit(8,1))'),'(8, 0)')
            checks=e.review_checks(events,r,root=d,binding=b)
            phase,result=e.adjudicate([0]*3,report,t['sha'],dict(candidate=t['sha'],checks=checks),t,r)
            self.assertEqual(phase,'repair')
            self.assertEqual(result['findings'][0]['expected'],'(0.0, 1)')

    def test_actual_docs_exemption_not_shared_by_dependencies(self):
        self.assertFalse(e.impact(['docs/notes.md']))
        for p in ['SPEC.md','PLAN.md','AGENTS.md','docs/acceptance/x.md','extra.py','data/fixtures.json']:
            self.assertTrue(e.impact(['docs/notes.md',p]))
