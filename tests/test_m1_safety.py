"""Red cases from the M0 report. All transports and clocks are local."""
import unittest
from dataclasses import replace
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from polyarb.demo import fixtures, DemoClient, DEMO_NOW
from polyarb.forward import refresh
from polyarb.logic import deterministic_review, parse_event
from polyarb.paper import make_plan, execute
from polyarb.pipeline import scan
from polyarb.pricing import Book, quote, size_curve
from polyarb.store import Store
from polyarb.util import Blocked, dec, load_config, utc


class Safety(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = Store(temp.name)
        self.cfg = load_config()
        self.a, self.b = fixtures()[-2:]
        self.client = DemoClient(self.s)
        self.ta, self.tb = 'demo-150-no', 'demo-100-yes'
        records, _ = self.client.books([self.ta, self.tb])
        self.t = self.client.clock
        self.A = Book.parse(records[self.ta], self.a, 'no')
        self.B = Book.parse(records[self.tb], self.b, 'yes')

    def test_r1_relative_duplicate_and_scope(self):
        def rain(m, month):
            start = f'2026-{month}-01T00:00:00Z'
            return dict(m, question='Will station X record rain by December 31?',
                        description='Yes if station X records any rain after this market opens '
                                    'and by December 31, 2026. Otherwise No.',
                        startDate=start, createdAt=start, endDate='2027-01-01T00:00:00Z',
                        resolutionSource='Station X', version='v1')
        a, b = rain(self.a, 11), rain(self.b, 12)
        for x, y in ((a, b), (b, a), (a, rain(self.b, 11))):
            with self.subTest(a=x['id'], b=y['startDate']):
                self.assertEqual(deterministic_review(x, y, self.t)['status'], 'needs_review')
        self.assertEqual(deterministic_review(a, a, self.t)['status'], 'proven')
        other = dict(a, id='other', events=[{'id': 'other'}])
        for m in (a, other):
            m['description'] = 'Yes if station X records rain on December 30, 2026. Otherwise No.'
        self.assertEqual(deterministic_review(a, other, self.t)['status'], 'needs_review')

    def test_r2_broad_requires_successful_clarification_read(self):
        for reply, ready in (([], True), (None, False), ([{'id': 1, 'marketId': self.a['id']}], False),
                             (Blocked('timeout'), False)):
            with self.subTest(reply=reply):
                c = DemoClient(self.s)
                c.http = Mock()
                c.http.get.side_effect = [reply, []]
                c.books = Mock(wraps=c.books)
                pair = {'a': self.a['id'], 'b': self.b['id'], 'retrieval': 'known', 'priority': 0}
                with patch('polyarb.pipeline.MarketClient', return_value=c), \
                     patch('polyarb.pipeline.time.time', return_value=DEMO_NOW), \
                     patch('polyarb.pipeline.discover', return_value=([pair], {})):
                    r = scan(self.s, c.http, {**self.cfg, 'catalog_mode': 'ranked'})
                self.assertEqual(c.books.called, ready)
                if ready:
                    self.assertEqual(c.http.get.call_count, 2)
                    self.assertEqual(r['candidates'][0]['review']['certificate']['legs'][0]['clarifications']['state'], 'empty')
                else:
                    self.assertIn('metadata_revalidation', r['candidates'][0]['quote_error'])

    def test_r2_pages_and_inline(self):
        c = self.client
        c.http, c.cfg = Mock(), self.cfg
        mid = self.a['id']
        page = [{'marketId': mid, 'id': i} for i in range(100)]
        for pages in ([page, None], [page, [page[2]]], [page, page], [[None]],
                      [[{'id': 9, 'marketId': 'other'}]], [page, Blocked('missing')]):
            with self.subTest(length=len(pages)):
                c.http.get.side_effect = pages
                with self.assertRaises(Blocked):
                    refresh(c, [mid])
        c.http.get.side_effect = [page, [{'marketId': mid, 'id': 100}]]
        self.assertEqual(len(refresh(c, [mid])[mid]['clarifications']), 101)
        c.refresh = Mock(return_value=dict(self.a, clarifications=['new rules']))
        c.http.get.side_effect = [[]]
        self.assertTrue(refresh(c, [mid])[mid]['clarifications'])

    def run_trade(self, expiry=5, **kwargs):
        a, b = [dict(m, endDate=utc(self.t + expiry)) for m in (self.a, self.b)]
        proof = deterministic_review(a, b, self.t)
        q = quote(a, b, self.A, self.B, 20, self.t, self.cfg)
        plan = make_plan('audit', {'id': 'case'}, proof, 20, a, b, self.A, self.B, q, self.cfg)
        first, _ = self.client.books([self.ta])
        t1 = self.client.clock
        second, _ = self.client.books([self.tb])
        return execute(self.s, plan, 'lenient', a, b, first[self.ta], second[self.tb],
                       t1, self.client.clock, self.cfg, **kwargs)

    def test_r3_expired_before_first(self):
        with self.assertRaisesRegex(Blocked, 'market_expired'):
            self.run_trade(.25)
        self.assertFalse(self.s.trades())

    def test_r3_expired_before_second(self):
        trade = self.run_trade(.75)
        self.assertEqual(trade['second_leg_error'], 'market_expired')
        self.assertEqual(trade['unhedged_shares'], 20)
        self.assertEqual(trade['cash_spent'], trade['fills_a']['notional'] + trade['fills_a']['fees'])

    def test_r3_after_second(self):
        self.assertEqual(self.run_trade(1.25)['paired_shares'], 20)

    def test_r3_stop_between_legs(self):
        trade = self.run_trade(leg_errors=(None, 'emergency_stop'))
        self.assertEqual(trade['unhedged_shares'], 20)
        self.assertEqual(trade['second_leg_error'], 'emergency_stop')

    def test_r4_malformed_date_does_not_stop_catalog(self):
        broken = dict(self.b, description=self.b['description'].replace('November 24, 2025, 14:00', 'not-a-date'))
        with patch('polyarb.demo.fixtures', return_value=[self.a, broken]):
            result = scan(self.s, None, self.cfg, demo=True)
        self.assertIsNone(parse_event(broken))
        self.assertTrue(result['candidates'])
        self.assertNotEqual(deterministic_review(self.a, broken, self.t)['status'], 'proven')

    def test_r4_fractional_remainders_do_not_form_shares(self):
        book = replace(self.A, asks=((dec('.35'), dec('20.006')), (dec('.36'), dec('.006'))))
        args = self.a, self.b, book, self.B
        q = quote(*args, 20, self.t, self.cfg)
        self.assertEqual(q['net_floor'], dec('1.785'))
        best = size_curve(*args, self.t, self.cfg)['best']
        self.assertEqual(best['quantity'], 20)
        self.assertEqual(best['common_depth'], 20)

    def test_history_is_reverified_at_follow_admission(self):
        from polyarb.certificates import checked_market
        from polyarb.follow import admit
        from polyarb.util import atomic_json, digest
        from polyarb.markets import rule_hash
        self.client.http = Mock()
        self.client.http.get.return_value = []
        with patch('polyarb.certificates.utc', return_value=utc(self.t)):
            a, b = [checked_market(self.client, m['id']) for m in (self.a, self.b)]
        a['description'] = a['description'].replace('November 24, 2025, 14:00', 'November 24, 2025, 13:59')
        start = parse_event(a).start
        self.assertEqual(parse_event(b).start, start+60)
        rows = [[start*1000, '1', '100001', '1', '1', '1', start*1000+59999]]
        path = self.s.directory / 'history' / 'part.json'
        atomic_json(path, rows)
        history = dict(complete=True, verified_local_raw=False, metric='1m high', source='Binance Spot',
                       start=start, end=start+60, known_at=self.t, asset='BTCUSDT', max_high='100001',
                       rule_hash_a=rule_hash(a), rule_hash_b=rule_hash(b), candle_count=1,
                       parts=[dict(start=start, file=path.name, sha256=digest(rows))])
        history['id'] = digest(history)
        self.s.put('history','btc-extra-window',history)
        proof = deterministic_review(a,b,self.t,dict(history,verified_local_raw=True))
        self.assertTrue(proof['conditional_on_history'])
        refs = []
        for book in (self.A, self.B):
            rec = self.s.get('book', book.snapshot_id)
            refs.append(self.s.evidence('book',dict(rec,origin='live')))
        candidate = dict(id='case',a=a['id'],b=b['id'],review=proof,constraint_ids=refs)
        args = candidate, {m['id']:m for m in (a,b)}, self.s, self.t, self.cfg
        self.assertEqual(len(admit(*args)[1]), 2)
        self.s.put('history','btc-extra-window',dict(history,known_at=self.t-1))
        with self.assertRaises(Blocked):
            admit(*args)
        self.s.put('history','btc-extra-window',history)
        path.write_text('corrupt')
        with self.assertRaises(Blocked):
            admit(*args)

    def test_first_stop_and_control_checks(self):
        self.s.put('control','emergency_stop',True)
        with self.assertRaisesRegex(Blocked, 'emergency_stop'):
            self.run_trade()
        self.assertFalse(self.s.trades())

    def test_pause_after_first(self):
        with patch('polyarb.paper.stop_reason', side_effect=[None, 'watch_paused']):
            trade = self.run_trade()
        self.assertEqual(trade['second_leg_error'], 'watch_paused')
        self.assertEqual(trade['unhedged_shares'], 20)
