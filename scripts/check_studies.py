"""Reproduce the aggregate B/C results, or rebuild them from private frozen inputs."""
import argparse
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import replay_quality as quality
from scripts import replay_diversity as diversity

FIXTURE = ROOT/'data'/'abc_development.json.gz'
RESULT = ROOT/'docs'/'acceptance'/'BC-results.json'


def build(root):
    idx = diversity.read(root,'index')
    broad, audited = diversity.private_input(root)
    rows = quality.extract(root)
    # Check the entire accepted time horizon against independently saved tick labels.
    expected = []
    for slot, _, _ in idx['slots']:
        raw = diversity.read(root,slot)
        if not raw['ticks']:
            continue
        start = quality.epoch(raw['stream']['started_at'])
        for tick in raw['ticks']:
            if start <= tick['at'] < start+raw['stream']['requested_seconds']:
                expected.extend((slot,p['id'],tick['at'],p['status']) for p in tick['rows'])
    from collections import Counter
    if Counter((i,status) for i,_,_,status in expected) != Counter(
            (r['slot'],p['status']) for r in rows for p in r.get('periodic',[])):
        raise ValueError('periodic statuses or sample counts do not reconcile')
    if len(rows)!=sum(map(len,audited)):
        raise ValueError('unmatched research cohort')
    for row, c in zip(rows,(c for batch in audited for c in batch),strict=True):
        if not c['proof']:
            raise ValueError('unverified cohort')
    return dict(broad=diversity.encode(broad),audited=diversity.encode(audited),observations=rows,
                scope=dict(as_of=idx['as_of'],last_slot=idx['last_slot'],day=idx['day'],
                           before=idx['before'],rotated=idx['missing'],unpublished=idx['unpublished'],
                           included=[r[0] for r in idx['slots']]))


def results(fixture):
    b = quality.summarize(fixture['observations'])
    c = diversity.summarize(fixture['broad'],fixture['audited'])
    return dict(scope=fixture['scope'], B=b, C=c)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--private',type=Path,help='verify full raw replay in a private scratch directory')
    p.add_argument('--create-in',type=Path,help='create new files in a separate directory, never overwrite')
    args = p.parse_args()
    if args.create_in:
        if not args.private:
            p.error('creation requires --private')
        fixture = build(args.private)
        with (args.create_in/FIXTURE.name).open('xb') as f:
            f.write(gzip.compress(json.dumps(fixture,sort_keys=True,separators=(',',':')).encode(),mtime=0))
        with (args.create_in/RESULT.name).open('x') as f:
            print(json.dumps(results(fixture),indent=2,sort_keys=True),file=f)
        return
    with gzip.open(FIXTURE,'rt') as f:
        fixture = json.load(f)
    if args.private and build(args.private)!=fixture:
        raise ValueError('raw reproduction mismatch')
    if results(fixture)!=json.loads(RESULT.read_text()):
        raise ValueError('summary mismatch')
    print('PASS', 'private raw replay and' if args.private else 'derived data only,',
          'quote outcomes, diversity allocations and summary counts')


if __name__=='__main__':
    main()
