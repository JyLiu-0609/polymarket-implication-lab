import copy,tempfile,unittest
from decimal import Decimal as D
from dataclasses import replace
from polyarb.demo import DemoClient,fixtures,DEMO_NOW
from polyarb.store import Store
from polyarb.util import Blocked,load_config
from polyarb.pricing import Book,Fee,quote,size_curve,sweep,fresh

class PricingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(self.tmp.name);self.cfg=load_config();self.client=DemoClient(self.store)
        self.a,self.b=fixtures()[-2:]
        r,_=self.client.books(['demo-150-no','demo-100-yes'])
        self.ra,self.rb=r['demo-150-no'],r['demo-100-yes']
        self.ba,self.bb=Book.parse(self.ra,self.a,'no'),Book.parse(self.rb,self.b,'yes')
        self.now=self.client.clock
    def test_buy_uses_asks_sorted_and_multiple_levels(self):
        r=sweep(self.ba,D('100'),Fee(D(0),'test'))
        self.assertEqual(r['notional'],D('46')) # 80*.35 + 20*.90
        self.assertEqual(r['fills'][0]['price'],'.35' if False else '0.35')
    def test_each_leg_fee_schedule_and_actual_cost(self):
        b={**self.b,'feeSchedule':{'rate':'.05','exponent':1,'takerOnly':True}}
        q=quote(self.a,b,self.ba,self.bb,D('20'),self.now,self.cfg)
        self.assertEqual(q['a']['fees'],D('.0455'))
        self.assertEqual(q['b']['fees'],D('.2475'))
        self.assertEqual(q['spend'],D('18.2930'))
        self.assertEqual(q['net_floor'],D('1.5870'))
    def test_unknown_fees_are_blocked(self):
        for m in [{}, {'feesEnabled':True},{'feesEnabled':True,'feeSchedule':{'rate':'.01','exponent':2,'takerOnly':True}}]:
            with self.assertRaises(Blocked):Fee.market(m)
    def test_precision_and_minimum_cash(self):
        for q in [D('4'),D('10.001'),D('10')]:
            with self.assertRaises(Blocked):sweep(self.ba,q,Fee(D(0),'test'))
    def test_stale_skew_latency_future(self):
        changes=[{'exchange':self.now-31},{'exchange':self.now-3},{'sent':self.now-6},{'exchange':self.now+3}]
        for c in changes:
            with self.assertRaises(Blocked):fresh([replace(self.ba,**c),self.bb],self.now,self.cfg)
    def test_wrong_identity_tick_and_empty_depth(self):
        for changes in [{'asset_id':'wrong'},{'tick_size':'.03'}]:
            with self.assertRaises(Blocked):Book.parse({**self.ra,'raw':{**self.ra['raw'],**changes}},self.a,'no')
        with self.assertRaises(Blocked):sweep(replace(self.ba,asks=()),D('20'),Fee(D(0),'test'))
    def test_budget_boundary_and_profit_curve(self):
        curve=size_curve(self.a,self.b,self.ba,self.bb,self.now,{**self.cfg,'budget_per_trade':'30'})
        self.assertGreater(len(curve['rows']),2)
        for q in curve['rows']:
            self.assertLessEqual(q['capital'],D(30))
        self.assertGreater(curve['best']['net_floor'],0)
    def test_insufficient_depth_and_partial_cancel(self):
        with self.assertRaises(Blocked):sweep(self.ba,D('200'),Fee(D(0),'test'))
        r=sweep(self.ba,D('100'),Fee(D(0),'test'),limit=D('.35'),partial=True)
        self.assertEqual(r['filled'],80);self.assertEqual(r['unfilled'],20)
    def test_invalid_market_and_mixed_origins(self):
        with self.assertRaises(Blocked):quote({**self.a,'closed':True},self.b,self.ba,self.bb,D(20),self.now,self.cfg)
        with self.assertRaises(Blocked):fresh([self.ba,replace(self.bb,origin='live')],self.now,self.cfg)
    def test_nonfinite_and_reversed_timestamps_cannot_bypass_freshness(self):
        for timestamp in ['NaN','Infinity','-Infinity']:
            with self.assertRaises(Blocked):Book.parse({**self.ra,'raw':{**self.ra['raw'],'timestamp':timestamp}},self.a,'no')
        with self.assertRaises(Blocked):fresh([replace(self.ba,exchange=float('nan')),self.bb],self.now,self.cfg)
        with self.assertRaises(Blocked):fresh([replace(self.ba,sent=self.now+1),self.bb],self.now,self.cfg)
