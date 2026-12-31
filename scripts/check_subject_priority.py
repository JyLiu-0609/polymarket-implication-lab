"""Replay a fixed, offline reviewer allocation. No model, trading or network."""
from collections import Counter
from pathlib import Path
import argparse
import json
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.check_queue_capacity import anonymize, check_projection, group_ids
from scripts.review_queue_cases import shared_subject_cue
from polyarb.logic import deterministic_review
from polyarb.util import digest, epoch
from polyarb.audit import retrieve
from polyarb.markets import rule_hash

REPORT=ROOT/'docs/acceptance/orbit-subject-priority-2026-12-26.json'


def choose(rows, order, occupied, limit):
    used=set(occupied)
    bundle=[]
    for i in order:
        group=rows[i][2]
        if group and used.isdisjoint(group):
            bundle.append(i)
            used.update(group)
            if len(bundle)==limit:
                break
    return bundle


def allocate(data, flags, budget, previous):
    rows,prior=data['rows'],set(data['prior'])
    if not (budget>0 and 0<previous<=len(rows)) or not flags<=set(range(len(rows))):
        raise ValueError('invalid allocation inputs')
    # Recreate both previously examined sets, including their fallback order.
    earlier=choose(rows,range(len(rows)),prior,previous)
    missing=previous-len(earlier)
    if missing:
        earlier.extend([i for i in range(len(rows)) if i not in earlier][:missing])
    development={k for i in earlier+list(range(previous)) for k in rows[i][2]}
    unseen=[i for i,row in enumerate(rows) if row[2] and development.isdisjoint(row[2])]
    pool=[i for i in unseen if prior.isdisjoint(rows[i][2])]
    control=choose(rows,pool,(),budget)
    candidate=choose(rows,sorted(pool,key=lambda i:i in flags),(),budget)
    if len(control)!=len(candidate):
        raise ValueError('unequal sample size')
    def describe(ids):
        return dict(selected=ids,slots=len(ids),flags=sum(i in flags for i in ids),
                    pairs=len({tuple(sorted(rows[i][:2])) for i in ids}),
                    event_ids=len({e for i in ids for e in rows[i][2]}))
    return dict(excluded_event_ids=len(development),remaining=len(unseen),eligible=len(pool),
                pool_flags=sorted(flags.intersection(pool)),control=describe(control),
                deferred=describe(candidate),overlap=len(set(control)&set(candidate)))


def score(data, selected, source):
    # Only read verdicts after both arms are fixed. All flagged directions
    # are checked separately, never counted as extra research slots.
    markets,rows=source['universe'],source['rows']
    def run(indices):
        result=Counter()
        for i in indices:
            row=rows[i]
            a,b=(markets[row[k]] for k in ('a','b'))
            verdict=deterministic_review(a,b,source['at'])
            result[(verdict['status'],verdict['reason'])]+=1
        return [dict(status=k[0],reason=k[1],count=n) for k,n in sorted(result.items())]
    a,b=(set(selected[k]['selected']) for k in ('control','deferred'))
    flags=selected['pool_flags']
    return dict(control=run(sorted(a)),deferred=run(sorted(b)),gained=run(sorted(b-a)),
                lost=run(sorted(a-b)),flag_audit=run(flags),
                flag_event_ids=len({e for i in flags for e in data['rows'][i][2]}))


def run_study(data,previous,source):
    if anonymize(source)!=data:
        raise ValueError('different queue input')
    flags={i for i,row in enumerate(source['rows'])
           if shared_subject_cue(*(source['universe'][row[k]] for k in ('a','b')))}
    allocation=allocate(data,flags,48,previous)
    return dict(projection=digest(data),allocation=allocation,results=score(data,allocation,source))


def history_index(plan,result,at):
    """Retain only earlier recorded attempts. Plans alone are insufficient."""
    if not epoch(result['ended_at']) < at:
        raise ValueError('later study cannot establish earlier exposure')
    index={}
    for case in plan['cases']:
        pair=tuple(case['pair'])
        attempts=result['pairs'][':'.join(pair)]['scheduled_attempts']
        if type(attempts) is int and attempts>0:
            index[pair]=(case['event'],case['rules'],attempts)
    return index


def direction_audit(source,prior_study):
    """Post-hoc diagnostic, separate from the equal-budget review arms."""
    markets=source['universe']
    ranked,_=retrieve(list(markets.values()),{},templates=True)
    strict={(r['a'],r['b']):r['retrieval'] for r in ranked if r['priority']<=0}
    original={(r['a'],r['b']) for r in source['rows']}
    added={(b,a) for a,b in original}-original
    verdicts={'original':Counter(),'extra_reverse':Counter()}
    groups=set()
    incomplete=Counter()
    matched=[]
    templates=Counter()
    for direction in sorted(original|added):
        a,b=(markets[k] for k in direction)
        status=deterministic_review(a,b,source['at'])['status']
        arm='original' if direction in original else 'extra_reverse'
        verdicts[arm][status]+=1
        if status!='proven':
            continue
        templates[strict.get(direction,'outside_template_retrieval')]+=1
        group=group_ids(dict(zip('ab',direction)),markets)
        if not group:
            incomplete[arm]+=1
            continue
        groups.update(group)
        if direction in prior_study:
            event,versions,n=prior_study[direction]
            if group=={event} and [rule_hash(a),rule_hash(b)]==versions:
                matched.append(dict(pair=list(direction),event=event,attempts=n))
    outside=groups-set(source['prior'])
    study_events={entry[0] for entry in prior_study.values()}
    return dict(verdicts=verdicts,template_proofs=templates,pairs=len((original|added))//2,
                proven_event_ids=len(groups),incomplete_proofs=sum(incomplete.values()),
                outside_group_index=len(outside),outside_both=len(outside-study_events),
                exact_prior_directions=matched)


def with_prior_study(source):
    folder=ROOT/'docs/acceptance'
    plan,result=(json.loads((folder/f'orbit-v1-shadow-S1-{part}.json').read_text())
                 for part in ('plan','result'))
    return direction_audit(source,history_index(plan,result,source['at']))


def inputs():
    original=json.loads((ROOT/'docs/acceptance/orbit-queue-coverage-2026-12-26.json').read_text())['allocation']
    data=json.loads((ROOT/'data/orbit-queue-projection-2026-12-26.json').read_text())
    check_projection(data,original)
    return data,original['plan']['budget']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,help='sealed local snapshot for cue and verdict replay')
    args=parser.parse_args()
    data,previous=inputs()
    receipt=json.loads(REPORT.read_text())
    study=receipt['study']
    result=study['allocation']
    if (digest(receipt['plan'])!='3c34d566786b2516e6ca9b9db3bb47e54ff141efb363b6b6b247c61d852b0592'
            or digest(data)!=study['projection'] or receipt['plan']['budget']!=48
            or allocate(data,set(result['pool_flags']),48,previous)!=result):
        raise ValueError('different selection')
    print('PASS anonymous selection conditional on recorded flags')
    if args.source:
        source=json.loads(args.source.read_text())
        if run_study(data,previous,source)!=study:
            raise ValueError('cue or verdict changed')
        print('PASS both complete rule arms and all flagged directions')
        if with_prior_study(source)!=receipt['post_hoc']:
            raise ValueError('direction or prior evidence changed')
        print('PASS reverse-direction audit and historical exposure cross-check')


if __name__=='__main__':
    main()
