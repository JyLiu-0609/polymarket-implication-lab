import unittest

from scripts.quote_window_study import study


def verdict(status, at=None):
    row = dict(status=status,priced=status in ('no_positive_size','positive_conditional_quote'),
               positive=status=='positive_conditional_quote')
    if at is not None:
        row['at'] = at
    return row


class QuoteWindows(unittest.TestCase):
    def setUp(self):
        blocked = verdict('stale_book')
        self.rows = [
            dict(rest=verdict('no_positive_size'),periodic=[],trigger=[]),
            dict(rest=blocked,periodic=[verdict('no_positive_size',10)],
                 trigger=[verdict('stale_book',4),verdict('positive_conditional_quote',15)]),
            dict(rest=blocked,periodic=[verdict('unverified_tick',3)], trigger=[]),
            dict(rest=blocked,excluded='no_eligible_pairs'),
        ]

    def test_later_price_never_backfills_earlier_cutoff(self):
        result = study(self.rows,(5,10,15))
        a,b,c = (row['arms'] for row in result['cutoffs'])
        self.assertEqual(result['requests'],4)
        self.assertEqual(result['no_follow_window'],{'no_eligible_pairs':1})
        self.assertEqual(a['periodic']['priced_requests'],1)
        self.assertEqual(a['periodic']['initially_blocked_no_verified_check'],3)
        self.assertEqual(a['periodic']['attempted_checks'],1)
        self.assertEqual(a['periodic']['verified_outcome_checks'],0)
        self.assertEqual(b['periodic']['recovered'],1)
        self.assertEqual(b['trigger']['recovered'],0)
        self.assertEqual(result['cutoffs'][1]['trigger_vs_periodic'],{'gained':0,'lost':1})
        self.assertEqual(b['trigger']['qualified_requests'],0)
        self.assertEqual(c['trigger']['recovered_by_initial_status'],{'stale_book':1})
        self.assertEqual(c['trigger']['qualified_requests'],1)
        self.assertEqual(c['trigger']['lost_vs_full_periodic'],0)

    def test_counts_every_initial_block_once_per_cutoff(self):
        report = study(self.rows)
        for cutoff in report['cutoffs']:
            for arm in cutoff['arms'].values():
                self.assertEqual(report['initial_blocked'],arm['recovered']+
                                 arm['initially_blocked_checked_no_price']+
                                 arm['initially_blocked_no_verified_check'])

    def test_refuses_inconsistent_outcomes_or_chronology(self):
        self.rows[1]['trigger'].reverse()
        with self.assertRaisesRegex(ValueError,'chronology'):
            study(self.rows)
        self.rows[1]['trigger'].reverse()
        self.rows[2]['periodic'][0]['priced']=True
        with self.assertRaisesRegex(ValueError,'outcome'):
            study(self.rows)
