"""Reproduce a component search locally. No downloads, price requests, or write access."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.audit import retrieve
from polyarb.breadth import vocabulary
from polyarb.components import scan, verify_file
from polyarb.coverage import events
from polyarb.market_catalog import connection, unpack
from polyarb.util import Blocked, digest, dumps, load_config


def compare(db,expected=None):
    source=digest([[r['id'],r['title'],r['status'],sha256(r['body']).hexdigest()]
                   for r in db.execute('SELECT id,title,status,body FROM markets ORDER BY id')])
    if expected and expected!=source:
        raise Blocked('different_component_index')
    results,scope=scan(db)
    scope.pop('read_at')
    if scope['invalid'] or any(len(c['links'])!=c['matched'] for _,c,_ in results):
        raise Blocked('incomplete_component_scope')
    if scope['scanned']>5000:
        raise Blocked('component_comparison_limit')
    active=[unpack(r) for r in db.execute("SELECT body FROM markets WHERE status='eligible' ORDER BY id")]
    ranked,_=retrieve(active,load_config(),templates=True)
    control={(r['a'],r['b']) for r in ranked}
    pair=lambda a,b:tuple(sorted((a,b)))
    archived=set()
    for row in db.execute('SELECT body FROM nominations'):
        a,b=json.loads(row['body'])['markets']
        archived.add(pair(a['id'],b['id']))
    output=[]
    for row,card,_ in results:
        a=unpack(row)
        for hit in card['links']:
            b=hit['market']
            key=a['id'],b['id']
            output.append(dict(a=a['id'],b=b['id'],event_ids=sorted(events(a)|events(b)),
                clause=hit['index'],operator=card['operator'],state=hit['state'],
                assessment=hit['note']['case'] if hit['note'] else None,
                common_title_terms=len(vocabulary(a['question'])&vocabulary(b['question'])),
                in_control=key in control,reverse_in_control=key[::-1] in control,
                in_archive=pair(*key) in archived))
    # A negative parent requires NO+NO. Do not count it as a missed implication.
    both=[v for v in output if not (v['in_control'] or v['reverse_in_control'])]
    def counts(rows):
        return dict(pairs=len(rows),no_shared_title_terms=sum(not v['common_title_terms'] for v in rows),
                    distinct_parent_clauses=len({(v['a'],v['clause']) for v in rows}),
                    by_operator=dict(Counter(v['operator'] for v in rows)),
                    by_state=dict(Counter(v['state'] for v in rows)),
                    in_archive=sum(v['in_archive'] for v in rows))
    return dict(catalog=source,scope=scope,control_directions=len(control),all_links=counts(output),
                absent_both_orders=counts(both),cases=output)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('catalog',type=Path)
    p.add_argument('--expected')
    p.add_argument('--document',action='append',nargs=2,metavar=('MARKET_ID','LOCAL_PDF'),default=[])
    a=p.parse_args()
    try:
        files={mid:verify_file(mid,Path(path)) for mid,path in a.document}
        with connection(a.catalog,readonly=True) as db:
            result=compare(db,a.expected)
        print(dumps(dict(result,checked_files=files),indent=2,sort_keys=True))
    except (Blocked,ValueError,OSError) as e:
        p.error(str(e) if isinstance(e,Blocked) else 'invalid_component_input')


if __name__=='__main__':
    main()
