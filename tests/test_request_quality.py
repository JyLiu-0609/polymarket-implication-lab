import tempfile
import unittest

from polyarb.store import Store
from polyarb.survey import report


class DailyQuoteQuality(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()))

    def save(self, key, rows, recovered=None, **changes):
        audit = dict(day='2026-12-23', started='2026-12-23T01:00:00Z', rows=rows, indexed={})
        if recovered is not None:
            audit['recovered'] = recovered
        data = dict(id=key, at='2026-12-23T01:00:05Z', new=2, first_groups=0, stream={},
                    valid=sum(row[5] for row in rows), survey=audit,
                    blocked={'stale_book': sum(not row[5] for row in rows)})
        self.store.put('scout_round', key, {**data, **changes})

    def test_first_attempt_is_distinct_from_later_success_and_same_round_rescue(self):
        self.save('r1', [
            ['a','b','rates','events:1',True,False,False,False],
            ['c','d','rates','events:1',True,True,False,False],
            ['e','f','stocks','events:2',True,True,False,False],
        ], [['c','d','asynchronous_books']])
        self.save('r2', [['a','b','rates','events:1',False,True,True,False]], [])
        self.save('r3', [['a','b','rates','events:1',False,True,False,False]], [])
        daily = report(self.store, '2026-12-23', activity=True)
        self.assertEqual(daily['first_priced'], 3)  # Historical eventual result is preserved.
        q = daily['request_quality']
        self.assertEqual((q['first']['requests'], q['first']['priced'], q['first']['positive']), (3,2,0))
        self.assertEqual(q['first']['recovered'], 1)
        self.assertEqual(q['first']['initial'], 1)
        self.assertEqual(q['later_priced'], 1)
        self.assertEqual(q['revisit']['priced'], 2)
        self.assertEqual(q['by_topic']['rates']['first']['groups'], 1)
        self.assertEqual(q['by_topic']['rates']['first']['priced'], 1)
        self.assertEqual(q['by_topic']['stocks']['first']['initial'], 1)
        self.assertEqual(q['reasons']['asynchronous_books'], {'initial':1,'recovered':1,'remaining':0})
        self.assertEqual(q['reasons']['stale_book'], {'initial':1,'recovered':0,'remaining':1})

    def test_missing_recovery_record_keeps_known_final_and_unknown_initial(self):
        self.save('r1', [['a','b','rates','unclassified',True,True,False,False]])
        q = report(self.store,'2026-12-23', activity=True)['request_quality']
        self.assertIsNone(q['first']['initial'])
        self.assertIsNone(q['first']['recovered'])
        self.assertEqual(q['first']['priced'], 1)
        self.assertEqual(q['first']['groups'], 0)
        self.assertEqual(q['unknown_rounds'], 1)
        self.assertIsNone(q['reasons'])

    def test_contradictory_or_duplicate_recovery_cannot_inflate_recovered_prices(self):
        for recovery in ([['x','y','stale_book']], [['a','b','stale_book']]*2, [['a','b','stale_book']]):
            self.save('r1', [['a','b','rates','events:1',True,False,False,False]], recovery)
            q = report(self.store,'2026-12-23',activity=True)['request_quality']
            self.assertEqual(q['unknown_rounds'], 1)
            self.assertIsNone(q['first']['initial'])
            self.assertIsNone(q['reasons'])

    def test_missing_failure_totals_do_not_assign_failures_to_sectors(self):
        self.save('r1', [['a','b','rates','events:1',True,False,False,False]], [], blocked={})
        q = report(self.store,'2026-12-23', activity=True)['request_quality']
        self.assertIsNone(q['reasons'])
        self.assertEqual(q['first']['priced'], 0)

    def test_empty_day_has_no_request_statistics(self):
        self.assertIsNone(report(self.store,'2026-12-23',activity=True)['request_quality'])


    def test_report_reuses_existing_read_snapshot_during_collector_publication(self):
        self.save('r1', [['a','b','rates','events:1',True,False,False,False]], [])
        with Store.readonly(self.store.directory).snapshot() as view:
            self.save('r2', [['a','b','rates','events:1',False,True,False,False]], [])
            daily = report(view, '2026-12-23', activity=True)
        self.assertEqual(daily['rounds'], 1)
        self.assertEqual(daily['request_quality']['later_priced'], 0)
        current = report(self.store, '2026-12-23', activity=True)
        self.assertEqual(current['request_quality']['later_priced'], 1)
