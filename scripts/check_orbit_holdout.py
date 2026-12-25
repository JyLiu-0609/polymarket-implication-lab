"""Screen a frozen catalog for a new matched quote study without contacting markets."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from itertools import permutations
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.coverage import events, sector
from polyarb.expanded import predicate
from polyarb.logic import deterministic_review
from polyarb.markets import eligibility, rule_hash
from polyarb.thresholds import observation
from polyarb.trial_rule_approval import proposal_id
from polyarb.store import Store
from polyarb.workbench import History
from scripts.summarize_quote_transports import fixed_control, frozen_rows
from polyarb.util import Blocked, digest, epoch, load_config, utc


def report_coverage(reports,rules,metadata,cutoff):
    archived=defaultdict(set)
    archives=[]
    for name,rows in metadata:
        for row in rows:
            if epoch(row['received_at'])>cutoff:
                raise ValueError('prior metadata is after the candidate cutoff')
            for mid,market in row['markets'].items():
                if isinstance(market,str):
                    continue  # An explicit failed rule read carries no event mapping.
                if str(market.get('id'))!=mid:
                    raise ValueError('prior metadata identity mismatch')
                archived[mid].update(events(market))
        archives.append(dict(source=name,sha256=digest(rows),receipts=len(rows)))
    market_ids,prior_events,sources=set(),set(),[]
    for name,report in reports:
        pairs=set()
        for row in report['strata']:
            pair=row['pair']
            observations=row['stats']['observations']
            if (not isinstance(pair,list) or len(pair)!=2
                    or any(not isinstance(mid,str) or not re.fullmatch('[1-9][0-9]{0,15}',mid) for mid in pair)
                    or type(observations) is not int or observations<0):
                raise ValueError('invalid prior quote stratum')
            if observations:
                pairs.add(tuple(sorted(pair)))
        markets={mid for pair in pairs for mid in pair}
        market_ids.update(markets)
        mapped={event for mid in markets for event in events(rules.get(mid,{}))|archived[mid]}
        prior_events.update(mapped)
        sources.append(dict(source=name,sha256=digest(report),observed_pairs=len(pairs),
                            events=sorted(mapped),pairs=[list(pair) for pair in sorted(pairs)]))
    mapping={mid:sorted(events(rules.get(mid,{}))|archived[mid]) for mid in sorted(market_ids)}
    return dict(sources=sources,archives=archives,events=sorted(prior_events),market_events=mapping,
                unmapped_market_ids=[mid for mid,ids in mapping.items() if not ids])



def workbench_observations(rows, cutoff):
    """Only local live quote attempts, including empty or rejected book replies."""
    attempts=Counter()
    receipts=[]
    for row in rows:
        source=row.get('source')
        if source not in ('live_public_market_metadata','live_public_market_metadata_and_books'):
            raise ValueError('unknown Workbench source in history')
        if epoch(row['finished_at'])>cutoff:
            continue
        initial=(row.get('initial_quote') or {}).get('decided_at')
        stamps=[stamp for stamp in (initial,row.get('decided_at')) if stamp]
        if not stamps:
            continue
        if row.get('rules_only') or source!='live_public_market_metadata_and_books':
            raise ValueError('rules-only Workbench study claims a book request')
        at=min(stamps,key=epoch)
        if not epoch(row['started_at'])<=epoch(at)<=epoch(row['finished_at']):
            raise ValueError('Workbench quote time outside its study')
        pair=tuple(sorted(row[key] for key in ('a','b')))
        attempts[pair]+=1
        receipts.append(dict(received_at=at,markets={mid:row['markets'][mid] for mid in pair
                                                   if mid in row['markets']}))
    return dict(strata=[dict(pair=list(pair),stats=dict(observations=count))
                        for pair,count in sorted(attempts.items())]),receipts


def control_observations(directory, cutoff):
    """Reuse the fixed-slot verifier before using a completed control archive."""
    plan=json.loads((directory/'plan.json').read_text())
    report=json.loads((directory/'summary.json').read_text())
    if not report.get('ended') or epoch(report['ended'])>cutoff:
        raise ValueError('control is active or after candidate cutoff')
    rows=[json.loads(line) for line in (directory/'rounds.ndjson').read_text().splitlines()]
    fixed_control(plan,report,rows)
    if rows and len(frozen_rows(report,rows))!=len(rows):
        raise ValueError('control contains records outside its frozen clocks')
    counts=Counter(tuple(row['pair']) for row in rows
                   if 'ages' in row['results']['rest'] or 'ages' in row['results']['websocket']
                   or row['results']['rest']['status']=='book_unavailable')
    archive=[json.loads(line) for line in (directory/'metadata.ndjson').read_text().splitlines()]
    return dict(strata=[dict(pair=list(pair),stats=dict(observations=count))
                        for pair,count in sorted(counts.items())]),archive


def history_rows(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('missing or indirect Workbench history')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        return [json.loads(raw) for raw, in db.execute('SELECT body FROM samples ORDER BY seq')]



def scoped_histories(root, names):
    """Freeze the archive set. New previews must not change the historical screen."""
    if not names or len(set(names))!=len(names):
        raise ValueError('an explicit, distinct Workbench archive list is required')
    files={}
    for name in sorted(names):
        relative=Path(name)
        path=root/relative
        if (relative.is_absolute() or '..' in relative.parts or relative.name!='workbench.sqlite3'
                or path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file()):
            raise ValueError('Workbench history outside the selected tree or missing')
        files[name]=path
    return files


def quote_events(source):
    with Store.readonly(source).connect() as db:
        return {event for key, in db.execute('SELECT family FROM quoted_groups')
                if key.startswith('events:') for event in key[7:].split(',') if event}


def review_candidates(cases, rules, cutoff, reports, metadata, quoted, *, reserved=()):
    """Prepare exact saved research leads. The screen carries no approval."""
    as_of=epoch(cutoff)
    coverage=report_coverage(reports,rules,metadata,as_of)
    control_ids,cross_ids=set(),set()
    for source in coverage['sources']:
        for a,b in source['pairs']:
            (control_ids if a==b else cross_ids).update((a,b))
    observed=coverage['market_events']
    controlled={event for mid in control_ids for event in observed[mid]}
    cross={event for mid in cross_ids for event in observed[mid]}
    candidates=[]
    distinct=set()
    occupied_events=set()
    for case,row in cases:
        pair=case['pair']
        if (pair!=[row['a'],row['b']] or pair[0]==pair[1] or row['id']!=case['study']
                or epoch(row['finished_at'])>as_of or tuple(pair) in distinct):
            raise ValueError('candidate does not match the reviewed observation')
        distinct.add(tuple(pair))
        markets=[row['markets'][mid] for mid in pair]
        ids=set().union(*(events(m) for m in markets))
        anchors=set(case['equivalent_events'])
        if any(str(m['id'])!=mid for mid,m in zip(pair,markets)) or not ids or not ids<=anchors:
            raise ValueError('review roster omits a market event or has mismatched evidence')
        if anchors&occupied_events:
            raise ValueError('review roster repeats a declared event family')
        occupied_events.update(anchors)
        if set(pair)&cross_ids or anchors&cross:
            history='prior_cross_market_quote'
        elif set(pair)&control_ids or anchors&controlled:
            history='prior_same_market_control'
        elif anchors & quoted:
            history='prior_collector_quote'
        elif anchors.intersection(reserved):
            history='prior_study_enrollment'
        elif not reports or coverage['unmapped_market_ids']:
            history='incomplete_history_mapping'
        else:
            history='no_evidence_of_prior_quote_in_supplied_sources'
        review=row.get('review') or {}
        status=review.get('status','rule_evidence_missing')
        try:
            proposal=proposal_id(review)
        except Blocked:
            proposal=None
        candidates.append(dict(name=case['name'],topic=case['topic'],pair=pair,
            events=sorted(ids),declared_equivalent_events=sorted(anchors),
            study=row['id'],rule_versions=[rule_hash(m) for m in markets],rule_checked_at=row['finished_at'],
            rule_status=status,rule_reason=row.get('reason') or review.get('reason'),
            history=history,proposal=proposal,rule_evaluator_version=row.get('code_id'),
            independent_review='pending',eligible_for_pricing_trial=False))
    counts=Counter(row['history'] for row in candidates)
    counts['history_clear_pending_review']=sum(row['history']=='no_evidence_of_prior_quote_in_supplied_sources'
        and row['proposal'] is not None for row in candidates)
    counts['eligible_for_pricing_trial']=0
    return dict(as_of=utc(as_of),declared_family_mapping='operator supplied; requires independent review',
        candidates=candidates,counts=dict(counts),history_sources=coverage,
        books_requested=0,model_calls=0)


def readiness(data, expected_digest, prior_plans, *, prior_reports=(), prior_metadata=(), strict_history=False):
    if digest(data)!=expected_digest:
        raise ValueError('catalog differs from the frozen input')
    if not prior_plans:
        raise ValueError('include earlier study plans when screening an existing project')
    study_events={c['event'] for plan in prior_plans for c in plan['cases']}
    study_ids={mid for plan in prior_plans for c in plan['cases'] for mid in c['pair']}
    coverage=report_coverage(prior_reports,data['rules'],prior_metadata,data['at'])
    if strict_history and (not prior_reports or coverage['unmapped_market_ids']):
        raise ValueError('prior reports missing or contain unmapped market IDs')
    study_events.update(coverage['events'])
    study_ids.update(coverage['market_events'])
    quoted=set(data['prev'])
    seen=set(data['excluded'])
    cfg=load_config()
    groups=defaultdict(dict)
    recognized=set()
    for mid,m in data['rules'].items():
        members=events(m)
        if len(members)!=1 or sector(m) in ('crypto','sports','unknown'):
            continue
        try:
            eligibility(m,data['at'],cfg)
            spec, obs=predicate(m),observation(m)
        except (Blocked,TypeError,ValueError,KeyError):
            continue
        if not spec and not obs:
            continue
        recognized.add(mid)
        event=next(iter(members))
        if spec:
            groups[event,'predicate',spec.group][mid]=m
        if obs:
            groups[event,'observation',obs[0]][mid]=m
    results=[]
    distinct=set()
    counts=Counter(groups_with_two_or_more_rules=0,in_collector_quote_history=0,
                   in_prior_study=0,excluded_by_frozen_catalog=0,eligible_to_consider_for_freeze=0)
    for (event,_,_),members in sorted(groups.items()):
        if len(members)<2:
            continue
        counts['groups_with_two_or_more_rules']+=1
        if event in distinct:
            continue
        for left,right in permutations(sorted(members),2):
            a,b=members[left],members[right]
            verdict=deterministic_review(a,b,data['at'])
            if verdict['status']!='proven':
                continue
            distinct.add(event)
            if event in quoted:
                state='in_collector_quote_history'
            elif event in study_events or study_ids.intersection(members):
                state='in_prior_study'
            elif event in seen:
                state='excluded_by_frozen_catalog'
            else:
                state='eligible_to_consider_for_freeze'
            counts[state]+=1
            results.append(dict(event=event,pair=[left,right],topic=sector(a),
                rules=[rule_hash(a),rule_hash(b)],status=state,reason=verdict['reason']))
            break
    result=dict(catalog_at=utc(data['at']),catalog_digest=expected_digest,
                prior_studies=[plan['study'] for plan in prior_plans],recognized_markets=len(recognized),
                compatible_rule_groups=len(groups),counts=counts,groups=results,
                books_requested=0,model_calls=0)
    if prior_reports:
        result['prior_report_coverage']=coverage
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog',type=Path)
    parser.add_argument('expected_digest')
    parser.add_argument('--prior-plan',type=Path,action='append',required=True)
    parser.add_argument('--prior-report',type=Path,action='append',default=[],help='retained strata report with observed pairs')
    parser.add_argument('--prior-metadata',type=Path,action='append',default=[],help='archived metadata.ndjson for observed markets no longer in the catalog')
    parser.add_argument('--strict-history',action='store_true',help='require reports and an event mapping for each observed market')
    parser.add_argument('--review-roster',type=Path,help='read-only shortlist of exact saved rule studies')
    parser.add_argument('--workbench-root',type=Path,help='inventory this local Workbench research tree read-only')
    parser.add_argument('--prior-control',type=Path,action='append',default=[],help='completed fixed single-market control directory')
    parser.add_argument('--collector-snapshot',type=Path,help='frozen observed event IDs from a read-only collector snapshot')
    args=parser.parse_args()
    data=json.loads(args.catalog.read_text())
    if digest(data)!=args.expected_digest:
        raise ValueError('catalog differs from the frozen input')
    plans=[json.loads(p.read_text()) for p in args.prior_plan]
    reports=[(p.name,json.loads(p.read_text())) for p in args.prior_report]
    archives=[(p.parent.name+'/'+p.name,[json.loads(line) for line in p.read_text().splitlines()])
              for p in args.prior_metadata]
    if not args.review_roster:
        if args.workbench_root or args.prior_control or args.collector_snapshot:
            parser.error('newer observation sources require an explicit review-roster cutoff')
        result=readiness(data,args.expected_digest,plans,prior_reports=reports,prior_metadata=archives,
                         strict_history=args.strict_history)
    else:
        if not args.workbench_root or not args.collector_snapshot:
            parser.error('the review roster requires the Workbench history and frozen collector observations')
        roster=json.loads(args.review_roster.read_text())
        cutoff=epoch(roster['as_of'])
        report_source=json.loads(args.collector_snapshot.read_text())
        if epoch(report_source['observed_at'])>cutoff or cutoff<data['at']:
            raise ValueError('a frozen input arrives after the candidate cutoff')
        root=args.workbench_root.resolve()
        files=scoped_histories(root,roster.get('workbench_history_sources',[]))
        cases=[]
        for case in roster['cases']:
            if case['history'] not in files:
                raise ValueError('candidate research database absent from declared archive')
            cases.append((case,History(files[case['history']]).read(case['study'])))
        for path in files.values():
            report,entries=workbench_observations(history_rows(path),cutoff)
            label=path.parent.relative_to(root).as_posix()
            reports.append((label,report))
            archives.append((label,entries))
        for directory in args.prior_control:
            report,entries=control_observations(directory,cutoff)
            reports.append((directory.name,report))
            archives.append((directory.name,entries))
        reserved={case['event'] for plan in plans for case in plan['cases']}
        result=review_candidates(cases,data['rules'],cutoff,reports,archives,
                                 set(report_source['events']),reserved=reserved)
        result.update(catalog_digest=args.expected_digest,catalog_at=utc(data['at']),
                      collector_snapshot=dict(as_of=report_source['observed_at'],
                                              event_count=len(set(report_source['events'])),
                                              sha256=digest(report_source)),
                      roster_digest=digest(roster))
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
