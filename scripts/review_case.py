"""Execute one bounded, typed independent review case against a frozen archive."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    'integrity': ('impact', 'coverage', 'disposition'),
    'diagnostics': ('ranks',),
}


def admit(kind, value):
    if kind == 'impact':
        if type(value) is not str or not re.fullmatch(
                r'(?:polyarb|scripts|tests)/[A-Za-z0-9_/-]+\.py', value) or not (ROOT/value).is_file():
            raise ValueError('choose a tracked implementation or dependency')
    elif kind == 'coverage':
        if type(value) is not str or value not in (
                'wrong_reviewed_total', 'dropped_retrieval_count', 'invented_coverage', 'wrong_baselines'):
            raise ValueError('invalid coverage variation')
    elif kind == 'disposition':
        if type(value) is not str or value not in (
                'unproven_no_positive_size', 'unproven_positive', 'proven_no_curve'):
            raise ValueError('invalid disposition variation')
    elif kind == 'ranks':
        if (type(value) is not list or not 6 <= len(value) <= 16 or None not in value or
                any(n is not None and (type(n) is not int or not 0 <= n < 10**10) for n in value)):
            raise ValueError('invalid ranks input')
        ranked = sorted((n for n in value if n is not None), reverse=True)
        if len(ranked) < 5 or ranked[3] != ranked[4]:
            raise ValueError('provide a tie across fourth and fifth positions')
    else:
        raise ValueError('unknown target')


def _export_cases(kind, value):
    from copy import deepcopy
    import tempfile
    from polyarb.evidence import collect, verify
    from polyarb.pipeline import scan
    from polyarb.store import Store
    from polyarb.util import Blocked, digest, load_config

    def verify_result(bundle):
        bundle.pop('manifest')
        bundle['manifest'] = digest(bundle)
        try:
            verify(bundle)
        except Blocked as exc:
            return str(exc)
        return 'verified'

    with tempfile.TemporaryDirectory() as root:
        store = Store(root)
        run = scan(store, None, load_config(), demo=True, paper=True)
        with store.snapshot() as view:
            base = collect(view, run['id'])
        control = verify_result(deepcopy(base))
        bundle = deepcopy(base)
        publication = bundle['run']
        if kind == 'coverage':
            coverage = publication['coverage']
            if value == 'wrong_reviewed_total':
                coverage['semantic_pairs_reviewed'] += 1
            elif value == 'dropped_retrieval_count':
                del coverage['semantic_pairs_retrieved']
            elif value == 'invented_coverage':
                coverage['invented_coverage'] = 1
            else:
                coverage['baselines'] += 1
        else:
            initial = 'quote_blocked' if value == 'proven_no_curve' else 'needs_evidence'
            row = next(r for r in publication['candidates'] if r['status'] == initial)
            row['status'] = 'positive_conditional_quote' if value == 'unproven_positive' else 'no_positive_size'
            row.pop('quote_error', None)
            publication['quote_reasons'] = dict(Counter(
                c.get('quote_error', c['status']) for c in publication['candidates']))
            if initial == 'quote_blocked':
                for events in (bundle['timeline'], bundle['plan_timelines'][run['id']]):
                    for event in events:
                        if event['stage']=='quoted' and event['body']['candidate']==row['id']:
                            event['body'].update(status=row['status'], reason=None)
            elif value == 'unproven_positive':
                publication['positive_snapshot_quotes'] += 1
        return {'control': control, 'mutation': verify_result(bundle)}


def execute(kind, value):
    admit(kind, value)
    if kind == 'impact':
        from scripts.engine_loop import impact
        note = 'docs/operator-notes.md'
        return {'dependency':impact([note, value]),'control':impact([note])}
    if kind == 'ranks':
        from scripts.receipt_diagnostic import ranks
        return {'ranks':ranks(value)}
    return _export_cases(kind, value)


def expected(kind, value):
    if kind == 'impact':
        return {'dependency':True,'control':False}
    if kind == 'coverage':
        return {'control':'verified','mutation':'wrong_discovery_coverage'}
    if kind == 'disposition':
        return {'control':'verified','mutation':('price_decision_without_curve' if value=='proven_no_curve'
                                                  else 'unproven_candidate_priced')}
    return {'ranks':['unknown' if n is None else 'top4' if sum(
        m is not None and (m>n or (m==n and j<i)) for j,m in enumerate(value))<4
        else 'other' for i,n in enumerate(value)]}


def parse_input(encoded):
    if len(encoded)>512:
        raise ValueError('case too large')
    return json.loads(encoded)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target')
    parser.add_argument('input_json')
    args = parser.parse_args()
    print(json.dumps(execute(args.target,parse_input(args.input_json)),
                     sort_keys=True,separators=(',',':'),allow_nan=False))
