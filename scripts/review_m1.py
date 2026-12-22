"""Independent finite-world oracle and read-only, file-local baseline comparison."""
import csv
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def inputs(obj):
    if isinstance(obj, list):
        for item in obj:
            yield from inputs(item)
    elif isinstance(obj, dict):
        if obj.get('description') and 'id' in obj and 'question' in obj:
            yield obj
        for value in obj.values():
            yield from inputs(value)


def run():
    from polyarb.util import digest
    from polyarb.logic import deterministic_review
    rows = {}
    for directory in ('data', 'polyarb/resources'):
        for p in sorted((ROOT / directory).glob('*.json')):
            rules = {digest(m): m for m in inputs(json.loads(p.read_text()))}
            for (x, a), (y, b) in itertools.product(rules.items(), repeat=2):
                verdict = deterministic_review(a, b, 1797984000)
                # No local history, private collector or new information.
                key = f"{p.name}/{a['id']}/{b['id']}/{digest([x,y])[:16]}"
                rows[key] = [verdict['status'], verdict['reason']]
    print(json.dumps(rows))


def oracle():
    from polyarb.logic import EventSpec, prove
    cases = [EventSpec('touch', 'S', 'X', 'high', i, j, str(k), op)
             for i, j in itertools.combinations(range(4), 2)
             for k in (1, 2) for op in ('>', '>=')]
    worlds = list(itertools.product((0, 1, 1.5, 2, 3), repeat=3))
    def event(e, world):
        high = max(world[e.start:e.end])
        return high > int(e.threshold) if e.operator == '>' else high >= int(e.threshold)
    truth = {e: {k for k, w in enumerate(worlds) if event(e, w)} for e in cases}
    for a, b in itertools.product(cases, repeat=2):
        if (prove(a, b, 0)['status']=='proven') != (truth[a] <= truth[b]):
            raise AssertionError((a,b))
    print(f'{len(cases)**2} directions x {len(worlds)} paths, no disagreements', file=sys.stderr)


def compare(old, new):
    left, right = (json.loads(Path(p).read_text()) for p in (old, new))
    if left.keys() != right.keys():
        raise ValueError('fixture set changed')
    oracle()
    writer = csv.writer(sys.stdout, lineterminator='\n')
    writer.writerow(['source/A/B/input','baseline','current','old_basis','new_basis'])
    for k in sorted(left):
        writer.writerow([k, left[k][0], right[k][0], left[k][1], right[k][1]])
    print(Counter((v[0], right[k][0]) for k,v in left.items()), file=sys.stderr)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        run()
    else:
        compare(*sys.argv[1:])
