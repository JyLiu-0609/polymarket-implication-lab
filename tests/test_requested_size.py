"""Synthetic book fixtures cover requested size and view-only precision boundaries."""
from copy import deepcopy
from decimal import Decimal as D
import json
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import test_workbench
from polyarb import workbench
from polyarb.demo import DEMO_NOW
from polyarb.util import Blocked, digest, dumps


class RequestedSize(TestCase):
    def setUp(self):
        self.fx=test_workbench.WorkbenchTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.enterContext(patch('polyarb.certificates.utc',return_value=DEMO_NOW))
        self.archive=self.fx.history

    def save(self,size='12',**kw):
        row=json.loads(dumps(self.fx.run_sample(quantity=size,**kw)))
        self.archive.save(row)
        return row

    def test_a_profitable_grid_does_not_price_the_requested_quantity(self):
        row=self.save()
        self.assertEqual(row['status'],'positive_conditional_quote')
        self.assertIsNone(row['requested'])
        self.assertEqual(row['quantity_error'],'below_minimum_cash')
        item=self.archive.browse(priced_only=True)['rows'][0]
        self.assertEqual(item['size_state'],'other_only')
        self.assertEqual(item['quantity'],'12')
        self.assertEqual(item['size_gate'],'below_minimum_cash')
        self.assertEqual(self.archive.read(row['id']),row)

    def test_request_hit_and_unknown_are_distinct(self):
        priced=self.save('20')
        rules=self.save('20',rules_only=True)
        items={r['id']:r for r in self.archive.browse()['rows']}
        self.assertEqual(items[priced['id']]['size_state'],'requested')
        self.assertIsNone(items[rules['id']]['size_state'])
        self.assertNotIn('size_detail',workbench.study_view(rules))
        self.assertEqual(self.archive.browse(priced_only=True)['total'],1)

    def test_request_and_trials_are_bound_to_same_unmodified_evidence(self):
        row=self.save()
        before=self.archive.path.read_bytes()
        detail=workbench.study_view(self.archive.read(row['id'],include_replay=True))['size_detail']
        self.assertEqual(detail['revision'],digest(row))
        self.assertEqual(detail['quantity'],'12')
        self.assertEqual(detail['barriers'],[dict(leg='A',reason='below_minimum_cash',
            measured='4.20',minimum='5',gap='0.80')])
        small=self.archive.reprice(row['id'],'14.28')
        self.assertIsNone(small['quote'])
        self.assertEqual(small['barriers'][0]['gap'],'0.0020')
        good=self.archive.reprice(row['id'],'14.29')
        self.assertEqual(good['barriers'],[])
        self.assertEqual(good['quote']['quantity'],'14.29')
        for trial in (small,good):
            self.assertEqual(trial['revision'],detail['revision'])
        self.assertEqual(before,self.archive.path.read_bytes())

    def test_show_two_cash_failures_without_manufacturing_a_quote(self):
        r=self.save()
        test=self.archive.reprice(r['id'],'6')
        self.assertEqual([v['leg'] for v in test['barriers']],['A','B'])
        self.assertEqual([D(v['gap']) for v in test['barriers']],[D('2.9'),D('1.7')])
        self.assertIsNone(test['quote'])

    def test_multi_level_not_top_ask_and_no_fractional_remainder_transfer(self):
        book=self.fx.books['demo-150-no']
        book['raw']['asks']=[dict(price='0.21',size='5.009'),dict(price='0.35',size='100')]
        book.pop('snapshot_id')
        book['snapshot_id']=digest(book)
        row=self.save()
        out=self.archive.reprice(row['id'],'12.01')
        self.assertEqual(out['reason'],'below_minimum_cash')
        self.assertEqual(D(out['barriers'][0]['measured']),D('5')*D('.21')+D('7.01')*D('.35'))
        self.assertNotEqual(D(out['barriers'][0]['measured']),D('12.01')*D('.21'))

    def test_distinguish_short_shares_depth_and_budget(self):
        row=self.save()
        for size,gate in [('1','below_minimum_shares'),('900','insufficient_ask_depth'),('100','over_budget')]:
            with self.subTest(size=size):
                trial=self.archive.reprice(row['id'],size)
                self.assertIsNone(trial['quote'])
                self.assertEqual(trial['reason'],gate)
                barriers=trial['barriers']
                self.assertEqual([v['reason'] for v in barriers],[] if gate=='over_budget' else [gate,gate])

    def test_invalid_price_does_not_get_a_success_label_or_suppress_a_neighbor(self):
        good=self.save('20')
        altered=deepcopy(self.save('21'))
        altered['requested']['spend']='0'
        with sqlite3.connect(self.archive.path) as db:
            db.execute('UPDATE samples SET body=? WHERE id=?',(dumps(altered),altered['id']))
        index={r['id']:r for r in self.archive.browse()['rows']}
        self.assertEqual(index[good['id']]['size_state'],'requested')
        self.assertEqual(index[altered['id']]['size_state'],'unverified')
        with self.assertRaises(Blocked):
            self.archive.reprice(altered['id'],'12')
