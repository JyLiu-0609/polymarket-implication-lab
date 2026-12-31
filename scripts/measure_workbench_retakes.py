"""Prospective local Workbench comparison: initial REST vs one opt-in retake."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


def measure(port, cohort, repeats, seconds, directory):
    directory.mkdir(exist_ok=False)
    base=f'http://127.0.0.1:{port}'
    direct=build_opener(ProxyHandler({}))
    with direct.open(base+'/api/state?mode=live',timeout=5) as response:
        state=json.load(response)
    if not state.get('actions',{}).get('workbench') or state['actions'].get('scan'):
        raise RuntimeError('an isolated read-only Workbench is required')
    plan=dict(plan_epoch=time.time(),cohort=cohort,repeats=repeats,nominal_spacing_seconds=seconds,
              mode='development live paired initial and bounded incremental REST',
              max_extra_batches_per_study=1,code_id=state['deployment'].get('code_id'))
    (directory/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    counts=defaultdict(Counter)
    start=time.monotonic()
    with (directory/'records.ndjson').open('x') as records:
        for index,(a,b) in enumerate(cohort*repeats):
            due=start+index*seconds
            time.sleep(max(0,due-time.monotonic()))
            sent=time.time()
            try:
                request=Request(base+'/api/research/workbench',method='POST',
                    data=json.dumps(dict(mode='live',a=a,b=b,quantity='12',synchronize=True)).encode(),
                    headers={'Origin':base,'X-Lab-Action':'1','Content-Type':'application/json'})
                with direct.open(request,timeout=40) as response:
                    row=json.load(response)
            except HTTPError as error:
                row={'transport_error':f'http_{error.code}'}
            except (URLError, TimeoutError) as error:
                row={'transport_error':type(error).__name__}
            receive=time.time()
            metrics=counts[f'{a}:{b}']
            metrics['studies']+=1
            if 'transport_error' in row:
                metrics['transport_error']+=1
            else:
                watch=row.get('retake',{})
                initial=row.get('initial_quote')
                priced=bool(row.get('result'))
                metrics['initial_priced']+=int(priced and initial is None)
                metrics['final_priced']+=int(priced)
                metrics['recovered']+=int(priced and initial is not None)
                metrics['signal']+=int(watch.get('status')=='synchronized_signal')
                metrics['refreshed']+=int(initial is not None and initial['decided_at']!=row['decided_at'])
                metrics['qualified']+=int(row.get('status')=='positive_conditional_quote')
                metrics['retake:'+(watch.get('status') or 'unavailable')]+=1
                metrics['outcome:'+row.get('reason',row['status'])]+=1
            record=dict(pair=[a,b],requested_at=sent,response_at=receive,study=row)
            records.write(json.dumps(record)+'\n')
            records.flush()
    summary=dict(plan=plan,elapsed_seconds=time.monotonic()-start,results=counts)
    (directory/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    p.add_argument('--port',type=int,required=True)
    p.add_argument('--pair',nargs=2,action='append',required=True)
    p.add_argument('--repeats',type=int,default=3)
    p.add_argument('--seconds',type=int,default=16)
    a=p.parse_args()
    pairs=[tuple(pair) for pair in a.pair]
    if (not 1<=len(set(pairs))==len(pairs)<=4 or not 1<=a.repeats<=5 or not 12<=a.seconds<=60
            or not 1024<=a.port<=65535
            or any(not re.fullmatch(r'[1-9][0-9]{0,15}',m) for pair in pairs for m in pair)):
        p.error('invalid experiment bounds')
    print(json.dumps(measure(a.port,pairs,a.repeats,a.seconds,a.directory),indent=2))
