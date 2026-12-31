"""Offline synthetic day-versus-week leads. No proof, prices or calendar lookup."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import test_equity_research as base
from polyarb.market_catalog import connection
from polyarb.equity_research import explore
from polyarb.util import Blocked


def lead(mid, level, period, event):
    m = base.market(mid, level, event)
    if period == 'day':
        title = 'SpaceX (SPCX) closes above ___ on January 29?'
        question = 'Will SpaceX (SPCX) close above $' + level + ' on January 29?'
        body = base.TEXT.replace('<period>', 'January 29, 2027')
    else:
        title = 'Will SpaceX (SPCX) finish week of January 25 above___?'
        question = title.replace('___', ' $' + level)
        body = base.TEXT.replace('<period>', 'final trading day of the week')
    body = body.replace('<issuer>', 'SpaceX (SPCX)').replace('<feed>', base.SOURCE)
    m.update(question=question, description=body)
    m['events'][0].update(title=title, description=body)
    return m


class ClosingPeriods(TestCase):
    def setUp(self):
        self.db = self.enterContext(connection(Path(self.enterContext(TemporaryDirectory()))/'index'))
        self.put = lambda *rows: base.EquityResearch.put(self, *rows)
        self.a = lead(24, '180', 'week', '810')
        self.b = lead(25, '175', 'day', '811')
        self.enterContext(patch.dict('polyarb.equity_research.BODIES', {
            'week': sha256(base.TEXT.replace('<period>', 'final trading day of the week').encode()).hexdigest(),
            'day': sha256(base.TEXT.encode()).hexdigest(),
        }))

    def read(self, **kwargs):
        return explore(self.db, periods=True, **kwargs)

    def detail(self):
        return self.read(key=self.read()['rows'][0]['id'])

    def test_singletons_can_be_compared_without_becoming_a_proof(self):
        self.put(self.a, self.b)
        self.assertEqual(explore(self.db)['total'], 0)
        self.assertEqual(self.read()['total'], 1)
        self.assertEqual(self.read(search='811')['total'], 1)
        self.assertEqual(self.read(search='810')['total'], 1)
        self.assertEqual(self.read(search='not-there')['total'], 0)
        pair = self.detail()
        self.assertEqual([pair[x]['id'] for x in 'ab'], ['24','25'])
        info = pair['analysis']
        self.assertEqual(info['periods'], ['week','day'])
        self.assertEqual(info['events'], ['810','811'])
        self.assertIsNone(info['trading_day_verified'])
        self.assertEqual(info['at_high'], dict(forward=2, reverse=0))
        self.assertEqual(info['separate_close']['forward'], 0)
        self.assertEqual(pair['status'], 'unreviewed')
        self.assertFalse(info['admission'])
        self.assertIsNone(info['priceable'])
        self.assertIsNone(pair['last_request'])
        with self.assertRaisesRegex(Blocked,'equity_pair_changed'):
            explore(self.db, key=pair['id'])

    def test_equal_thresholds_do_not_claim_a_reverse_zero_under_a_common_close(self):
        self.put(self.a, lead(25,'180','day','811'))
        info = self.detail()['analysis']
        self.assertTrue(info['equal_targets'])
        self.assertEqual(info['at_high'], dict(forward=1, reverse=1))
        self.assertEqual(info['at_low'], info['at_high'])
        self.assertEqual(info['separate_close']['forward'], 0)

    def test_both_directions_and_tie_break_without_counting_extra_levels(self):
        other = lead(23,'170','week','810')
        self.put(other, self.b, self.a)
        self.assertEqual(self.read()['total'], 1)
        info = self.detail()['analysis']
        self.assertEqual(info['periods'], ['day','week'])
        self.assertEqual((info['high'], info['low']), ('175','170'))
        self.assertEqual(explore(self.db)['total'], 1)
        self.assertEqual(self.read()['study']['periods']['overlap'], 1)

    def test_different_starts_are_disclosed_without_rejection(self):
        self.a['startDate']='2026-12-24T00:00:03Z'
        self.put(self.a, self.b)
        before = self.detail()
        self.assertEqual(before['analysis']['start_gap_seconds'], 3)
        self.b['startDate']='2026-12-24T00:00:04Z'
        self.put(self.b)
        with self.assertRaisesRegex(Blocked,'equity_pair_changed'):
            self.read(key=before['id'])

    def test_identity_errors_and_ambiguous_context_fail_closed(self):
        self.put(self.a)
        for field,value in [('conditionId',self.a['conditionId']),('positionIds',self.a['positionIds']),
                            ('additionalContext','override'),('fallbackResolutionType','none'),
                            ('endDate','2027-01-30T21:00:00Z'),('groupItemTitle','$200')]:
            with self.subTest(field=field):
                self.put(dict(self.b, **{field:value}))
                self.assertEqual(self.read()['total'],0)
        self.put(self.b, lead(27,'176','day','812'))
        self.assertEqual(self.read()['total'],0)
        self.assertEqual(self.read()['study']['periods']['excluded']['ambiguous'],1)

    def test_same_event_or_different_closing_time_cannot_pair(self):
        self.put(self.a, lead(25,'175','day','810'))
        self.assertEqual(self.read()['total'],0)
        changed = deepcopy(self.b)
        changed['endDate']=changed['events'][0]['endDate']='2027-01-29T18:00:00Z'
        self.put(changed)
        self.assertEqual(self.read()['total'],0)

    def test_listing_before_other_leg_existed_is_not_overlapping_evidence(self):
        self.b['startDate']='2026-12-28T14:00:00Z'
        self.a['_fetched_at']='2026-12-27T18:00:00Z'
        self.put(self.a,self.b)
        self.assertEqual(self.read()['total'],0)
        self.assertEqual(self.read()['study']['periods']['excluded']['disjoint_snapshots'],1)

    def test_duplicate_titles_without_both_full_rule_bodies_cannot_be_compared(self):
        self.b['description']+=' A condition not in the pinned rule.'
        self.b['events'][0]['description']=self.b['description']
        self.put(self.a,self.b)
        self.assertEqual(self.read()['total'],0)
        self.assertEqual(self.read()['study']['exclusions']['rule_text'],1)

    def test_disjoint_nearest_level_does_not_hide_a_valid_next_level(self):
        self.b['startDate']='2026-12-28T14:00:00Z'
        self.a['_fetched_at']='2026-12-27T18:00:00Z'
        self.put(self.a,self.b,lead(26,'190','week','810'))
        self.assertEqual(self.detail()['a']['id'],'26')
