"""c4f6152 reviewer findings. Protocol fixtures are not a review result."""
from collections import Counter
import unittest
from copy import deepcopy
import test_publication_integrity as fixture
from scripts.engine_loop import independent_probe


class Population(unittest.TestCase):
    setUp = fixture.PublicationIntegrity.setUp
    generate = fixture.PublicationIntegrity.generate
    reject = fixture.PublicationIntegrity.reject

    def test_drop_unquoted_candidate_and_recount(self):
        b = self.bundle
        r = b['run']
        rows = r['candidates']
        rows.remove(next(c for c in rows if c['status']=='needs_evidence'))
        r['review_counts'] = dict(Counter(c['review']['status'] for c in rows))
        r['quote_reasons'] = dict(Counter(c.get('quote_error',c['status']) for c in rows))
        self.reject(b)

    def test_false_initial_positive(self):
        b = self.bundle
        r = b['run']
        c = next(c for c in r['candidates'] if c['status']=='quote_blocked')
        c['initial_quote'] = dict(status='positive_conditional_quote',curve={'best':{'net_floor':999}})
        for events in (b['timeline'],b['plan_timelines'][r['id']]):
            for event in events:
                data = event['body']
                if event['stage']=='quoted' and data['candidate']==c['id']:
                    data.update(status='positive_conditional_quote',net_floor=999,reason=None)
                elif event['stage']=='finished':
                    data.update(positive_quotes=2,valid_quotes=2)
        r.update(rest_valid_quotes=2,rest_positive_quotes=2)
        self.reject(b)

    def test_mismatched_unquoted_review_and_discovery(self):
        for stage in ('discovered','reviewed'):
            b = deepcopy(self.bundle)
            for events in (b['timeline'],b['plan_timelines'][b['run']['id']]):
                data = next(e['body'] for e in events if e['stage']==stage)
                if stage=='reviewed':
                    data['counts']['needs_review'] += 1
                else:
                    data['candidates'] += 1
            self.reject(b)


class Probe(unittest.TestCase):
    def test_must_call_candidate_logic(self):
        for code in ('import polyarb.worker as w; print(w.__name__.upper())',
                     'from polyarb.worker import time; print(time.time())',
                     'from polyarb.util import utc; print(utc())',
                     'from scripts.engine_loop import digest; print(digest(b""))'):
            with self.subTest(code=code):
                self.assertFalse(independent_probe("python3 -B -c '"+code+"'"))
        self.assertTrue(independent_probe(
            "python3 -B -c 'from polyarb.worker import elapsed_credit; print(elapsed_credit(9, 11))'"))
