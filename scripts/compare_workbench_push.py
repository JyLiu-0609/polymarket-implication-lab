"""Run a fixed, read-only comparison through an enabled localhost Workbench."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.certificates import checked_market, require_checked
from polyarb.markets import rule_hash, token
from polyarb.pricing import size_curve
from polyarb.store import Store
from polyarb.util import Blocked, dumps, load_config, utc
from polyarb.workbench import book_pair, public_client
from polyarb.workbench_watch import replay_push, summary, watch_public_pair


PRICEABLE={'no_positive_size','positive_conditional_quote'}


def compare(port, plan):
    cases=plan['cases']
    rounds=plan['rounds']
    ids=[tuple(case['pair']) for case in cases]
    if (not 1<=port<=65535 or not 1<=rounds<=3 or not 1<=len(cases)<=4
            or len(set(ids))!=len(ids)
            or any(len(pair)!=2 or any(not re.fullmatch(r'[1-9][0-9]{0,15}',x) for x in pair) for pair in ids)
            or any(len(case['rules'])!=2 for case in cases)):
        raise ValueError('invalid fixed local comparison')
    endpoint=f'http://127.0.0.1:{port}'
    opener=build_opener(ProxyHandler({}))
    observations=[]
    for number in range(rounds):
        for case in cases:
            a,b=case['pair']
            obs=dict(round=number+1,anchor=case['anchor'],pair=[a,b],requested_at=utc())
            request=Request(endpoint+'/api/research/workbench',method='POST',
                headers={'Content-Type':'application/json','X-Lab-Action':'1','Origin':endpoint},
                data=json.dumps(dict(mode='live',a=a,b=b,quantity='10',synchronize=True,compare_push=True)).encode())
            try:
                with opener.open(request,timeout=42) as response:
                    row=json.load(response)
                observed=[rule_hash(row['markets'][mid]) if mid in row['markets'] else None for mid in (a,b)]
                retake=row.get('retake') or {}
                study=row.get('push_study') or {}
                obs.update(id=row['id'],rule_pins=observed==case['rules'],status=row.get('reason') or row['status'],
                    stage=retake.get('status'),last_gate=retake.get('last_gate'),frames=retake.get('frames'),
                    compare_at=retake.get('observed_at'),rest_decided_at=row.get('decided_at'),
                    rest_initial_failure=row.get('initial_quote',{}).get('reason'),
                    push=study.get('decision') or retake.get('push_study_gate'),push_best=study.get('best'),
                    saved_comparison_requested=row.get('push_comparison_requested') is True)
            except HTTPError as error:
                obs['status']=f'http_{error.code}'
            except (URLError,TimeoutError,ValueError,KeyError) as error:
                obs['status']=type(error).__name__
            observations.append(obs)
            if number!=rounds-1 or case is not cases[-1]:
                time.sleep(6)
    paired=[o for o in observations if o.get('rule_pins') and o.get('stage')=='synchronized_signal' and o.get('push')]
    return dict(study=plan['study'],planned=rounds*len(cases),received=len(observations),
                frozen_rules=sum(o.get('rule_pins',False) for o in observations),
                observed_stages=Counter(o.get('stage') or 'no_watch' for o in observations),
                quote_outcomes=Counter(o['status'] for o in observations),
                paired=len(paired),push_priceable=sum(o['push'] in PRICEABLE for o in paired),
                rest_priceable=sum(o['status'] in PRICEABLE for o in paired),rows=observations)


def technical_control(plan, stop_directory):
    """One same-condition sanity control, separate from the Workbench sample."""
    if not (stop_directory/'lab.sqlite3').is_file():
        raise ValueError('expected an existing collector STOP source')
    source=Store.readonly(stop_directory)
    stop=lambda:source.get('control','emergency_stop',False)
    cfg=load_config()
    client=public_client(cfg)
    row={'plan':plan,'started_at':utc(),'rest_attempts':0}
    try:
        if stop():
            raise Blocked('emergency_stop')
        market=checked_market(client,plan['market'],expected=plan['rule'])
        require_checked(market,time.time(),cfg)
        row['market']=market
        sides=((market,'no'),(market,'yes'))
        ids=[token(m,side) for m,side in sides]
        initial,errors=client.books(ids,fallback=False)
        row['rest_attempts']+=1
        book_pair(row,sides,ids,initial,errors,time.time())
        row['signal']=watch_public_pair(sides,initial,cfg,stopped=stop,retain_trace=True)
        trace=row['signal'].pop('push_trace',None)
        if row['signal']['status']=='synchronized_signal' and not stop():
            if trace is not None:
                row['push']=replay_push(sides,initial,row['signal'],trace,cfg,'10')
            confirmed,errors=client.books(ids,fallback=False)
            row['rest_attempts']+=1
            row['confirmation']={}
            now=time.time()
            legs=book_pair(row['confirmation'],sides,ids,confirmed,errors,now)
            require_checked(market,now,cfg)
            curve=size_curve(market,market,*legs,now,cfg)
            row.update(rest_result=curve['decision'],rest_best=summary(curve['best']))
    except Blocked as error:
        row['reason']=str(error)
    finally:
        row['finished_at']=utc()
    return row


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--port',type=int)
    mode.add_argument('--control-stop-dir',type=Path)
    parser.add_argument('plan',type=Path)
    args=parser.parse_args()
    plan=json.loads(args.plan.read_text())
    result=(compare(args.port,plan) if args.port is not None else technical_control(plan,args.control_stop_dir))
    print(dumps(result,indent=2))
