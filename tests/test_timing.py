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


    def test_rest_size_check_distinguishes_depth_and_limit_without_a_quote(self):
        # The retained example is asynchronous, irrespective of available size.
        def report(left,cap='1000',step='0.01'):
            right=self.rb
            refs=[self.store.evidence('book',r) for r in (left,right)]
            c=dict(a=self.a['id'],b=self.b['id'],constraint_ids=refs,
                   rule_hash_a=rule_hash(self.a),rule_hash_b=rule_hash(self.b))
            markets={m['id']:m for m in (self.a,self.b)}
            cfg=dict(self.cfg,max_shares=cap,quantity_step=step)
            data=timing.rest_capacity(self.store,c,markets,cfg)
            self.assertIsNone(timing.rest_capacity(self.store,dict(c,rule_hash_a='other'),markets,cfg))
            self.store.put('book',refs[0],self.rb)
            self.assertIsNone(timing.rest_capacity(self.store,c,markets,cfg))
            return data
        self.assertEqual(report(self.ra)['limits'],[])
        self.assertEqual(report(self.ra,cap='1')['limits'],['share_cap'])
        self.assertEqual(self.evaluate()['strict'],'asynchronous_books')
        tiny=dict(self.ra,raw=dict(self.ra['raw'],asks=[dict(price='0.5',size='0.019')]))
        narrow=report(tiny,cap='1')
        self.assertEqual(narrow['limits'],['a','share_cap'])
        self.assertEqual(dec(narrow['depth'][0]),dec('0.01'))
        self.assertNotIn('net_floor',narrow)
        self.assertIsNone(report(dict(self.ra,raw={k:v for k,v in self.ra['raw'].items() if k!='asks'})))
        self.assertEqual(report(dict(self.ra,raw=dict(self.ra['raw'],asks=[])))['limits'],['a'])
        self.assertIsNone(report(self.ra,step='0'))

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

    def diagnose(self, left=None, right=None):
        refs=[self.store.evidence('book',r) for r in (left or self.ra,right or self.rb)]
        c=dict(a=self.a['id'],b=self.b['id'],constraint_ids=refs)
        markets={m['id']:m for m in (self.a,self.b)}
        return timing.gaps(self.store,c,markets,self.cfg)

    def test_blocked_pair_distinguishes_exchange_skew_from_delivery(self):
        result=self.diagnose()
        self.assertEqual(result['skew_source'],'exchange_only')
        self.assertTrue(result['same_response'])
        self.assertEqual(result['exchange'],6.557)
        self.assertEqual(result['arrival'],0)
        self.assertIsNone(self.diagnose(self.rb,self.ra))

    def test_distinguish_stale_at_send_in_transit_and_at_pair_assembly(self):
        self.cfg.update(max_book_age_seconds=30,max_book_skew_seconds=2)
        for row in (self.ra,self.rb):
            row.update(sent_at=100,received_at=101)
            row['raw']['timestamp']=71
        self.assertEqual(self.diagnose()['age_stage'],'within_at_pair')
        self.ra['raw']['timestamp']=70
        self.assertEqual(self.diagnose()['age_stage'],'during_request')
        self.ra['raw']['timestamp']=69
        self.assertEqual(self.diagnose()['age_stage'],'before_request')
        self.ra['raw']['timestamp']=71
        self.rb.update(sent_at=103,received_at=104)
        self.rb['raw']['timestamp']=102
        self.assertEqual(self.diagnose()['age_stage'],'waiting_for_pair')
        self.assertEqual(self.diagnose()['skew_source'],'both')
        self.assertFalse(self.diagnose()['same_response'])

    def test_unknown_or_invalid_rest_timing_is_never_a_valid_clock(self):
        self.ra['raw']['timestamp']='invalid'
        self.assertIsNone(self.diagnose())
        self.ra['raw']['timestamp']=self.ra['received_at']
        self.ra['sent_at']=self.ra['received_at']+1
        self.assertIsNone(self.diagnose())

    def test_delay_limit_and_other_clock_blocks_are_independent(self):
        self.cfg.update(max_book_age_seconds=30,max_book_skew_seconds=2,max_request_latency_seconds=5)
        for row in self.ra,self.rb:
            row.update(sent_at=100,received_at=105)
            row['raw']['timestamp']=99
        self.assertEqual(self.diagnose()['slow_legs'],[])
        self.ra['received_at']=105.0000001
        result=self.diagnose()
        self.assertEqual(result['slow_legs'],['a'])
        self.assertEqual(result['latency_limit'],5)
        self.assertEqual(result['age_stage'],'within_at_pair')
        self.assertEqual(result['skew_source'],'neither')
        self.rb['received_at']=106
        self.rb['raw']['timestamp']=69
        result=self.diagnose()
        self.assertEqual(result['slow_legs'],['a','b'])
        self.assertEqual(result['stale_before_send'],['b'])
        self.assertEqual(result['skew_source'],'exchange_only')
        self.rb['request_latency_measured']=False
        self.assertIsNone(self.diagnose()['slow_legs'])
        self.assertIsNone(self.diagnose()['request'])

    def test_archived_diagnostic_requires_consistent_pair_and_version(self):
        from polyarb.util import digest
        refs=[self.store.evidence('book',r) for r in (self.ra,self.rb)]
        a,b=self.a['id'],self.b['id']
        ha,hb=rule_hash(self.a),rule_hash(self.b)
        c=dict(a=a,b=b,constraint_ids=refs,rule_hash_a=ha,rule_hash_b=hb,
               quote_error='request_latency_exceeded',queue_key=digest([a,b,ha,hb]))
        m={a:self.a,b:self.b}
        self.assertIsNotNone(timing.gaps(self.store,c,m,self.cfg))
        for bad in [dict(c,queue_key='old'),dict(c,rule_hash_b='other'),
                    dict(c,review=dict(rule_hash_a='other')),dict(c,review=dict(a=b)),
                    dict(c,review=dict(b=a)),dict(c,review=['not a record'])]:
            self.assertIsNone(timing.gaps(self.store,bad,m,self.cfg))
        for field in ['description','id']:
            self.assertIsNone(timing.gaps(self.store,c,{a:{**self.a,field:'changed'},b:self.b},self.cfg))

    def test_unmeasured_and_invalid_limits_never_report_pass(self):
        for value in [False,float('nan'),-1,None]:
            self.cfg['max_request_latency_seconds']=value
            self.assertIsNone(self.diagnose()['slow_legs'])
        self.ra['sent_at']=True
        self.assertIsNone(self.diagnose())
