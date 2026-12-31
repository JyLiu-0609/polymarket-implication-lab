import json
from decimal import Decimal
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from polyarb.certificates import check_binding
from polyarb.util import Blocked, epoch, load_config, utc
from polyarb.workbench import sample
from test_workbench import TestClient


OPENAI = ('3072354','3072353')
GEMINI = ('3212720','3212719')
SONNET = ('7433807','7433808')


class BenchmarkRules(TestCase):
    def setUp(self):
        self.now=epoch('2026-12-25T14:20:00Z')
        self.cfg=load_config()
        self.markets=json.loads(Path(__file__).with_name('benchmark_rule_pairs.json').read_text())
        for market in self.markets.values():
            market['_fetched_at']=utc(self.now)

    def study(self,pair):
        client=TestClient(*(self.markets[mid] for mid in pair),{})
        with patch('polyarb.certificates.utc',return_value=utc(self.now)):
            row=sample(*pair,Decimal('12'),self.cfg,client,clock=lambda:self.now)
        self.assertEqual(client.book_requests,0)
        self.assertEqual(row['records'],[])
        return row

    def test_existential_score_higher_cutoff_uses_nested_windows_without_admitting_price(self):
        row=self.study(OPENAI)
        self.assertEqual(row['reason'],'benchmark_threshold_review_pending')
        proof=row['review']['measurement']
        self.assertEqual(proof['selection'],'any')
        self.assertTrue(proof['window_contained'])
        with self.assertRaisesRegex(Blocked,'certificate'):
            check_binding(row['review'],*(row['markets'][mid] for mid in OPENAI))

    def test_next_release_cannot_use_existential_containment_even_when_window_is_nested(self):
        row=self.study(GEMINI)
        self.assertEqual(row['reason'],'benchmark_shared_selection_unresolved')
        proof=row['review']['measurement']
        self.assertEqual(proof['selection'],'next')
        self.assertTrue(proof['window_contained'])
        self.assertEqual(proof['split_witness'],{'strict_value':'46','broad_value':'39','basket_payout':'0'})

    def test_rank_uses_lower_threshold_as_strict_and_preserves_opening_gap(self):
        proof=self.study(SONNET)['review']['measurement']
        self.assertEqual(proof['operator'],'<=')
        self.assertFalse(proof['window_contained'])
        self.assertEqual(proof['same_model_witness'],{'value':'8','basket_payout':'0'})

    def test_reverse_common_model_assignments_disprove_implication(self):
        for pair in (OPENAI,GEMINI,SONNET):
            with self.subTest(pair=pair):
                row=self.study(pair[::-1])
                self.assertEqual(row['reason'],'benchmark_reverse_direction')
                self.assertEqual(row['review']['status'],'rejected')

    def test_changes_to_rules_or_from_unversioned_context_cannot_reuse_the_review(self):
        for field in ('description','groupItemTitle','voidPolicy'):
            with self.subTest(field=field):
                original=self.markets[OPENAI[0]]
                self.markets[OPENAI[0]]={**original,field:'changed'}
                self.assertEqual(self.study(OPENAI)['reason'],'benchmark_market_changed')
                self.markets[OPENAI[0]]=original

    def test_reopen_rejects_a_false_selected_model_verdict(self):
        from polyarb.benchmark_rules import verify_saved

        row=self.study(GEMINI)
        verify_saved(row)
        row['review']['measurement']['selection']='any'
        with self.assertRaisesRegex(Blocked,'benchmark_history_mismatch'):
            verify_saved(row)
