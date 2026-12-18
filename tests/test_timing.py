import json
import tempfile
import unittest
from collections import Counter

from polyarb import timing
from polyarb.markets import rule_hash
from polyarb.store import Store
from polyarb.util import Blocked, ROOT, dec, load_config


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.data=json.loads((ROOT/'data/timing_trial.json').read_text())
        self.cfg=load_config()
        case=self.data['examples'][0]
        self.a,self.b=case['markets']
        self.ra,self.rb=case['books']
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(tmp.name)

    def evaluate(self):
        return timing.evaluate(self.a,self.b,self.ra,self.rb,self.cfg)

    def test_public_sample_recount(self):
        d=self.data
        rows=[dict(zip(d['columns'],v,strict=True)) for v in d['rows']]
        self.assertEqual(len({tuple(sorted((r['a'],r['b']))) for r in rows}),436)
        self.assertEqual(Counter(r['strict'] for r in rows),d['summary']['totals']['strict_reasons'])
        for k,n in [('strict',32),('s5',38),('s10',42)]:
            self.assertEqual(sum(timing.priced(r,k) for r in rows),n)
            self.assertFalse(any(r[k]=='positive_conditional_quote' for r in rows))
        self.assertFalse(any(r['without'] for r in rows))
        self.assertEqual(Counter(r['strict'] for r in rows if r['recovered']),
                         dict(asynchronous_books=3,stale_book=11))
        self.assertEqual(len(d['repeated']),91)
        skew=[r for r in d['repeated'] if r[2]=='asynchronous_books']
        self.assertEqual((len(skew),sum(r[4] for r in skew),sum(r[4] and r[5] for r in skew)),(9,8,7))
        self.assertFalse(any(r[6] for r in skew))

    def test_real_same_response_time_gap(self):
        r=self.evaluate()
        self.assertTrue(r['same_response'])
        self.assertEqual([r['exchange_gap'],r['arrival_gap']],[6.557,0])
        self.assertEqual(r['strict'],r['s5'])
        self.assertEqual(r['strict'],'asynchronous_books')
        self.assertEqual(r['s10'],'no_positive_size')
        self.assertEqual(self.cfg['max_book_skew_seconds'],2)

    def test_exchange_sensitivity_cannot_bypass_receipt_latency_or_age(self):
        self.ra['received_at']+=3
        self.assertEqual(self.evaluate()['s10'],'asynchronous_books')
        self.ra['sent_at']-=4
        self.assertEqual(self.evaluate()['s10'],'request_latency_exceeded')
        self.ra['sent_at']+=4
        self.ra['raw']['timestamp']=int((self.ra['received_at']-31)*1000)
        self.assertEqual(self.evaluate()['s10'],'stale_book')

    def test_cost_precedes_buffer(self):
        c=self.data['examples'][1]
        r=timing.evaluate(*c['markets'],*c['books'],self.cfg)
        self.assertEqual((r['quantity'],r['spend'],r['reserve'],r['net']),
                         tuple(map(dec,['8.63','11.4112','0.06315','-2.84435'])))
        self.assertFalse(r['without'])
        self.assertEqual(dec(10)-dec(self.cfg['fixed_cost'])-10*dec(self.cfg['buffer_per_pair'])
                         -dec(self.cfg['min_net_profit']),dec('9.92'))

    def test_tampering_and_stop(self):
        s=self.store
        refs=[s.evidence('book',v) for v in (self.ra,self.rb)]
        c=dict(a=self.a['id'],b=self.b['id'],first_quote=True,constraint_ids=refs,
               review=dict(status='proven',rule_hash_a=rule_hash(self.a),rule_hash_b=rule_hash(self.b)),
               quote_error='asynchronous_books')
        s.put('scout_round','one',dict(id='one'))
        s.put('run','one',dict(candidates=[c],config=self.cfg))
        s.put('run_markets','one',{m['id']:m for m in (self.a,self.b)})
        self.assertEqual(timing.gaps(s,c)['exchange'],6.557)
        self.assertEqual(timing.saved(s)['totals']['s10']['priced'],1)
        s.put('book',refs[0],self.rb)
        self.assertIsNone(timing.gaps(s,c))
        self.assertEqual(timing.saved(s)['skipped'],{'missing_or_invalid_book_record':1})
        for k in ('watch','emergency_stop'):
            s.put('control',k,True)
            with self.assertRaisesRegex(Blocked,'requires_idle'):
                timing.resample(s,self.cfg,{})
            s.put('control',k,False)
        self.assertFalse(s.trades())
