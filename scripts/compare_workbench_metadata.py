"""Compare Gamma admission reads without asking the order book for any quote."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.markets import rule_hash
from polyarb.store import Store
from polyarb.util import load_config, utc
from polyarb.workbench import public_client, read_market_rules


def compare(plan,stop_path):
    if not (stop_path/'lab.sqlite3').is_file():
        raise ValueError('existing collector STOP store required')
    if not 1<=plan['rounds']<=3 or not 1<=len(plan['cases'])<=4:
        raise ValueError('invalid metadata observation budget')
    source=Store.readonly(stop_path)
    def stopped():
        return source.get('control','emergency_stop',False)
    cfg=load_config()
    results=[]
    for i in range(plan['rounds']):
        for j,case in enumerate(plan['cases']):
            order=('individual','batched') if (i+j)%2==0 else ('batched','individual')
            for arm in order:
                t=time.monotonic()
                arm_row=dict(round=i+1,pair=case['pair'],started_at=utc(),arm=arm)
                if stopped():
                    results.append({**arm_row,'stopped':True,'reads':[],'rule_pins_match':False})
                    continue
                client=public_client(cfg,stopped=stopped)
                if arm=='individual':
                    client.http.disable_recovery()
                markets,errors=read_market_rules(client,case['pair'],batch=arm=='batched')
                arm_row.update(elapsed_seconds=round(time.monotonic()-t,3),
                    rule_pins_match=[rule_hash(markets[mid]) if mid in markets else None
                                     for mid in case['pair']]==case['rules'],
                    complete_markets=len(markets),missing_markets=sorted(errors),
                    reads=client.http.metadata_reads)
                results.append(arm_row)
    counts={}
    for name in ('individual','batched'):
        selected=[r for r in results if r['arm']==name]
        attempts=[a for row in selected for a in row['reads']]
        counts[name]=dict(studies=len(selected),complete=sum(r['rule_pins_match'] for r in selected),
            gamma_calls=len(attempts),retries=sum(a['attempt']==2 for a in attempts),
            states=Counter(a['state'] for a in attempts))
    return dict(scope='public metadata only',book_calls=0,model_calls=0,
                arms=counts,observations=results)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('stop_source',type=Path)
    args=parser.parse_args()
    print(json.dumps(compare(json.loads(args.plan.read_text()),args.stop_source),indent=2))
