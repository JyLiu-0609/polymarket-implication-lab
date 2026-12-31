"""Replay a fixed six-revisit budget on anonymized, previously observed survey rows."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from polyarb.revisit_replay import compare
from polyarb.store import Store
from polyarb.survey import request_quality
from polyarb.util import digest, epoch

PLAN = ROOT / 'docs/acceptance/orbit-revisit-plan-2026-12-26.json'
SAMPLE = ROOT / 'data/orbit-revisits-2026-12-26.jsonl'


def extract(view, date, seal):
    with view.connect() as db:
        records = db.execute("""SELECT body,updated FROM objects WHERE kind='scout_round'
            AND json_extract(body,'$.survey.day')=? ORDER BY updated,key""", (date,)).fetchall()
    rounds = [json.loads(row[0]) for row in records]
    if len(rounds) != seal['rounds'] or digest(rounds) != seal['sha256']:
        raise ValueError('source differs from the frozen cohort')
    pairs, groups = {}, {}
    previous = 0
    encoded = []
    for r, (_, published) in zip(rounds, records):
        if not previous < epoch(r['survey']['started']) <= published:
            raise ValueError('feedback from previous round was not observable')
        previous = published
        rows = []
        for a,b,topic,family,first,priced,positive,_ in r['survey']['rows']:
            pair = pairs.setdefault(tuple(sorted((a,b))), len(pairs)+1)
            group = 0 if not family or family == 'unclassified' else groups.setdefault(family, len(groups)+1)
            rows.append([pair,group,topic,int(first),int(priced),int(positive)])
        encoded.append(rows)
    quality = request_quality(rounds)
    return encoded, dict(start=rounds[0]['survey']['started'], end=rounds[-1]['at'],
                         covered_seconds=round(sum(r['stream'].get('covered_seconds',0) for r in rounds),3),
                         quality=quality)


def decode(rows):
    result = []
    for pair, group, topic, first, priced, positive in rows:
        if (type(pair) is not int or pair <= 0 or type(group) is not int or group < 0
                or not isinstance(topic,str) or not topic.isalpha()
                or any(x not in (0,1) for x in (first,priced,positive)) or positive > priced):
            raise ValueError('invalid public request row')
        result.append(dict(pair=pair, group=group, topic=topic, first=bool(first),
                           priced=bool(priced), positive=bool(positive)))
    return result


def replay(days):
    return {date:compare([decode(rows) for rows in rounds]) for date,rounds in days.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='Check against the original read-only study directory')
    parser.add_argument('--save-sample', type=Path, help='Create a new anonymous replay file')
    args = parser.parse_args()
    plan = json.loads(PLAN.read_text())
    days, details = {}, {}
    if args.source:
        with Store.readonly(args.source).snapshot() as view:
            for date, seal in plan['days'].items():
                days[date], details[date] = extract(view, date, seal)
    else:
        for line in SAMPLE.read_text().splitlines():
            date, rows = json.loads(line)
            days.setdefault(date, []).append(rows)
    if {day:len(rows) for day,rows in days.items()} != {k:v['rounds'] for k,v in plan['days'].items()}:
        raise ValueError('incomplete daily sample')
    summary = dict(sample_digest=digest(days), results=replay(days))
    if args.source:
        summary['source_details'] = details
    else:
        receipt = json.loads((ROOT / 'docs/acceptance/orbit-request-quality-2026-12-26.json').read_text())
        if any(value != receipt.get(key) for key,value in summary.items()):
            raise ValueError('public replay disagrees with the frozen receipt')
    if args.save_sample:
        if not args.source:
            parser.error('--save-sample requires --source')
        with args.save_sample.open('x') as out:
            for date, rounds in days.items():
                for rows in rounds:
                    print(json.dumps([date,rows], separators=(',',':')),file=out)
    print(json.dumps(summary,indent=2,sort_keys=True))


if __name__ == '__main__':
    main()
