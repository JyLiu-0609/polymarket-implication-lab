import copy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from polyarb.certificates import URL
from polyarb.demo import DemoClient, fixtures, DEMO_NOW
from polyarb.markets import CLOB, MarketClient
from polyarb.store import Store
from polyarb.util import Blocked, digest, load_config
from polyarb.workbench import History, QuoteEvidence, inputs, sample


class WorkbenchTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)
        self.history = History(path/'workbench.sqlite3')
        self.cfg = load_config()
        demo = DemoClient(Store(path))
        records, _ = demo.books(['demo-150-no', 'demo-100-yes'])
        self.a, self.b = [dict(m, id=str(100+i), _fetched_at=DEMO_NOW)
                          for i, m in enumerate(fixtures()[-2:])]
        self.books = {tid:dict(record, origin='live', method='POST /books')
                      for tid,record in records.items()}
        # The synthetic client models the REST envelope. Bind its changed
        # timestamps and method instead of retaining the original demo digest.
        for book in self.books.values():
            book.update(source=CLOB, sent_at=demo.clock)
            book.pop('snapshot_id')
            book['snapshot_id'] = digest(book)
        self.now = demo.clock
        self.client = TestClient(self.a, self.b, self.books)

    def run_sample(self, a='100', b='101', quantity='20', **options):
        return sample(a, b, Decimal(quantity), self.cfg, self.client, clock=lambda: self.now, **options)

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_explicit_rules_only_keeps_a_valid_proof_without_requesting_books(self, stamp):
        row=self.run_sample(rules_only=True)
        self.assertEqual(row['status'],'rules_reviewed')
        self.assertEqual(row['reason'],'rule_only_no_book_request')
        self.assertEqual(row['review']['status'],'proven')
        self.assertEqual(row['records'],[])
        self.assertEqual(self.client.book_requests,0)
        self.history.save(row)
        self.assertEqual(self.history.read(row['id'])['reason'],row['reason'])
        row['id']='7'*32
        row['requested']={'quantity':'20'}
        self.history.save(row)
        with self.assertRaisesRegex(Blocked,'workbench_rule_only_history_mismatch'):
            self.history.read(row['id'])

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_failed_rule_receipt_cannot_claim_proof_or_suppress_a_changed_rule(self, stamp):
        original = self.run_sample('101','100',rules_only=True)
        self.assertEqual(original['reason'],'no_current_independent_proof')
        self.history.save(original)
        self.assertEqual(self.history.read(original['id'])['review']['status'],'rejected')
        for index, change in enumerate((
                lambda row: row['review'].update(status='proven'),
                lambda row: row['review'].update(certificate_id='0'*64),
                lambda row: row['markets']['101'].update(description='Replacement condition'),
                lambda row: row.update(reason='not_accepting_orders'),
                lambda row: row.update(a='100',b='101'),
                lambda row: row.update(started_at='2099-01-01T12:00:00Z'),
                lambda row: row.update(metadata_errors={'100':'timeout'}),
                lambda row: row.pop('rules_only'),
                lambda row: row['markets']['101'].update(groupItemTitle='Different team'),
                lambda row: row.update(status='positive_conditional_quote'))):
            with self.subTest(change=index):
                row=copy.deepcopy(original)
                row['id']=str(index)*32
                change(row)
                self.history.save(row)
                with self.assertRaisesRegex(Blocked,'workbench_rule_only_history_mismatch'):
                    self.history.read(row['id'])
        self.assertEqual(self.client.book_requests,0)

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_unknown_metadata_and_current_clarifications_stay_blocked(self, stamp):
        self.a['additionalContext']='Material clarification'
        context=self.run_sample(rules_only=True)
        self.history.save(context)
        self.assertEqual(self.history.read(context['id'])['reason'],'clarification_requires_manual_reaudit')
        with patch.object(self.client,'refresh',side_effect=Blocked('timeout')):
            missing=self.run_sample(rules_only=True)
        self.history.save(missing)
        self.assertEqual(self.history.read(missing['id'])['reason'],'market_metadata_unavailable')
        missing.update(id='a'*32,review=context['review'])
        self.history.save(missing)
        with self.assertRaisesRegex(Blocked,'workbench_rule_only_history_mismatch'):
            self.history.read(missing['id'])
        self.assertEqual(self.client.book_requests,0)

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_proof_allows_strict_quote_and_reproducible_history(self, stamp):
        row = self.run_sample()
        self.assertEqual(row['status'], 'positive_conditional_quote')
        self.assertFalse(row['requested']['execution_ready'])
        self.assertEqual(row['requested']['quantity'], Decimal(20))
        self.assertEqual(row['exchange_skew_seconds'], 0)
        self.history.save(row)
        self.assertEqual(self.history.read()[0]['id'], row['id'])
        self.assertEqual(self.history.read(row['id'])['records'][0]['raw'],
                         self.books['demo-150-no']['raw'])

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_reverse_relationship_returns_rules_without_requesting_books(self, stamp):
        row = self.run_sample('101', '100')
        self.assertEqual(row['reason'], 'no_current_independent_proof')
        self.assertIn(row['review']['status'], {'rejected', 'needs_review'})
        self.assertEqual(set(row['markets']), {'100', '101'})
        self.assertEqual(self.client.book_requests, 0)

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_stale_recently_received_and_asynchronous_books_stay_blocked(self, stamp):
        record = self.books['demo-150-no']
        for age, reason in [(31, 'stale_book'), (3, 'asynchronous_books')]:
            with self.subTest(age=age):
                record['raw']['timestamp'] = int((self.now-age)*1000)
                row = self.run_sample()
                self.assertEqual(row['reason'], reason)
                self.assertIsNone(row['result'])
                self.assertEqual(row['timing'][0]['age_seconds'], age)
                self.assertGreater(row['exchange_skew_seconds'], 2)

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_wrong_condition_and_missing_leg_never_return_price(self, stamp):
        record = self.books['demo-150-no']
        record['raw']['market'] = 'unexpected'
        self.assertEqual(self.run_sample()['reason'], 'unverified_workbench_book_identity')
        del self.books['demo-150-no']
        row = self.run_sample()
        self.assertEqual(row['reason'], 'book_unavailable')
        self.assertIsNone(row['timing'][0])
        self.assertIsNotNone(row['timing'][1])

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_requested_size_rejection_preserves_other_feasible_sizes(self, stamp):
        row = self.run_sample(quantity='5')
        self.assertIsNotNone(row['result'])
        self.assertIsNone(row['requested'])
        self.assertEqual(row['quantity_error'], 'below_minimum_cash')

    def test_inputs_reject_path_ids_and_out_of_policy_sizes(self):
        self.assertEqual(inputs(dict(a='100', b='100', quantity='20.01'), self.cfg),
                         ('100', '100', Decimal('20.01')))
        for a, quantity in [('100/../../x', '10'), ('100', '0.00001'), ('100', '1e400')]:
            with self.subTest(a=a, quantity=quantity), self.assertRaises(Blocked):
                inputs(dict(a=a, b='101', quantity=quantity), self.cfg)

    def test_retry_batch_never_falls_back_to_two_independent_requests(self):
        class Public:
            def request(self, url, body):
                self.batch=len(body)
                return []
            def get(self, *args):
                raise AssertionError('single-token fallback exceeds retake budget')
        http=Public()
        client=MarketClient(http,QuoteEvidence(),dict(self.cfg,book_transport='rest'))
        rows,errors=client.books(list(self.books),fallback=False)
        self.assertEqual(http.batch,2)
        self.assertEqual(rows,{})
        self.assertEqual(set(errors),set(self.books))

    def test_history_retention_preserves_recent_outcomes(self):
        self.assertEqual(self.history.read(), [])
        for i in range(105):
            self.history.save({'id':f'{i:032x}', 'status':'blocked'})
        self.assertEqual(len(self.history.read()),20)
        self.assertEqual(self.history.read()[0]['id'],f'{104:032x}')
        with self.assertRaisesRegex(Blocked,'observation_not_found'):
            self.history.read('0'*32)

    @patch('polyarb.certificates.utc', return_value=DEMO_NOW)
    def test_signal_only_prices_the_second_rest_batch(self, stamp):
        live=copy.deepcopy(self.books)
        self.books['demo-150-no']['raw']['timestamp']=int((self.now-31)*1000)
        def watch(*args, **kwargs):
            self.client.orders=live
            return {'status':'synchronized_signal'}
        with patch.object(self.client,'books',wraps=self.client.books) as books:
            row=self.run_sample(watch=watch)
        self.assertEqual(row['initial_quote']['reason'],'stale_book')
        self.assertEqual(row['status'],'positive_conditional_quote')
        self.assertEqual(books.call_count,2)
        self.assertEqual(books.call_args.kwargs,{'fallback':False})
        self.assertEqual(row['records'][0],live['demo-150-no'])

    @patch('polyarb.certificates.utc',return_value=DEMO_NOW)
    def test_timeout_leaves_initial_rejection_and_emergency_stop_blocks_retake(self, stamp):
        self.books['demo-150-no']['raw']['timestamp']=int((self.now-31)*1000)
        row=self.run_sample(watch=lambda *a,**k:{'status':'retake_watch_timeout'})
        self.assertEqual(row['reason'],'stale_book')
        self.assertEqual(row['retake']['status'],'retake_watch_timeout')
        checks=iter((False,True))
        row=self.run_sample(watch=lambda *a,**k:{'status':'synchronized_signal'},stopped=lambda:next(checks))
        self.assertEqual(row['reason'],'emergency_stop')
        self.assertEqual(self.client.book_requests,2)
        self.assertIsNone(row['result'])

    @patch('polyarb.certificates.utc',return_value=DEMO_NOW)
    def test_signal_does_not_authorize_initial_or_final_invalid_quote(self, stamp):
        row=self.run_sample(watch=lambda *a,**k:self.fail('already synchronized'))
        self.assertEqual(row['retake']['status'],'initial_books_passed')
        self.books['demo-150-no']['raw']['timestamp']=int((self.now-31)*1000)
        row=self.run_sample(watch=lambda *a,**k:{'status':'synchronized_signal'})
        self.assertEqual(row['reason'],'stale_book')
        self.assertIsNone(row['result'])
        row=self.run_sample('101','100',watch=lambda *a,**k:self.fail('unproven direction'))
        self.assertEqual(row['reason'],'no_current_independent_proof')
        self.assertNotIn('retake',row)


class TestClient:
    def __init__(self, a, b, books):
        self.markets = {m['id']:m for m in (a,b)}
        self.orders = books
        self.http = self
        self.book_requests = 0

    def refresh(self, mid):
        return self.markets[mid]

    def get(self, url, params):
        if url != URL:
            raise AssertionError('unexpected_offline_endpoint')
        return []

    def books(self, tokens, *, fallback=True):
        self.book_requests += 1
        return {tid:self.orders[tid] for tid in tokens if tid in self.orders}, {}
