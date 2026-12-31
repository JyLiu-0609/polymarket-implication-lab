"""Verify either frozen private summary archive and emit aggregate counts only."""
from pathlib import Path
import argparse
import gzip
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from polyarb.leg_history import analyze, decision, project
from polyarb.observation_window import require
from polyarb.price_paths import attribute
from polyarb.revisit_replay import LIMIT, compare
from polyarb.survey import day
from polyarb.util import digest, epoch, utc

DOCS = ROOT / 'docs/acceptance'
ORIGINAL = DOCS / 'orbit-leg-plan-2026-12-28.json'
REPEAT = DOCS / 'orbit-leg-repeat-plan-2026-12-31.json'
REPEAT_PIN = 'c932f10bdf85b4cfad5bfe5d54093bb9d1a6c9392ae74068f566a0035ca0fae1'
PINS = {
    'original': ('74440c41fbf43e8a5e40b22412fafde31560d5d20c2551950dbbfe347b15c057',
                 'b8c6e2c778bf5dffe769053112d503aa7dc88b04072d94a48276365c5d80e852'),
    'repeat': ('709e7dbdba4315ddb578926633bb18236578763df429856982c22fb9c702dfdb',
               '7c378e77700b406eec94a4520df996cc9a92d51e37552fe3d55aac23dddea435'),
}


def recount(records, cohort):
    plan, repeat = (json.loads(p.read_text()) for p in (ORIGINAL, REPEAT))
    require(digest(repeat) == REPEAT_PIN and digest(plan) == repeat['method']
            and LIMIT == repeat['limit'] == 6, 'changed_plan')
    source, projection = PINS[cohort]
    require(digest(records)==source, 'wrong_source')
    data = project(records)
    require(digest(data)==projection, 'wrong_projection')
    targets = plan['target_days'] if cohort=='original' else repeat['dates']
    days = []
    for target in targets:
        result = analyze(data,target)
        observed = [(r,t) for r,t in records if r['survey']['day']==target]
        coverage = attribute(observed)
        reference = compare([[dict(pair=tuple(sorted((a,b))), group=g, topic=topic,
                                   first=f, priced=status!='miss', positive=p)
                              for a,b,g,topic,f,status,p in rows]
                             for d,_,rows in data if d==target])
        require(result['first']==reference['first_requests'], 'changed_first_budget')
        for arm, label in [('recorded','baseline'),('recent','policy')]:
            actual = result['comparison'][arm]
            require(all(actual[k]==v for k,v in reference[label].items()) and
                    all(actual['day_priced_'+x]==reference['breadth'][label+'_'+x]
                        for x in ('groups','pairs')), 'control_mismatch')
        start = epoch(observed[0][0]['survey']['started'])
        result['observation'] = {k:coverage[k] for k in ('requests','initial','recovered',
            'requested_seconds','observed_seconds','states')}
        result['observation'].update(first_start=utc(start),last_publication=utc(observed[-1][1]),
            span_seconds=round(observed[-1][1]-start,3),
            crossed_midnight=sum(day(r['survey']['started'])!=day(t) for r,t in observed))
        # Avoid publishing any request, title, market ID or sample timestamp per event.
        result.pop('topics')
        days.append(result)
    return dict(cohort=cohort, source_pin=source, projection_pin=projection,
                archive_rounds=len(records), days=days, comparison=decision(days))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cohort',choices=PINS)
    parser.add_argument('archive',type=Path)
    args=parser.parse_args()
    with gzip.open(args.archive,'rt') as f:
        print(json.dumps(recount(json.load(f),args.cohort),indent=2,sort_keys=True))
