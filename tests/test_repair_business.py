"""Cases independently reproduced after the scheduled c0d3f46 review."""
from collections import Counter
from copy import deepcopy
import unittest

from test_publication_integrity import PublicationIntegrity
from polyarb.evidence import verify


class CoverageAndDisposition(unittest.TestCase):
    setUp = PublicationIntegrity.setUp
    generate = PublicationIntegrity.generate
    reject = PublicationIntegrity.reject

    def test_discovery_totals_match_frozen_event(self):
        for change in ('value', 'missing', 'new'):
            with self.subTest(change=change):
                bundle = deepcopy(self.bundle)
                coverage = bundle['run']['coverage']
                if change == 'value':
                    coverage['semantic_pairs_reviewed'] = 999999
                elif change == 'missing':
                    del coverage['semantic_pairs_reviewed']
                else:
                    coverage['arbitrary_claim'] = 999999
                self.reject(bundle)

    def test_negative_price_requires_proof_and_replay(self):
        for source in ('unknown', 'proven'):
            with self.subTest(source=source):
                bundle = deepcopy(self.bundle)
                run = bundle['run']
                candidate = next(c for c in run['candidates']
                                 if c['status']==('needs_evidence' if source=='unknown' else 'quote_blocked'))
                candidate['status'] = 'no_positive_size'
                candidate.pop('quote_error', None)
                run['quote_reasons'] = dict(Counter(c.get('quote_error', c['status']) for c in run['candidates']))
                if source=='proven':
                    for timeline in (bundle['timeline'],bundle['plan_timelines'][run['id']]):
                        for event in timeline:
                            if event['stage']=='quoted' and event['body']['candidate']==candidate['id']:
                                event['body'].update(status='no_positive_size',reason=None)
                self.reject(bundle)

    def test_original_dispositions_remain_verifiable(self):
        self.assertEqual(verify(self.bundle)['verified_curves'], 1)
        self.assertIn('needs_evidence',self.bundle['run']['quote_reasons'])
