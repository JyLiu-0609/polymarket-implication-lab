"""Check the public Git index without printing file content or secrets."""
import pathlib,re,subprocess,sys
root=pathlib.Path(__file__).resolve().parent.parent
files=subprocess.run(['git','ls-files','-z'],cwd=root,capture_output=True,check=True).stdout.decode().split('\0')
patterns=[re.compile(rb'gh[pousr]_[A-Za-z0-9]{20,}'),re.compile(rb'sk-[A-Za-z0-9_-]{24,}'),
          re.compile(rb'-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----')]
errors=[];checked=0
for name in filter(None,files):
 p=root/name
 if p.match('orbit-cost-*.json') or p.match('orbit-follow-*.json.gz') or p.match('orbit-follow-*.html') or name.startswith(('runtime/','local/','.venv/')) or name=='.env' or (name.startswith('.env.') and name!='.env.example'):
  errors.append(name+':private_path_in_index');continue
 if not p.is_file():continue
 raw=p.read_bytes();checked+=1
 if len(raw)>2*1024*1024:errors.append(name+':oversized_public_artifact')
 if any(r.search(raw) for r in patterns):errors.append(name+':possible_secret')
if not checked:errors.append('no_indexed_files_to_check')
if errors:
 print('\n'.join(errors));sys.exit(1)
print(f'Checked {checked} indexed files: no excluded paths, oversized files or recognized secret formats.')
