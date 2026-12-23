from collections import Counter
from copy import deepcopy
import unittest

import test_publication_integrity as publication
import test_repair_typed as protocol
from scripts import engine_loop as engine


class Population(unittest.TestCase):
    setUp = publication.PublicationIntegrity.setUp
    generate = publication.PublicationIntegrity.generate
    reject = publication.PublicationIntegrity.reject

    def test_catalog_and_eligibility(self):
        n = len(self.bundle['markets'])
        for total, eligible in [(0, n), (n+1, n+1), (n, n+1), (n, -1), (n, n-1)]:
            with self.subTest(total=total, eligible=eligible):
                b = deepcopy(self.bundle)
                r = b['run']
                r.update(catalog_count=total, eligible_count=eligible)
                for events in (b['timeline'], b['plan_timelines'][r['id']]):
                    next(e['body'] for e in events if e['stage']=='discovered').update(
                        catalog_count=total, eligible=eligible)
                self.reject(b)

    def test_positive_with_blocking_reason(self):
        b = self.bundle
        r = b['run']
        c = next(x for x in r['candidates'] if x['status']=='positive_conditional_quote')
        c['quote_error'] = 'stale_book'
        for events in (b['timeline'], b['plan_timelines'][r['id']]):
            next(e['body'] for e in events if e['stage']=='quoted'
                 and e['body']['candidate']==c['id'])['reason'] = 'stale_book'
        r['quote_reasons'] = dict(Counter(x.get('quote_error', x['status']) for x in r['candidates']))
        self.reject(b)


class BoundCases(unittest.TestCase):
    setUp = protocol.TypedProtocol.setUp
    replay = protocol.TypedProtocol.replay

    def reject(self, replay):
        sha = self.ticket['sha']
        with self.assertRaises(engine.Reject):
            engine.typed_adjudicate(self.runs, self.report, sha,
                dict(candidate=sha, typed_execution=replay), self.ticket)

    def test_empty(self):
        self.report['cases'] = []
        self.reject(dict(binding=self.binding, cases=[]))

    def test_incomplete_or_unmatched(self):
        replay = self.replay()
        cases = replay['cases']
        for rows in (cases[:-1], cases + cases[:1]):
            with self.subTest(size=len(rows)):
                self.reject(dict(replay, cases=rows))
        for key, value in dict(input='other', actual={}, expected={}, exit=False, target='ranks').items():
            with self.subTest(key=key):
                edited = deepcopy(replay)
                edited['cases'][0][key] = value
                self.reject(edited)
