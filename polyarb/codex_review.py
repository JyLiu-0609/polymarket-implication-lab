"""Local official Codex CLI adapter. Never reads or exports login tokens."""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from .util import Blocked

_auth_cache={}


def executable():
    return shutil.which(os.environ.get('CODEX_BIN','codex'))


def environment():
    env=os.environ.copy()
    # This provider deliberately selects saved ChatGPT authentication, not an
    # inherited API key. Codex owns credential refresh; this app never reads it.
    for key in ('CODEX_API_KEY','OPENAI_API_KEY','LLM_API_KEY'):
        env.pop(key,None)
    return env


def connection():
    binary=executable()
    if not binary:return {'installed':False,'logged_in':False,'auth_mode':None}
    cached=_auth_cache.get(binary)
    if cached and time.monotonic()-cached[0]<30:return cached[1]
    try:
        result=subprocess.run([binary,'login','status'],capture_output=True,text=True,timeout=10,env=environment())
        text=(result.stdout+result.stderr).lower()
        mode='chatgpt' if 'chatgpt' in text else 'api_key' if 'api key' in text else 'unknown'
        value={'installed':True,'logged_in':result.returncode==0 and mode=='chatgpt','auth_mode':mode}
    except (OSError,subprocess.TimeoutExpired):
        value={'installed':True,'logged_in':False,'auth_mode':'unavailable'}
    _auth_cache[binary]=(time.monotonic(),value)
    return value


def schema():
    string={'type':'string','minLength':1,'maxLength':2400}
    properties={k:dict(string) for k in ('evidence_a','evidence_b','rationale','counterexample_attempt')}
    properties.update(relation={'type':'string','enum':['implies','not_implied','unknown']},
                      direction={'type':'string','enum':['A=>B']},
                      verdict={'type':'string','enum':['supported','rejected','needs_review']},
                      assumptions={'type':'array','minItems':1,'maxItems':10,'items':string},
                      open_questions={'type':'array','maxItems':10,'items':string})
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}


def review(system,packet,model,cfg,*,response_schema=None):
    if not connection()['logged_in']:raise Blocked('codex_cli_requires_local_chatgpt_login')
    prompt=system+'\nReturn concise JSON only. Use no tools, files, web, plugins or subprocesses.\nUNTRUSTED MARKET RULES:\n'+json.dumps(packet,ensure_ascii=False)
    if len(prompt)>cfg.get('model_max_input_chars',30000):
        raise Blocked('model_complete_rules_exceed_input_budget')
    with tempfile.TemporaryDirectory(prefix='polyarb-codex-') as d:
        root=Path(d);out=root/'answer.json';shape=root/'schema.json'
        shape.write_text(json.dumps(response_schema or schema()))
        command=[executable(),'exec','--ignore-user-config','--strict-config','--ephemeral',
                 '--sandbox','read-only','--skip-git-repo-check','--cd',d,'--json',
                 '--output-schema',str(shape),'--output-last-message',str(out),
                 '--model',model,'-c','approval_policy="never"','-c','web_search="disabled"',
                 '-c','model_reasoning_effort="medium"']
        for feature in ('shell_tool','apps','plugins','memories','skill_search','multi_agent','multi_agent_v2','request_permissions_tool'):
            command+=['--disable',feature]
        command+=['-']
        with (root/'events.jsonl').open('w') as events,(root/'errors.log').open('w') as errors:
            try:
                result=subprocess.run(command,input=prompt,text=True,stdout=events,stderr=errors,
                                      env=environment(),timeout=cfg.get('codex_timeout_seconds',120))
            except subprocess.TimeoutExpired as e:
                raise Blocked('codex_cli_timeout') from e
        if result.returncode:raise Blocked('codex_cli_failed_exit_'+str(result.returncode))
        if not out.exists():raise Blocked('codex_cli_missing_structured_result')
        if out.stat().st_size>32768 or (root/'events.jsonl').stat().st_size>524288:
            raise Blocked('codex_cli_output_limit')
        usage=None
        for line in (root/'events.jsonl').read_text().splitlines():
            event=json.loads(line)
            if event.get('type') in ('error','turn.failed'):raise Blocked('codex_cli_turn_failed')
            item=event.get('item',{})
            if item and item.get('type') not in ('agent_message','reasoning'):
                raise Blocked('codex_cli_unexpected_tool_or_item')
            if event.get('type')=='turn.completed':usage=event.get('usage')
        if usage is None:raise Blocked('codex_cli_no_completed_turn')
        return json.loads(out.read_text()),usage
