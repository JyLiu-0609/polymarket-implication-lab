"""Synthetic bidirectional checks for historical size limits, not trading advice."""
from dataclasses import replace
from decimal import Decimal as D
from random import Random
from unittest import TestCase

import test_pricing
from polyarb.pricing import quote
from polyarb.util import Blocked


class ArchivedSize(TestCase):
    def setUp(self):
        self.fx=test_pricing.PricingTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_exact_single_step_and_infeasible_anchor(self):
        from polyarb.receipt import size_limits
        x=self.fx
        a=replace(x.ba,asks=((D('.5'),D('10.09')),))
        b=replace(x.bb,asks=((D('.6'),D('30')),))
        cfg=dict(x.cfg,quantity_step='.10')
        limits=size_limits(x.a,x.b,a,b,x.client.clock,cfg,D('10'))
        self.assertEqual((limits['first'],limits['last']),(D(10),D(10)))
        self.assertEqual(limits['lower'],'below_minimum_cash')
        self.assertEqual(limits['upper'],'insufficient_ask_depth')
        with self.assertRaises(Blocked):
            size_limits(x.a,x.b,a,b,x.client.clock,cfg,D('9.9'))
        with self.assertRaises(Blocked):
            size_limits(x.a,x.b,a,b,x.client.clock,dict(cfg,max_shares='9.99'),D(10))

    def test_limits_match_full_discrete_enumeration(self):
        from polyarb.receipt import size_limits
        rng=Random(1612)
        x=self.fx
        hits=0
        upper=set()
        lower=set()
        for _ in range(80):
            def random_leg(book):
                p=rng.randint(12,72)
                return replace(book,minimum_cash=D(rng.randint(1,4)),minimum_shares=D(rng.randint(1,7)),
                    asks=((D(p)/100,D(rng.randint(300,700))/100),(D(p+9)/100,D(rng.randint(600,1600))/100)))
            a,b=random_leg(x.ba),random_leg(x.bb)
            cfg=dict(x.cfg,quantity_step='0.25',max_shares=str(rng.randint(10,22)),
                     budget_per_trade=str(rng.randint(7,20)))
            args=(x.a,x.b,a,b)
            values=[]
            for i in range(1,int(cfg['max_shares'])*4+1):
                q=D(i)/4
                try:quote(*args,q,x.client.clock,cfg)
                except Blocked:continue
                values.append(q)
            if not values:continue
            hits+=1
            limits=size_limits(*args,x.client.clock,cfg,rng.choice(values))
            self.assertEqual((limits['first'],limits['last']),(min(values),max(values)))
            self.assertEqual(len(values),1+(max(values)-min(values))/D('.25'))
            upper.add(limits['upper'])
            lower.add(limits['lower'])
        self.assertGreater(hits,30)
        self.assertEqual(upper,{'above_share_limit','over_budget','insufficient_ask_depth'})
        self.assertEqual(lower,{'below_minimum_cash','below_minimum_shares'})
