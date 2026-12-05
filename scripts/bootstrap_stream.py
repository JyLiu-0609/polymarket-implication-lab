"""Optional installer for hosts whose Python CA bundle differs from system curl.
Uses certificate verification, pinned official PyPI wheels and SHA-256 checks.
No credentials, wallet integration, global installs, or TLS bypass flags.
"""
from pathlib import Path
import hashlib,json,subprocess,sys,venv
ROOT=Path(__file__).resolve().parent.parent
VERSIONS={'setuptools':'84.2.1','wheel':'0.48.0','packaging':'26.4','truststore':'0.10.5','websocket-client':'1.9.2'}

def curl(url):
 return subprocess.run(['curl','--fail','--silent','--show-error','--location','--retry','2','--max-time','40',url],capture_output=True,check=True).stdout

def main():
 env=ROOT/'.venv';cache=ROOT/'runtime/bootstrap-wheels';cache.mkdir(parents=True,exist_ok=True)
 if not (env/'bin/python').exists():
  venv.EnvBuilder(with_pip=True).create(env)
 python=env/'bin/python';files=[]
 for name,version in VERSIONS.items():
  metadata=json.loads(curl('https://pypi.org/pypi/'+name+'/'+version+'/json'))
  entry=next(f for f in metadata['urls'] if f['filename'].endswith('.whl') and 'none-any' in f['filename'])
  path=cache/entry['filename'];expected=entry['digests']['sha256']
  if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
   raw=curl(entry['url'])
   if hashlib.sha256(raw).hexdigest()!=expected:raise RuntimeError('Official PyPI SHA-256 mismatch: '+name)
   path.write_bytes(raw)
  files.append(str(path));print('Verified',path.name,flush=True)
 subprocess.run([str(python),'-m','pip','install','--no-index','--no-deps',*files],check=True)
 subprocess.run([str(python),'-m','pip','install','--no-index','--no-build-isolation','--no-deps','-e',str(ROOT)],check=True)
 print('Ready. Run: source .venv/bin/activate',flush=True)
if __name__=='__main__':main()
