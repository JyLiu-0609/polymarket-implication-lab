"""Run four public offline entry points from source and a wheel in a clean venv."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import venv

root = Path(__file__).resolve().parents[1]


def run(cmd, cwd):
    env = {k:v for k,v in os.environ.items() if not k.startswith(('PYTHON','POLYARB','LLM_'))}
    return subprocess.run(cmd,cwd=cwd,check=True,env=env,text=True,stdout=subprocess.PIPE).stdout


def exercise(prefix,cwd,data):
    base = [*prefix, '--data-dir',str(data)]
    outputs = []
    for cmd in ('demo','replay-live','forward replay','discovery replay'):
        result = json.loads(run([*base,*cmd.split()],cwd))
        if cmd=='demo':
            result.pop('duration_seconds',None)
            result.pop('ai',None)
        outputs.append(result)
    out = data/'demo.json'
    run([*base,'export','--demo','--out',str(out)],cwd)
    checks = json.loads(run([*base,'verify-export',str(out)],cwd))
    if not checks['verified_curves'] or checks['cash_checks']!=2:
        raise AssertionError(checks)
    return outputs


with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    src = d/'source'
    src.mkdir()
    for name in ('pyproject.toml','LICENSE','README.md'):
        shutil.copy(root/name,src/name)
    shutil.copytree(root/'polyarb',src/'polyarb',ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(root/'data',src/'data')
    run([sys.executable,'-m','pip','wheel','--no-deps','--no-index','--no-cache-dir',
         '--no-build-isolation','-w',str(d),'.'],src)
    venv.create(d/'clean',with_pip=True)
    binary = d/'clean'/('Scripts' if os.name=='nt' else 'bin')
    run([str(binary/'python'),'-m','pip','install','--no-index','--no-deps',str(next(d.glob('*.whl')))],d)
    before = exercise([sys.executable,'-m','polyarb'],src,d/'src-data')
    after = exercise([str(binary/'polyarb')],d,d/'installed-data')
    for label,a,b in zip(('demo','replay-live','forward','discovery'),before,after):
        if a!=b:
            raise AssertionError(f'{label} differs between source and installed package')
        print('PASS',label)
    print('PASS offline export and independent replay on both installations')
