"""Controller-side replay protocol tests. No role calls or acceptance records."""
import json
import unittest
from scripts import engine_loop as e


class TypedProtocol(unittest.TestCase):
    def setUp(self):
        self.assertTrue(hasattr(e,'typed_execution'), 'shell event summaries cannot bind structured cases')
        self.task = dict(id='integrity',acceptance=['preserve unknown dispositions'])
        self.ticket = dict(task=self.task,sha='a'*40,requirements=e.fingerprint(self.task))
        self.runs = [dict(command=cmd,exit=0,output='unit fixture') for cmd in e.COMMANDS]
        self.binding = e.review_binding(self.ticket,self.runs)
        self.report = dict(candidate=self.ticket['sha'],verdict='pass',checks=['suite','cases'],findings=[],
            cases=[
                dict(target='impact',input_json='"polyarb/pricing.py"',observed_json='{"dependency":true,"control":false}'),
                dict(target='coverage',input_json='"wrong_reviewed_total"',observed_json='{"control":"verified","mutation":"wrong_discovery_coverage"}'),
                dict(target='disposition',input_json='"proven_no_curve"',observed_json='{"control":"verified","mutation":"price_decision_without_curve"}'),
            ])

    def replay(self,results=None):
        from scripts.review_case import execute
        def runner(work,argv):
            _,target,encoded = argv
            values = execute(target,json.loads(encoded))
            if results is not None and target in results:
                values = results[target]
            return dict(exit=0,output=json.dumps(values))
        return e.typed_execution(e.ROOT,self.report,self.binding,runner)

    def test_reproducible_cases_cover_all_required_targets(self):
        replay = self.replay()
        phase,_ = e.typed_adjudicate(self.runs,self.report,self.ticket['sha'],
            dict(candidate=self.ticket['sha'],typed_execution=replay),self.ticket)
        self.assertEqual(phase,'accepted_unit')
        self.assertEqual({case['target'] for case in replay['cases']},set(self.binding['targets']))
        self.report['cases'].pop()
        with self.assertRaises(e.Reject):
            self.replay()

    def test_made_up_output_and_wrong_task_are_rejected(self):
        replay = self.replay()
        other = {**self.ticket,'sha':'b'*40}
        with self.assertRaises(e.Reject):
            e.typed_adjudicate(self.runs,self.report,self.ticket['sha'],
                dict(candidate=self.ticket['sha'],typed_execution=replay),other)
        self.report['cases'][1]['observed_json']='{"control":"verified","mutation":"any nonempty result"}'
        with self.assertRaises(e.Reject):
            self.replay()

    def test_actual_counterexample_becomes_repair_even_if_report_says_pass(self):
        wrong = {'control':'verified','mutation':'verified'}
        self.report['cases'][1]['observed_json']=json.dumps(wrong)
        replay = self.replay({'coverage':wrong})
        phase,effective = e.typed_adjudicate(self.runs,self.report,self.ticket['sha'],
            dict(candidate=self.ticket['sha'],typed_execution=replay),self.ticket)
        self.assertEqual(phase,'repair')
        self.assertEqual(effective['findings'][0]['severity'],'blocker')
        self.assertEqual(self.report['verdict'],'pass')
