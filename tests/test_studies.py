import unittest
from copy import deepcopy


class QuoteReplay(unittest.TestCase):
    def test_trigger_never_reads_a_later_frame(self):
        from scripts.replay_quality import triggers
        events = [(1, 'a'), (1.05,'a'), (1.11,'b'), (1.5,'a'), (3.2,'b'), (4.99,'a')]
        self.assertEqual(list(triggers(events, 5)), [(1.1, 1), (3.1, 3)])
        schedule = list(triggers([(k/50,0) for k in range(3000)], 60))
        self.assertLessEqual(len(schedule), 30)
        self.assertTrue(all(y[0]-x[0] >= 1.999999 for x,y in zip(schedule,schedule[1:])))

    def test_receipt_does_not_refresh_exchange_time(self):
        from scripts.replay_quality import classify_pair
        x = classify_pair(100, [50, 99], [99,99], 30, 2)
        self.assertEqual(x, 'old_exchange_recent_receipts')
        self.assertEqual(classify_pair(100,[93,99],[99,99],30,2), 'exchange_skew_only')
        self.assertEqual(classify_pair(100,[99,99],[70,99],30,2), 'receipt_skew_only')
        self.assertEqual(classify_pair(100,[66,66],[66,66],30,2), 'old_receipt_and_exchange')
        self.assertEqual(classify_pair(100,[99,None],[99,99],30,2), 'unknown')

    def test_missing_tape_or_mixed_sessions_fail_closed(self):
        from scripts.replay_quality import verified_frames
        from polyarb.util import Blocked
        sub = dict(kind='subscription',seq=1,tape_session='t',connection_session='c',tokens=['1'],at=1)
        event = dict(kind='events',seq=2,tape_session='t',connection_session='c',received_at=2,events=[])
        self.assertEqual(len(verified_frames([sub,event])), 1)
        for bad in ([event], [sub,dict(event,seq=3)], [sub,dict(event,connection_session='d')],
                    [sub,dict(event,received_at=.5)], [sub,dict(event,tape_session='u')]):
            with self.assertRaises(Blocked):
                verified_frames(bad)


class DiversityReplay(unittest.TestCase):
    def fixture(self):
        return [dict(pair=i, family=k, domain=d, liquid=l, proof=True, priced=(i==1), positive=False)
                for i,k,d,l in [(1,'game','sports',100),(2,'game','sports',150),
                                (3,'second','sports',10),(4,'stock','finance',2),(5,None,'unknown',None)]]

    def test_budget_no_future_labels_and_no_invented_proofs(self):
        from scripts.replay_diversity import choose, compare
        from collections import Counter
        original = self.fixture()
        changed = deepcopy(original)
        for r in changed:
            r.update(priced=not r['priced'], proof=False, positive=True)
        for method in ('observed','family','stratified','liquidity','combined'):
            def select(rows):
                return [r['pair'] for r in choose(rows,2,method,Counter(),Counter())]
            self.assertEqual(select(original),select(changed))
            self.assertEqual(len(select(original)),2)
        results = compare([original],2,True)
        self.assertEqual(results['observed']['families'],1)
        self.assertEqual(results['stratified']['domains'],2)
        self.assertEqual(results['combined']['domains'],2)
        self.assertEqual(results['combined']['new_vs_observed_proofs'],1)
        for r in original:
            r['proof'] = None
        self.assertIsNone(compare([original],2,False)['family']['new_vs_observed_proofs'])

    def test_revisit_and_threshold_are_separate(self):
        from scripts.replay_diversity import compare
        rows = self.fixture()
        a = compare([rows[:2], [rows[0],rows[-1]]],2,False)['observed']
        self.assertEqual((a['pair_repeats'],a['same_family_new_pairs'],a['families'],a['unknown_family']),
                         (1,1,1,1))

    def test_different_deadlines_same_asset_group(self):
        from scripts.replay_diversity import economic_family
        self.assertEqual(economic_family('crypto','events:1','Will Bitcoin reach $110k in May?'),
                         economic_family('crypto','events:2','Will BTC hit $90k in June?'))
        self.assertNotEqual(economic_family('sports','events:1','Total 10'),
                            economic_family('sports','events:2','Total 10'))
        self.assertIsNone(economic_family('crypto','events:3','Asset unknown'))
