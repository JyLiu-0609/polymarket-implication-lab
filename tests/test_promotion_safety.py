"""Offline counterexamples from the independent main promotion review."""
from collections import Counter
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from polyarb.demo import DEMO_NOW, DemoClient, fixtures
from polyarb.forward import paper_cycle
from polyarb.http import Http
from polyarb.logic import deterministic_review
from polyarb.markets import rule_hash
from polyarb.pipeline import scan
from polyarb.store import Store
from polyarb.util import Blocked, dec, load_config


class PromotionSafety(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = Store(tmp.name)
        self.cfg = dict(load_config(), catalog_mode='ranked', execution_delay_seconds=0,
                        model_call_limit=0, retries=0)
        self.client = DemoClient(self.s)
        self.client.cfg = self.cfg
        self.client.http = Mock()
        self.client.http.get.return_value = []
        self.a, self.b = fixtures()[-2:]

    def run_pair(self, change):
        counts = Counter()
        refresh = self.client.refresh

        def read(mid):
            counts[mid] += 1
            market = refresh(mid)
            change(market, counts[mid])
            return market

        pair = dict(a=self.a['id'], b=self.b['id'], retrieval='known', priority=0)
        with patch.object(self.client, 'refresh', side_effect=read), \
             patch('polyarb.pipeline.MarketClient', return_value=self.client), \
             patch('polyarb.pipeline.time.time', return_value=DEMO_NOW + 2), \
             patch('polyarb.pipeline.discover', return_value=([pair], {})):
            return scan(self.s, self.client.http, self.cfg, paper=True)

    def assert_exposed(self, reason):
        trades = self.s.trades()
        self.assertEqual({t['scenario'] for t in trades}, {'lenient', 'conservative'})
        for trade in trades:
            self.assertEqual(dec(trade['unhedged_shares']), 20)
            self.assertEqual(dec(trade['fills_b']['filled']), 0)
            self.assertIn(reason, trade['second_leg_error'])

    def test_normal_pair_still_fills(self):
        self.run_pair(lambda *_: None)
        self.assertEqual(max(dec(t['paired_shares']) for t in self.s.trades()), 20)

    def test_malformed_event_on_second_leg_keeps_first(self):
        def change(m, n):
            if n == 3 and m['id'] == self.b['id']:
                m['events'] = [None]
        self.run_pair(change)
        self.assert_exposed('invalid_market_events')

    def test_invalid_catalog_event_is_excluded_individually(self):
        bad = dict(self.a, id='bad', events=[{'title': None}])
        with patch('polyarb.demo.fixtures', return_value=[bad, self.a, self.b]):
            result = scan(self.s, None, self.cfg, demo=True)
        self.assertTrue(result['candidates'])
        self.assertFalse(any('bad' in (c['a'], c['b']) for c in result['candidates']))

    def test_transport_timeout_during_hedge(self):
        def change(m, n):
            if n == 3 and m['id'] == self.b['id']:
                with patch.dict(os.environ, POLYARB_HTTP_TRANSPORT='curl'), \
                     patch('polyarb.http.subprocess.run',
                           side_effect=subprocess.TimeoutExpired('curl', 18)):
                    Http(self.cfg).request('https://example.invalid/')
        self.run_pair(change)
        self.assert_exposed('curl_process_timeout')

    def test_exception_rule_changes_after_quote(self):
        def change(m, n):
            if n >= 2:
                m['missingDataPolicy'] = 'A missing minute resolves only the $100,000 contract to No.'
        result = self.run_pair(change)
        self.assertEqual(result['positive_snapshot_quotes'], 1)
        self.assertFalse(self.s.all('plan'))
        self.assertFalse(self.s.trades())
        self.assertIn('rules_changed_before_plan', str(result['execution_errors']))

    def test_same_exception_prose_can_distinguish_thresholds(self):
        for key in ('missingDataPolicy', 'cancellationPolicy', 'voidPolicy'):
            with self.subTest(key=key):
                policy = {key: 'Only the $100,000 contract resolves No in this case.'}
                a, b = dict(self.a, **policy), dict(self.b, **policy)
                self.assertNotEqual(rule_hash(a), rule_hash(self.a))
                self.assertEqual(deterministic_review(a, b, DEMO_NOW)['status'], 'needs_review')
                self.assertEqual(deterministic_review(a, a, DEMO_NOW)['status'], 'proven')

    def test_fixed_cohort_stop_between_legs(self):
        client, store = self.client, self.s

        class Collector:
            constraints = {}

            def capture(self, constraints):
                records = client.books(['demo-150-no', 'demo-100-yes'])[0]
                if client.calls == 3:
                    store.put('control', 'forward_stop', True)
                return records

        a, b = [dict(m, clarifications=[]) for m in (self.a, self.b)]
        pair = dict(id='trial', a=a['id'], b=b['id'], review=deterministic_review(a, b, DEMO_NOW))
        rows = [dict(pair='trial', decision='positive_conditional_quote')]
        with patch('polyarb.forward.time.time', return_value=DEMO_NOW + 2):
            paper_cycle(store, client, Collector(), {'pairs': [pair]}, {}, rows, self.cfg, 'trial')
        self.assert_exposed('forward_stop')

    def test_unchecked_live_books_cannot_authorize_a_plan(self):
        from polyarb.paper import make_plan
        from polyarb.pricing import Book, quote

        records, _ = self.client.books(['demo-150-no', 'demo-100-yes'])
        ba = Book.parse(dict(records['demo-150-no'], origin='live'), self.a, 'no')
        bb = Book.parse(dict(records['demo-100-yes'], origin='live'), self.b, 'yes')
        now = self.client.clock
        review = deterministic_review(self.a, self.b, now)
        q = quote(self.a, self.b, ba, bb, 20, now, self.cfg)
        with self.assertRaisesRegex(Blocked, 'clarification'):
            make_plan('trial', {'id': 'case'}, review, 20, self.a, self.b, ba, bb, q, self.cfg)

    def test_refresh_process_timeout_on_hedge(self):
        def change(m, n):
            if n == 3 and m['id'] == self.b['id']:
                raise subprocess.TimeoutExpired('fixture-only', 18)
        self.run_pair(change)
        self.assert_exposed('hedge_transport_timeout')

    def test_malformed_batch_and_single_book_do_not_count_as_success(self):
        from polyarb.markets import MarketClient
        http = Mock()
        http.request.return_value = [None]
        http.get.return_value = None
        client = MarketClient(http, self.s, dict(self.cfg, book_transport='rest'))
        records, errors = client.books(['demo-100-yes'])
        self.assertFalse(records)
        self.assertEqual(errors['batch'], 'invalid_book_record')
        self.assertEqual(errors['demo-100-yes'], 'invalid_book_record')
        self.assertFalse(self.s.get('connection', 'last_book_success'))

    def test_truncated_native_http_response_keeps_first(self):
        from http.client import HTTPResponse
        from io import BytesIO
        from polyarb.markets import MarketClient

        def change(m, n):
            if n == 3 and m['id'] == self.b['id']:
                sock = Mock()
                sock.makefile.return_value = BytesIO(
                    b'HTTP/1.1 200 OK\r\nContent-Length: 42\r\n\r\n{"markets":[')
                response = HTTPResponse(sock)
                response.begin()
                with patch.dict(os.environ, POLYARB_HTTP_TRANSPORT='native'), \
                     patch('urllib.request.urlopen', return_value=response):
                    MarketClient(Http(self.cfg), self.s, self.cfg).refresh(m['id'])
        self.run_pair(change)
        self.assert_exposed('incomplete_http_response')

    def test_extreme_timestamp_keeps_first(self):
        def change(m, n):
            if n == 3 and m['id'] == self.b['id']:
                m['endDate'] = 10**400
        self.run_pair(change)
        self.assert_exposed('invalid_timestamp')

    def test_unsupported_tick_precision_keeps_first(self):
        books = self.client.books

        def malformed(tokens):
            records, errors = books(tokens)
            if self.client.calls == 3:
                records['demo-100-yes']['raw']['tick_size'] = '1e-40'
            return records, errors

        with patch.object(self.client, 'books', side_effect=malformed):
            self.run_pair(lambda *_: None)
        self.assert_exposed('invalid_book_precision')

    def test_unknown_resolution_enums_are_not_proof(self):
        for key in ('fallbackResolutionType', 'resolutionMechanism'):
            with self.subTest(key=key):
                clause = {key: 'After one missing minute only the $100,000 contract resolves No.'}
                a, b = dict(self.a, **clause), dict(self.b, **clause)
                self.assertEqual(deterministic_review(a, b, DEMO_NOW)['status'], 'needs_review')
        self.assertEqual(deterministic_review(self.a, self.b, DEMO_NOW)['status'], 'proven')

    def test_sweep_isolates_invalid_event_metadata(self):
        rows = [self.a, self.b, dict(self.a, id='bad-id', events=[{'title': 'No ID'}]),
                dict(self.b, id='bad-title', sportsMarketType='totals',
                     events=[{'id': 'event', 'title': None}])]
        http = Mock()
        http.request.return_value = []

        def read(url, params):
            if url.endswith('market-clarifications'):
                return []
            if url.endswith('/book'):
                return {}
            return {'markets': [m for m in rows if 'id' not in params or params['id'] == m['id']]}

        http.get.side_effect = read
        with patch('polyarb.pipeline.time.time', return_value=DEMO_NOW + 2):
            result = scan(self.s, http, dict(self.cfg, catalog_mode='sweep',
                          seed_market_ids=[], book_transport='rest'))
        self.assertEqual(result['catalog_count'], 4)
        self.assertEqual(result['eligible_count'], 2)
        self.assertEqual(result['excluded']['invalid_market_events'], 2)
        self.assertTrue(any(c['a'] != c['b'] for c in result['candidates']))
