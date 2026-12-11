import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from polyarb.audit import Reviewer
from polyarb.store import Store
from polyarb.util import load_config
from polyarb import codex_review


class CodexReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(self.tmp.name);self.cfg={**load_config(),'model_call_limit':1}
        codex_review._auth_cache.clear()
        self.a={'id':'a','description':'A text','question':'A'}
        self.b={'id':'b','description':'B text','question':'B'}
        self.answer={'direction':'A=>B','relation':'implies','verdict':'supported',
                     'evidence_a':'A text','evidence_b':'B text','rationale':'rules',
                     'assumptions':['normal binary'],'counterexample_attempt':'attempt','open_questions':[]}

    def fake(self,command,**kw):
        if command[-2:]==['login','status']:
            return subprocess.CompletedProcess(command,0,'Logged in using ChatGPT','')
        self.command=command;self.env=kw['env'];self.prompt=kw['input'];self.invocations+=1
        Path(command[command.index('--output-last-message')+1]).write_text(json.dumps(self.answer))
        item={'type':'item.completed','item':{'type':self.item_type,'text':'answer'}}
        kw['stdout'].write(json.dumps(item)+'\n'+json.dumps({'type':'turn.completed','usage':{'input_tokens':20,'output_tokens':30}}))
        return subprocess.CompletedProcess(command,0)

    def context(self):
        self.invocations=0;self.item_type='agent_message'
        return patch.dict(os.environ,{'LLM_PROVIDER':'codex_cli','LLM_MODEL':'test-model',
                     'CODEX_API_KEY':'private-test','OPENAI_API_KEY':'private-test','LLM_API_KEY':'private-test'})

    def test_local_auth_structured_result_cache_and_bounds(self):
        with self.context(),patch('polyarb.codex_review.executable',return_value='/codex'),patch('polyarb.codex_review.subprocess.run',side_effect=self.fake):
            reviewer=Reviewer(None,self.s,self.cfg)
            self.assertTrue(reviewer.status()['configured'])
            self.assertIsNone(reviewer.status()['max_output_tokens'])
            result=reviewer.review(self.a,self.b,1)
            self.assertEqual(result['status'],'needs_human_review')
            self.assertEqual(reviewer.status()['mode'],'configured_review_succeeded')
            self.assertTrue(reviewer.review(self.a,self.b,1)['cache_hit'])
            self.assertEqual(self.invocations,1)
            blocked=reviewer.review({**self.a,'question':'changed'},self.b,1)
            self.assertEqual(blocked['reason'],'model_budget_exhausted')
        for key in ('CODEX_API_KEY','OPENAI_API_KEY','LLM_API_KEY'):self.assertNotIn(key,self.env)
        for flag in ('--ignore-user-config','--ephemeral','--output-schema','--sandbox'):self.assertIn(flag,self.command)
        self.assertIn('shell_tool',self.command);self.assertIn('read-only',self.command)
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox',self.command)
        self.assertNotIn('private-test',self.prompt)

    def test_tool_use_or_invented_quotes_never_enter_review_cache(self):
        with self.context(),patch('polyarb.codex_review.executable',return_value='/codex'),patch('polyarb.codex_review.subprocess.run',side_effect=self.fake):
            self.item_type='command_execution'
            r=Reviewer(None,self.s,self.cfg).review(self.a,self.b,1)
            self.assertEqual(r['status'],'needs_review');self.assertIn('unexpected_tool',r['model_error'])
            self.item_type='agent_message';self.answer['evidence_a']='invented evidence'
            r=Reviewer(None,self.s,self.cfg).review(self.a,self.b,1)
            self.assertEqual(r['status'],'needs_review');self.assertEqual(self.s.all('audit'),[])

    def test_demo_never_starts_cli_or_uses_login(self):
        with self.context(),patch('polyarb.codex_review.connection',side_effect=AssertionError('offline login probe')):
            self.assertFalse(Reviewer(None,self.s,self.cfg,allow_live=False).status()['configured'])

    def test_api_key_login_is_not_silently_used_as_chatgpt_subscription(self):
        with self.context(),patch('polyarb.codex_review.executable',return_value='/codex'),patch('polyarb.codex_review.subprocess.run',return_value=subprocess.CompletedProcess([],0,'Logged in using API key','')):
            self.assertFalse(Reviewer(None,self.s,self.cfg).status()['configured'])

    def test_oversized_complete_rules_are_blocked_instead_of_truncated(self):
        with self.context(),patch('polyarb.codex_review.executable',return_value='/codex'),patch('polyarb.codex_review.subprocess.run',side_effect=self.fake):
            r=Reviewer(None,self.s,{**self.cfg,'model_max_input_chars':1}).review(self.a,self.b,1)
            self.assertEqual(r['model_error'],'model_complete_rules_exceed_input_budget')
            self.assertEqual(self.invocations,0)

    def test_timeout_does_not_cache_a_model_verdict(self):
        def process(command,**kw):
            if command[-2:]==['login','status']:return self.fake(command,**kw)
            raise subprocess.TimeoutExpired(command,120)
        with self.context(),patch('polyarb.codex_review.executable',return_value='/codex'),patch('polyarb.codex_review.subprocess.run',side_effect=process):
            r=Reviewer(None,self.s,self.cfg).review(self.a,self.b,1)
            self.assertEqual(r['model_error'],'codex_cli_timeout');self.assertEqual(self.s.all('audit'),[])
