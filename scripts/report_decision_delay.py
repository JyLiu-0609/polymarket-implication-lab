"""Replay sealed local order-book archives and publish a historical research receipt."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.market_catalog import FILE, connection, put
from polyarb.util import digest, load_config
from scripts.summarize_quote_transports import event_timing, fixed_control, frozen_rows, ndjson


METRICS = ('slots','periodic_priced','policy_priced','gained','lost',
           'periodic_positive','policy_positive','triggered_checks')


def verify_archive(path, expected):
    required={'summary.json','rounds.ndjson','metadata.ndjson','lab.sqlite3'}
    tapes={str(p.relative_to(path)) for p in (path/'websocket'/'tape').glob('*.jsonl.gz')}
    if not tapes or set(expected)!=required|tapes:
        raise ValueError('archive manifest does not describe the replay inputs')
    if (path/'lab.sqlite3-wal').is_file() and (path/'lab.sqlite3-wal').stat().st_size:
        raise ValueError('archive has an unsealed write-ahead log')
    for name,checksum in expected.items():
        asset=path/name
        if not asset.resolve().is_relative_to(path.resolve()):
            raise ValueError('archive evidence points outside its source directory')
        with asset.open('rb') as data:
            if hashlib.file_digest(data,'sha256').hexdigest()!=checksum:
                raise ValueError(f'archive input differs from the frozen manifest: {asset.name}')


def report(plan, followup, archives):
    if (set(plan['archives'])!=set(archives) or followup['original_plan']!=digest(plan)
            or followup['depth']!='latest' or not set(followup['delays_ms'])<=set(plan['delays_ms'])-{0}):
        raise ValueError('the follow-up must use the same sealed source and registered delays')
    modes=[(ms,'pinned') for ms in plan['delays_ms']]
    modes.extend((ms,'latest') for ms in followup['delays_ms'])
    archive_rows=[]
    combined={}
    distinct=defaultdict(set)
    for name,path in archives.items():
        expected=plan['archives'][name]
        verify_archive(path,expected['objects'])
        raw=json.loads((path/'summary.json').read_text())
        if raw['ended']!=expected['end'] or raw['planned_seconds']!=expected['planned_seconds']:
            raise ValueError('archive window differs from the frozen window')
        rows=ndjson(path/'rounds.ndjson')
        if expected['kind']=='same_market_control':
            registered_plan=path/'plan.json'
            if hashlib.sha256(registered_plan.read_bytes()).hexdigest()!=followup['same_market_plans'].get(name):
                raise ValueError('original single-market registration differs from its archived version')
            fixed_control(json.loads(registered_plan.read_text()),raw,rows)
        rows=frozen_rows(raw,rows)
        cfg=raw.get('config') or load_config()
        metrics=[]
        for delay,depth in modes:
            replay=event_timing(path,raw,rows,cfg,heldout=True,delay_ms=delay,decision_depth=depth)
            pairs=replay['one_check_policy']['by_pair']
            metrics.append(dict(delay_ms=delay,depth=depth,pairs=pairs,outcomes=replay['event_outcomes'],
                                late_signals_kept_endpoint=replay.get('late_signals_kept_endpoint',0)))
            for pair in pairs:
                scope='same_market' if pair['control'] else 'cross_market'
                key=(scope,delay,depth)
                counts=combined.setdefault(key,Counter())
                counts.update({m:pair[m] for m in METRICS})
                counts['pairs']+=1
                counts['pairs_with_gain']+=bool(pair['gained'])
            gained={(*r['pair'],r['quantity'],r['spend'],r['net_floor']) for r in replay['event_receipts']
                    if not r['periodic_priced'] and 'net_floor' in r
                    and r['status'] in ('positive_conditional_quote','no_positive_size')}
            same={tuple(x['pair']) for x in pairs if x['control']}
            for item in gained:
                scope='same_market' if item[:2] in same else 'cross_market'
                distinct[scope,delay,depth].add(item)
        archive_rows.append(dict(name=name,kind=expected['kind'],end=expected['end'],metrics=metrics))
    rows=[dict(scope=scope,delay_ms=delay,depth=depth,
               distinct_gained_quote_states=len(distinct[scope,delay,depth]),
               **{m:counts[m] for m in (*METRICS,'pairs','pairs_with_gain')})
          for (scope,delay,depth),counts in sorted(combined.items())]
    for scope in ('cross_market','same_market'):
        if len({(row['slots'],row['periodic_priced']) for row in rows if row['scope']==scope})!=1:
            raise ValueError('all runs must preserve the same scheduled denominator')
    return dict(kind='archived_real_quote_timing',frozen_at=plan['registered_at'],
                followup_at=followup['registered_at'],archive_end=max(row['end'] for row in archive_rows),
                source_plan=digest(plan),followup_plan=digest(followup),
                book_requests=0,model_calls=0,rows=rows,archives=archive_rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('followup',type=Path)
    parser.add_argument('--archive',action='append',nargs=2,metavar=('NAME','DIRECTORY'),required=True)
    parser.add_argument('--preview',type=Path,help='Create a new read-only dashboard data directory')
    args=parser.parse_args()
    paths={name:Path(path).resolve() for name,path in args.archive}
    if len(paths)!=len(args.archive):
        parser.error('each archive name must be unique')
    result=report(json.loads(args.plan.read_text()),json.loads(args.followup.read_text()),paths)
    if args.preview:
        preview=args.preview.resolve()
        if any(preview.is_relative_to(path) for path in paths.values()):
            parser.error('use a preview directory outside the source archives')
        preview.mkdir(exist_ok=False)
        with connection(preview/FILE) as index:
            put(index,'decision_delay_replay',result)
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
