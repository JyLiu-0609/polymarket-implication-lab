"""R3-01. Synthetic markets, frozen time, real scan, pricing and SQLite. No network."""
import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from polyarb.demo import DEMO_NOW, fixtures
from polyarb.forward import report
from polyarb.markets import MarketClient
from polyarb.pipeline import scan
from polyarb.store import Store
from polyarb.util import ROOT, Blocked, dec, epoch, digest, dumps, load_config, utc


def load_partial_history(store):
    """Published subset, not a full account. Import only into an empty test DB."""
    sample = json.loads((ROOT / 'data/paper_live_example.json').read_text())
    assert sample['label'] == 'PAPER_FILLS_ON_REAL_DATA_NOT_REAL_TRADES'
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM accounts").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM trades").fetchone()[0] == 0
        for a in sample["accounts_at_export"]:
            db.execute("INSERT INTO accounts VALUES(?,?,?)", (a["id"], a["cash"], a["initial"]))
        for t in sample["trades"]:
            db.execute("INSERT INTO trades VALUES(?,?,?,?,?)",
                       (t["id"], t["account"], dumps(t), t["cash_spent"], epoch(t["at"])))
    return sample


class PaperIsolation(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.s = Store(folder.name)
        self.cfg = dict(load_config(), catalog_mode="ranked", model_call_limit=0,
                        max_book_pairs=1, execution_delay_seconds=0, book_transport="rest",
                        cross_discovery=False, retries=0, paper_capital="25")
        self.now = DEMO_NOW + 2
        self.markets = {m["id"]: dict(m, _fetched_at=utc(self.now)) for m in fixtures()[-2:]}

    def run_pair(self, *, edge, allow=False, revision=0, miss_hedge=False):
        http = Mock()
        http.get.side_effect = lambda url, q: [] if "clarifications" in url else {
            "markets": [self.markets[q["id"]]]}
        catalog = dict(markets=list(self.markets.values()), scope="fixture",
                       finished_at=utc(self.now), whole_market_coverage=False, errors=[])

        def batch(url, body):
            books = []
            for item in body:
                token = item["token_id"]
                first = token.endswith("-no")
                price = ".35" if edge and first else ".55"
                if miss_hedge and len(body) == 1 and not first:
                    price = ".70"
                asks = [dict(price=price, size="80")]
                books.append(dict(asset_id=token, market=self.markets[token.rsplit("-", 1)[0]]["conditionId"],
                                  timestamp=str(int(self.now * 1000)), asks=asks,
                                  bids=[dict(price=".30", size="50")],
                                  hash=digest([token, asks, revision]), min_order_size="5",
                                  tick_size=".01", neg_risk=False))
            return books

        http.request.side_effect = batch
        with patch.object(MarketClient, "catalog", return_value=catalog), patch("time.time", return_value=self.now):
            return scan(self.s, http, self.cfg, paper=True, diagnostic=allow)

    def positions(self, diagnostic):
        return sorted((t for t in self.s.trades() if t["plan"]["diagnostic"] is diagnostic),
                      key=lambda t: t["scenario"])

    def test_fallback_preserves_primary_size_cash_reserve_and_restart(self):
        self.assertEqual(self.run_pair(edge=False)["trades_this_run"], [])
        neg = self.run_pair(edge=False, allow=True)
        self.assertEqual(neg["positive_snapshot_quotes"], 0)
        self.assertEqual(len(neg["trades_this_run"]), 2)
        self.assertEqual([dec(t["paired_shares"]) for t in self.positions(True)], [dec("9.1")] * 2)
        original = self.s.accounts()
        self.s = Store(self.s.directory)
        result = self.run_pair(edge=True, revision=1)
        self.assertEqual(result["execution_errors"], [])
        self.assertEqual([dec(t["paired_shares"]) for t in self.positions(False)], [20, 20])
        self.assertEqual(len(self.s.accounts()), 4)
        for old in original:
            self.assertIn(old, self.s.accounts())
        for a in self.s.accounts():
            if a not in original:
                self.assertEqual(dec(a["available_cash"]), dec("6.785"))
                self.assertEqual(dec(a["reserved_buffer"]), dec(".12"))

    def test_same_hedge_available_in_other_scope_but_never_twice_in_one(self):
        self.cfg["paper_capital"] = "1000"
        self.run_pair(edge=False, allow=True)
        self.run_pair(edge=True)  # Only A changed, B is the exact same book.
        self.assertEqual([dec(t["fills_b"]["filled"]) for t in self.positions(False)], [20, 20])
        for edge in (False, True):
            repeat = self.run_pair(edge=edge, allow=True)
            self.assertFalse(repeat["trades_this_run"])
            self.assertIn("same_book_state_already_consumed", str(repeat["execution_errors"]))
        self.assertEqual(len(self.s.trades()), 4)

    def test_primary_then_diagnostic_and_no_cross_revaluation(self):
        self.run_pair(edge=True, allow=True)  # Flag permits fallback only.
        self.assertEqual(len(self.positions(False)), 2)
        self.assertFalse(self.positions(True))
        before = self.positions(False)
        self.now += 1
        result = self.run_pair(edge=False, allow=True, revision=1)
        self.assertEqual(len(result["trades_this_run"]), 2)
        self.assertEqual(self.positions(False), before)
        self.assertEqual(len(self.positions(True)), 2)

    def test_diagnostic_exposure_is_not_primary_exposure(self):
        self.cfg["paper_capital"] = "1000"
        self.run_pair(edge=False, allow=True, miss_hedge=True)
        self.assertTrue(all(dec(t["unhedged_shares"]) > 0 for t in self.positions(True)))
        isolated = report(self.s)
        self.assertEqual(isolated["paper_trades"], 0)
        self.assertEqual(isolated["accounts"], [])
        self.assertEqual(isolated["unhedged_shares_by_scenario"], {"conservative": "0", "lenient": "0"})
        self.assertEqual(len(isolated["diagnostic"]["trades"]), 2)
        self.run_pair(edge=True, revision=1)
        self.assertEqual([dec(t["paired_shares"]) for t in self.positions(False)], [20, 20])
        self.assertEqual(report(self.s)["paper_trades"], 2)

    def test_legacy_shared_balances_are_not_relabelled_or_reused(self):
        self.cfg["paper_capital"] = "1000"
        self.run_pair(edge=False, allow=True)
        # Recreate pre-fix account IDs. Never migrate or silently reset them.
        for t in self.positions(True):
            old_id = "live:" + t["scenario"]
            with self.s.connect() as db:
                db.execute("UPDATE accounts SET id=? WHERE id=?", (old_id, t["account"]))
                db.execute("UPDATE trades SET account=?,body=? WHERE id=?",
                           (old_id, dumps(dict(t, account=old_id)), t["id"]))
        before = self.s.trades(), self.s.accounts()
        self.now += 1
        result = self.run_pair(edge=True, revision=1)
        self.assertIn("paper_account_scope_conflict", str(result["execution_errors"]))
        self.assertEqual((self.s.trades(), self.s.accounts()), before)
        snapshot = report(self.s)
        self.assertEqual(len(snapshot["held"]["trades"]), 2)
        self.assertEqual(snapshot["accounts"], [])
        self.assertEqual(snapshot["paper_trades"], 0)

    def test_duplicate_replay_in_same_scope_keeps_cash_and_depth(self):
        from polyarb.paper import execute
        self.run_pair(edge=False, allow=True)
        t = self.positions(True)[0]
        before = self.s.accounts()
        a, b = (self.s.get("market", t["plan"]["metadata_snapshot_" + k]) for k in "ab")
        first, second = (dict(self.s.get("book", t["execution_snapshot_" + k]),
                              snapshot_id=t["execution_snapshot_" + k]) for k in "ab")
        duplicate = execute(self.s, t["plan"], t["scenario"], a, b, first, second,
                            self.now, self.now, self.cfg)
        self.assertTrue(duplicate["duplicate_ignored"])
        self.assertEqual(before, self.s.accounts())
        self.assertEqual(len(self.s.trades()), 2)

    def test_invalid_flag_or_inconsistent_decision_cannot_route_a_plan(self):
        from polyarb.paper import execute
        self.run_pair(edge=False, allow=True)
        t = self.positions(True)[0]
        a, b = (self.s.get("market", t["plan"]["metadata_snapshot_" + k]) for k in "ab")
        first, second = (dict(self.s.get("book", t["execution_snapshot_" + k]),
                              snapshot_id=t["execution_snapshot_" + k]) for k in "ab")
        for flag in ("false", 0, None, False):
            with self.subTest(flag=flag), self.assertRaisesRegex(Blocked, "invalid_paper_scope"):
                execute(self.s, dict(t["plan"], diagnostic=flag), t["scenario"], a, b,
                        first, second, self.now, self.now, self.cfg)

    def test_diagnostic_records_identifiable_in_cli_and_report(self):
        from polyarb.__main__ import compact
        summary = compact(self.run_pair(edge=False, allow=True))
        self.assertEqual(summary.get("paper_scope"), "diagnostic")
        self.assertEqual(len(report(self.s)["diagnostic"]["accounts"]), 2)
        self.assertEqual(compact(self.run_pair(edge=True, allow=True, revision=1)).get("paper_scope"), "primary")

    def test_later_primary_scan_does_not_change_diagnostic_positions(self):
        self.cfg["paper_capital"] = "1000"
        self.run_pair(edge=False, allow=True)
        before = self.positions(True)
        self.now += 1
        self.run_pair(edge=True, revision=1)
        self.assertEqual(self.positions(True), before)
        self.assertEqual(len(self.positions(False)), 2)

    def test_public_history_is_partial_never_infer_spendable_cash(self):
        sample = load_partial_history(self.s)
        original = self.s.trades()
        self.assertEqual(len(original), 4)
        self.assertTrue(all(t["plan"]["diagnostic"] for t in original))
        for a in sample["accounts_at_export"]:
            visible = self.s.trades(a["id"])
            spent = sum(dec(t["cash_spent"]) for t in visible)
            self.assertEqual(dec(a["initial"]) - dec(a["cash"]) - spent, dec("20.20"))
            self.assertEqual(sum(dec(t["unhedged_shares"]) for t in visible), 20)
        r = report(self.s)
        self.assertEqual(r["trades"], [])
        self.assertEqual(r["held"]["trades"], original)
        self.assertEqual(len(r["held"]["accounts"]), 2)
        for row in r["held"]["accounts"]:
            self.assertIsNone(row["available_cash"])
            self.assertIsNone(row["reserved_buffer"])
        result = self.run_pair(edge=True, revision=2)
        self.assertIn("paper_account_scope_conflict", str(result["execution_errors"]))
        self.assertEqual(self.s.trades(), original)

    def test_held_account_cannot_suppress_healthy_scenario(self):
        load_partial_history(self.s)
        with self.s.connect() as db:
            db.execute("DELETE FROM trades WHERE account='live:lenient'")
            db.execute("DELETE FROM accounts WHERE id='live:lenient'")
        partial = self.run_pair(edge=True, revision=2)
        self.assertIn("paper_account_scope_conflict", str(partial["execution_errors"]))
        self.assertEqual(len(partial["trades_this_run"]), 1)
        self.assertEqual([t["scenario"] for t in self.positions(False)], ["lenient"])

    def test_demo_payout_cannot_be_redirected_to_a_different_paper_account(self):
        from polyarb.paper import settle_demo
        scan(self.s, None, load_config(), demo=True, paper=True)
        trade = self.s.trades("synthetic:conservative")[0]
        other = "synthetic:diagnostic:conservative"
        with self.s.connect() as db:
            db.execute("INSERT INTO accounts VALUES(?,?,?)", (other, "25", "25"))
        before = self.s.accounts(), self.s.trades()
        with self.assertRaisesRegex(Blocked, "paper_account_scope_conflict"):
            settle_demo(self.s, dict(trade, account=other), 0, 0)
        self.assertEqual(before, (self.s.accounts(), self.s.trades()))
        self.assertEqual(settle_demo(self.s, trade, 0, 0)["status"], "settled_demo")

    def test_mark_cannot_change_the_owning_paper_account(self):
        from polyarb.paper import mark
        self.run_pair(edge=False, allow=True)
        t = self.positions(True)[0]
        a, b = (self.s.get("market", t["plan"]["metadata_snapshot_" + k]) for k in "ab")
        books = [self.s.get("book", t["execution_snapshot_" + k]) for k in "ab"]
        before = self.s.trades()
        with self.assertRaisesRegex(Blocked, "paper_account_scope_conflict"):
            mark(self.s, dict(t, account="live:conservative"), a, b, books, self.now, self.cfg)
        self.assertEqual(before, self.s.trades())
