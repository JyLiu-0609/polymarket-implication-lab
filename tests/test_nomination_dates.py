"""Explicit disagreement, uncertain dates and consistent clocks in offline leads."""
import json
from pathlib import Path
import tempfile
import unittest

from polyarb.catalog_study import verified_frontier
from polyarb.market_catalog import connection, save
from polyarb.research_explorer import nominations
from polyarb.store import Store
from polyarb.util import Blocked, load_config
from test_market_catalog import market


class DeadlineReceipts(unittest.TestCase):
    NOW = 1798190000

    def setUp(self):
        p = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(p/'collector')
        with self.store.connect() as db:
            db.execute('CREATE TABLE quoted_groups(family TEXT PRIMARY KEY)')
        self.db = self.enterContext(connection(p/'index'))
        self.legs = []
        for i, label, end in [
            (501, 'January 31, 2027', '2027-02-01T04:59:00Z'),
            (502, 'February 28, 2027', '2027-03-01T04:59:00Z')
        ]:
            self.legs.append(dict(market(i), question=f'Test model release by {label}?',
                                  groupItemTitle=label, endDate=end,
                                  createdAt='2026-11-20T02:00:00Z', events=[dict(id='10',title='Test')],
                                  fallbackResolutionType='split',resolutionMechanism='oracle',
                                  description='Yes if released between market creation and the specified date, 11:59 PM ET.'))

    def discover(self):
        cfg = load_config()
        save(self.db,self.legs,cfg,self.NOW,self.NOW,'collector_pool')
        result = verified_frontier(self.db, Store.readonly(self.store.directory),
                                   dict(id='r',config=cfg), now=self.NOW,include_retained=True)
        self.assertEqual(result['book_calls'],0)
        self.assertEqual(result['by_status'],{'unreviewed':1})
        self.assertEqual(result['proof_checks'],{})
        page = nominations(self.db, frontier=True)
        row = page['rows'][0]
        detail = nominations(self.db, frontier=True, key=row['id'])
        self.assertIsNone(detail['last_request'])
        return page, row, detail

    def test_inverted_directory_keeps_order_but_does_not_assert_early_to_late(self):
        self.legs[0]['endDate']='2027-04-01T03:59:00Z'
        _, row, detail = self.discover()
        self.assertEqual([detail[k]['id'] for k in ('a','b')],['502','501'])
        self.assertEqual(detail['reason'],'deadline_order_conflict')
        self.assertEqual(row['deadline'],detail['deadline'])
        d=detail['deadline']
        self.assertEqual((d['state'],d['title_order'],d['catalog_order']),('order_conflict','later','earlier'))
        self.assertEqual([leg['title_date'] for leg in d['legs']],['2027-02-28','2027-01-31'])
        self.assertTrue(d['legs'][1]['catalog_et'].startswith('2027-03-31T23:59:00-04:00'))
        self.assertFalse(d['admission'])

    def test_old_row_diagnostic_never_rewrites_the_preserved_review(self):
        self.legs[0]['endDate']='2027-04-01T03:59:00Z'
        _,row,_=self.discover()
        self.update(lambda x:x['review'].update(reason='shared_rule_deadline_candidate'))
        before=self.db.total_changes
        detail=nominations(self.db,key=row['id'],frontier=True)
        self.assertEqual(detail['review']['reason'],'shared_rule_deadline_candidate')
        self.assertEqual(detail['deadline']['state'],'order_conflict')
        self.assertEqual(before,self.db.total_changes)

    def test_time_only_and_missing_history_never_upgrade_status(self):
        _, row, detail = self.discover()
        d=detail['deadline']
        self.assertEqual(d['state'],'nested_time_only')
        self.assertEqual(d['title_order'],'earlier')
        self.assertIsNone(d['gap'])
        self.assertFalse(d['admission'])
        self.assertEqual(row['status'],'unreviewed')

    def test_uncovered_start_is_not_mistaken_for_containment(self):
        self.legs[1]['createdAt']='2026-11-21T02:00:00Z'
        _,_,detail=self.discover()
        self.assertEqual(detail['deadline']['state'],'history_needed')
        self.assertEqual(detail['deadline']['gap'],[m['createdAt'] for m in self.legs])

    def test_title_without_year_stays_unknown(self):
        for m in self.legs:
            m['question']=m['question'].replace(', 2027','')
        _,_,detail=self.discover()
        self.assertIsNone(detail['deadline']['title_order'])
        self.assertNotEqual(detail['deadline']['state'],'nested_time_only')

    def update(self,change):
        body=json.loads(self.db.execute('SELECT body FROM nominations').fetchone()[0])
        change(body)
        self.db.execute('UPDATE nominations SET body=?',(json.dumps(body),))

    def test_same_rule_id_but_changed_label_invalidates_list_pin(self):
        page,row,_=self.discover()
        self.update(lambda x:x['markets'][0].update(groupItemTitle='March 31, 2027'))
        with self.assertRaisesRegex(Blocked,'nomination_batch_changed'):
            nominations(self.db,frontier=True,key=row['id'],expected_batch=page['frontier']['version'])

    def test_reverse_gap_is_never_presented_as_forward(self):
        from polyarb.deadline_windows import nomination_dates
        self.legs[1]['createdAt']='2026-12-02T00:10:00Z'
        d=nomination_dates(*reversed(self.legs))
        self.assertEqual(d['state'],'reverse_order')
        self.assertIsNone(d['gap'])
        self.assertFalse(d['admission'])

    def test_missing_clock_and_equivalent_offsets(self):
        from polyarb.deadline_windows import nomination_dates
        a,b=self.legs
        for value in (None,'2027-01-31T23:59:00','invalid'):
            d=nomination_dates(dict(a,endDate=value),b)
            self.assertEqual(d['state'],'insufficient_dates')
            self.assertIsNone(d['legs'][0]['catalog_et'])
        d=nomination_dates(dict(a,endDate='2027-01-31T23:59:00-05:00'),b)
        self.assertEqual(d['state'],'nested_time_only')
        self.assertFalse(d['admission'])
