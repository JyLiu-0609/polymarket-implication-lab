import json
import tempfile
import unittest

from polyarb.journal import render
from polyarb.store import Store
from polyarb.survey import price_stages, report
from polyarb.util import ROOT, dec, load_config


class JournalTests(unittest.TestCase):
    def test_recount_first_eight_rounds_and_timing_sensitivity(self):
        sample=json.loads((ROOT/'data/activity_sample_20261222.json').read_text())
        rounds=sample['rounds']
        self.assertEqual((len(rounds),sum(r['new_ids'] for r in rounds),sum(r['new_groups'] for r in rounds)),
                         (8,7694,6))
        self.assertEqual(sum(dec(r['verified_seconds']) for r in rounds),dec('387.065'))
        rows=[r for group in rounds for r in group['requests']]
        self.assertEqual((len(rows),sum(r[0] for r in rows)),(106,16))
        self.assertEqual([sum(r[i]=='no_positive_size' for r in rows) for i in (1,2,3)],[11,14,20])
        self.assertFalse(any('positive_conditional_quote' in r for r in rows))
        priced=[r for r in rows if r[5] is not None]
        self.assertEqual((len(priced),sum(r[0] for r in priced),sum(r[4] for r in priced)),(25,8,14))
        for first,strict,_,_,recovered,gross,fees,net in rows:
            if recovered:
                self.assertIn(strict,('stale_book','asynchronous_books'))
            if recovered or strict=='no_positive_size':
                self.assertTrue(dec(net)<=dec(fees)<=dec(gross)<0)
            else:
                self.assertEqual((gross,fees,net),(None,None,None))

    def test_stages_use_all_sizes_once_and_never_count_unpriced_or_controls(self):
        def quote(gross,spend,net):
            return dict(quantity=10,a=dict(notional=4),b=dict(notional=gross),
                        spend=spend,net_floor=net)
        def candidate(*rows):
            return dict(first_quote=True,curve=dict(rows=rows))
        loss=quote('6','10.1','-0.17')
        small=quote('5.94','9.96','-0.03')
        edge=quote('5.90','9.92','0.01')
        rows=[dict(first_quote=False),dict(curve=dict(rows=[edge])),candidate(loss),
              dict(candidate(quote('5.99','10','-0.07')),first_quote=False,revisit_hint_cost='0.9'),
              candidate(loss,small),candidate(small,edge,edge)]
        p=price_stages(rows,load_config())
        self.assertEqual([p[k] for k in ('requests','priced','gross','after_fees','qualified')],[5,4,3,2,1])
        self.assertEqual((p['priority_requests'],p['priority_priced'],p['priority_gross']),(1,1,1))

    def test_journal_never_exports_raw_text_or_fills_holes_with_zero_profit(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(directory)
            at='2024-01-02T16:10:20+00:00'
            store.put('scout_round','one',dict(at=at,new=5,first_groups=1,stream={},blocked={'private key':1},
                survey=dict(started=at,day='2024-01-03',indexed={},price_stages=dict(requests=1),
                            rows=[['secret','b','rates','family',True,False,False,False]],
                            new_events=[['family','rates','do not share']])))
            store.put('scout_round','early',dict(id='early',at=at,new=1,first=2,repeat=1,valid=1,
                                                positive=0,trades=0,stream=dict(covered_seconds=7)))
            text=render(store,'2024-01-03',2)
            self.assertIn('2024-01-02 | No sample | 0 | —',text)
            self.assertIn('00:10:20 | 2 | 7.000 | 1 | 6 | — | 3 | 1 | 1 |',text)
            self.assertNotRegex(text,'secret|private key|do not share|family')
            self.assertEqual(report(store,'2024-01-03')['price_stages']['rounds'],1)
            with self.assertRaises(ValueError):
                render(store,'2024-01-03',32)
