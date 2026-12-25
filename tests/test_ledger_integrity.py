"""IR-01. Offline revision, mark and pre-leg counterexamples against the sealed journal."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import test_ir_terminal as terminal
from test_independent_review import reseal
import test_ir_inputs
from polyarb.demo import DemoClient
from polyarb.evidence import export, verify
from polyarb.pipeline import scan
from polyarb.settlement import settle
from polyarb.store import Store
from polyarb.util import Blocked, dec, digest, load_config


class Integrity(unittest.TestCase):
    def position(self, checks=None):
        fixture = terminal.TerminalReview()
        self.addCleanup(fixture.doCleanups)
        execute = terminal.execute

        def with_checks(store, plan, scenario, a, b, first, second, *args):
            if checks:
                for key, market in [('a', a), ('b', b)]:
                    if key == 'b' and checks == 'timeout':
                        break
                    if key == 'b' and checks in ('closed', 'blocked'):
                        market = dict(market, closed=True, acceptingOrders=False)
                    ref = store.evidence('market', market)
                    store.event(plan['run'], 'execution_metadata',
                                dict(leg=key, market_ref=ref, plan=plan['id']))
            if checks in ('blocked', 'timeout'):
                reason = 'not_accepting_orders' if checks == 'blocked' else 'timeout'
                return execute(store, plan, scenario, a, b, first, {}, *args, leg_errors=(None, reason))
            return execute(store, plan, scenario, a, b, first, second, *args)

        with patch.object(terminal, 'execute', with_checks):
            fixture.setUp()
        fixture.mock.dispute = False
        return fixture

    def test_old_either_leg_cannot_reverse_newer_credit(self):
        x = self.position()
        first = settle(x.store, x.client, x.tid)['settlement']
        old = x.store.get('public_terminal', first['evidence_id'])['records']
        x.mock.winners['1'] = 1
        settle(x.store, x.client, x.tid)
        before = x.store.accounts()
        x.mock.winners['1'] = 0
        from polyarb.settlement import observe
        for key in ('1', '2'):
            with self.subTest(key=key), patch('polyarb.settlement.observe',
                    side_effect=lambda c, m: old[key] if m['id'] == key else observe(c, m)):
                with self.assertRaises(Blocked):
                    settle(x.store, x.client, x.tid)
                self.assertEqual(before, x.store.accounts())
                self.assertEqual(len(x.store.all('settlement_revision')), 2)
        fresh = settle(x.store, x.client, x.tid)
        self.assertEqual(dec(fresh['settlement']['cash_delta']), 20)
        self.assertEqual(verify(x.export())['replayed_revisions'], 3)

    def test_reseal_stale_source_with_newer_posting_time(self):
        x = self.position()
        for winner in (0, 1, 0):
            x.mock.winners['1'] = winner
            settle(x.store, x.client, x.tid)
        original = x.export()
        for key in ('1', '2'):
            with self.subTest(key=key):
                b = deepcopy(original)
                events = [e for e in b['plan_timelines']['mock'] if e['stage'] == 'settlement_revision']
                old = b['terminal_evidence'][events[0]['body']['evidence_id']]
                entry = b['trades'][0]['settlement']
                del b['settlement_revisions'][entry.pop('revision')]
                raw = b['terminal_evidence'].pop(entry['evidence_id'])
                raw['records'][key] = old['records'][key]
                entry['evidence_id'] = digest(raw)
                b['terminal_evidence'][entry['evidence_id']] = raw
                entry['revision'] = digest(entry)
                events[-1]['body'] = b['settlement_revisions'][entry['revision']] = entry
                with self.assertRaises(Blocked):
                    verify(reseal(b))

    def test_missing_bids_unknown_but_explicit_empty_zero(self):
        for absent in (False, True):
            class Bids(DemoClient):
                def books(self, tokens):
                    records, errors = super().books(tokens)
                    if tokens == ['demo-150-no', 'demo-100-yes']:
                        for r in records.values():
                            r.pop('snapshot_id')
                            if absent:
                                r['raw'].pop('bids')
                            else:
                                r['raw']['bids'] = []
                            r['snapshot_id'] = self.store.evidence('book', r)
                    return records, errors
            with self.subTest(absent=absent), tempfile.TemporaryDirectory() as directory, \
                    patch('polyarb.pipeline.DemoClient', Bids):
                store = Store(directory)
                scan(store, None, load_config(), demo=True, paper=True)
                b = json.loads(export(store, Path(directory)/'test.json').read_text())
                t = next(t for t in b['trades'] if t['scenario'] == 'conservative')
                if absent:
                    self.assertIsNone(t['mark_value'])
                    self.assertIsNone(t['mark_pnl'])
                    self.assertIn([t['id'], 'mark_unavailable'], verify(b)['unverified_fields'])
                else:
                    self.assertEqual(dec(t['mark_value']), 0)
                    self.assertEqual(dec(t['mark_pnl']), -dec(t['cash_spent']))

    def test_resealed_absent_bids_cannot_create_loss(self):
        b = test_ir_inputs.RawInputs().generate()
        t = b['trades'][1]
        inputs = b['mark_inputs'][t['id']]
        for book in inputs['books']:
            del book['raw']['bids'], book['snapshot_id']
        t.update(mark_input_id=digest(inputs), mark_value='0', mark_pnl=str(-dec(t['cash_spent'])))
        with self.assertRaises(Blocked):
            verify(reseal(b))

    def test_direct_live_call_reports_missing_checks(self):
        x = self.position()
        self.assertIn([x.tid, 'execution_metadata'], verify(x.export())['unverified_fields'])

    def test_conflicting_live_check_prevents_posting(self):
        with self.assertRaises(Blocked):
            self.position('closed')

    def test_failed_check_keeps_only_the_first_leg(self):
        for reason in ('blocked', 'timeout'):
            with self.subTest(reason=reason):
                x = self.position(reason)
                b = x.export()
                self.assertEqual(verify(b)['cash_checks'], 1)
                t = b['trades'][0]
                self.assertEqual(dec(t['unhedged_shares']), 20)
                self.assertEqual(dec(t['fills_b']['filled']), 0)

    def test_preleg_references_and_terms_cannot_be_bypassed_by_resealing(self):
        original = self.position('valid').export()
        self.assertEqual(verify(original)['cash_checks'], 1)
        for mismatch in ('closed', 'fee', 'missing', 'removed', 'orphan', 'after', 'duplicate', 'wrong_plan'):
            with self.subTest(mismatch=mismatch):
                b = deepcopy(original)
                events = b['plan_timelines']['mock']
                ioc = next(e['body'] for e in events if e['stage'] == 'ioc_inputs')
                event = next(e for e in events if e['stage'] == 'execution_metadata' and e['body']['leg'] == 'b')
                data = event['body']
                if mismatch in ('closed', 'fee', 'missing'):
                    m = deepcopy(b['execution_metadata'][data['market_ref']])
                    if mismatch == 'closed':
                        m['closed'] = True
                    else:
                        m['feeSchedule']['rate'] = '.05'
                    ref = data['market_ref'] = digest(m)
                    if mismatch != 'missing':
                        b['execution_metadata'][ref] = m
                    if 'preleg' in ioc:
                        ioc['preleg']['b']['market_ref'] = ref
                elif mismatch == 'removed':
                    events.remove(event)
                elif mismatch == 'wrong_plan':
                    data['plan'] = 'missing'
                elif mismatch == 'after':
                    event['seq'] = events[-1]['seq'] + 1
                else:
                    extra = dict(deepcopy(event), seq=events[-1]['seq'] + 1)
                    if mismatch == 'orphan':
                        extra['body']['market_ref'] = 'orphan'
                    events.append(extra)
                with self.assertRaises(Blocked):
                    verify(reseal(b))
