import unittest
from scripts.summarize_quote_transports import frozen_rows, one_check_policy, paired_detail

class HeldOut(unittest.TestCase):
    def setUp(self):
        self.design = dict(started='2026-12-25T00:00:00+00:00', planned_seconds=60,
                           pairs=[['11','12'],['22','22']], interval_seconds=20)
        self.rows = [dict(at=f'2026-12-25T00:00:{t:02}+00:00', elapsed_seconds=t,
                          pair=p, results={'websocket':{'status':'no_positive_size'}})
                     for t in [1,21] for p in self.design['pairs']]

    def test_no_late_request_or_partial_pairing(self):
        late = dict(self.rows[0], at='2026-12-25T00:01:01+00:00',elapsed_seconds=61)
        self.assertEqual(frozen_rows(self.design,self.rows+[late]),self.rows)
        for rows in (self.rows[:-1],self.rows+[self.rows[1]],
                     self.rows+[dict(self.rows[-1],pair=['11','13'])]):
            with self.assertRaises(ValueError):
                frozen_rows(self.design,rows)

    def test_missing_checks_do_not_become_priceable(self):
        w={(1,'11','12')}
        events={(1,'22','22'):'no_positive_size'}
        rows=paired_detail(self.design['pairs'],[1],w,events)
        self.assertEqual(rows[0]['lost'],1)
        self.assertEqual(rows[0]['untriggered'],1)
        self.assertEqual(rows[1]['gained'],1)
        self.assertTrue(rows[1]['control'])
        self.assertFalse(rows[0]['control'])
        self.assertIsNone(paired_detail(self.design['pairs'],[],set(),{})[0]['gained'])

    def test_exact_filing_lines_and_direction(self):
        from unittest.mock import patch
        from polyarb.expanded import FILING_LINES, filing, nested
        def market(mid):
            return dict(id=mid,events=[dict(id=FILING_LINES[mid][0])],
                        resolutionMechanism='oracle',negRisk=False)
        a,b=market('7360425'),market('7360424')
        self.assertIsNone(filing(a))
        with patch('polyarb.markets.rule_hash',side_effect=lambda m:FILING_LINES[m['id']][1]):
            self.assertEqual(nested(a,b)['status'],'proven')
            self.assertEqual(nested(b,a)['status'],'rejected')
            self.assertIsNone(nested(a,market('7401645')))
            for change in [dict(events=[]),dict(events=[dict(id='other')]),
                           dict(clarifications=['changed']),dict(negRisk=True),
                           dict(voidPolicy='changed'),dict(sportsMarketType='totals')]:
                self.assertIsNone(filing(dict(a,**change)))

    def test_respect_both_clocks_and_budget(self):
        late=[dict(x,elapsed_seconds=60) for x in self.rows[2:]]
        self.assertEqual(frozen_rows(self.design,self.rows[:2]+late),self.rows[:2])
        with self.assertRaises(ValueError):
            frozen_rows(self.design,list(reversed(self.rows)))
        with self.assertRaises(ValueError):
            frozen_rows(dict(self.design,interval_seconds=60),self.rows)

    def test_raw_ask_partial_sweep_and_insufficient_depth(self):
        from scripts.check_heldout_depth import cost, D
        asks={D('0.2'):D('1.019'),D('0.3'):D('2')}
        self.assertEqual(cost(asks,D('1.5'),D('.01')),D('.349'))
        with self.assertRaises(ValueError):
            cost(asks,D('3.02'),D('.01'))

    def test_nomination_refuses_unbound_catalog(self):
        from scripts.heldout_families import measure
        with self.assertRaisesRegex(ValueError,'catalog digest'):
            measure({},'mismatch')

    def test_one_check_first_trigger_never_falls_back_after_rejection(self):
        a,b,c,d=[(i,'1','2') for i in range(4)]
        plan={a:'stale_book',b:'no_positive_size',c:'no_positive_size',d:'stale_book'}
        triggers={a:'no_positive_size',b:'no_feasible_size:over_budget'}
        result=one_check_policy(plan,triggers)
        self.assertEqual(result['slots'],4)
        self.assertEqual(result['triggered_checks'],2)
        self.assertEqual(result['scheduled_fallbacks'],2)
        self.assertEqual(result['periodic_priced'],2)
        self.assertEqual(result['policy_priced'],2)
        self.assertEqual(result['gained'],1)
        self.assertEqual(result['lost'],1)
