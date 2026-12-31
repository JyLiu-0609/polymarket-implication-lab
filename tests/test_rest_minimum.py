"""Check cash feasibility without admitting stale books or assuming a trading budget."""
from dataclasses import replace
from decimal import Decimal as D
import json
from random import Random
from unittest import TestCase
from polyarb import timing
from polyarb.markets import rule_hash
from polyarb.pricing import Book, Fee, sweep
from polyarb.util import ROOT, Blocked, digest


class RestMinimum(TestCase):
    def setUp(self):
        sample=json.loads((ROOT/'data/timing_trial.json').read_text())['examples'][0]
        self.a,self.b=sample['markets']
        ra,rb=sample['books']
        self.books=Book.parse(ra,self.a,'no'),Book.parse(rb,self.b,'yes')
        self.source={digest(r):r for r in (ra,rb)}

    def test_receipt_does_not_fill_missing_budget_or_admit_stale_books(self):
        class Source:
            def get(_,kind,k):
                self.assertEqual(kind,'book')
                return self.source[k]
        c=dict(a=self.a['id'],b=self.b['id'],constraint_ids=list(self.source),
               rule_hash_a=rule_hash(self.a),rule_hash_b=rule_hash(self.b))
        result=timing.rest_capacity(Source(),c,{m['id']:m for m in (self.a,self.b)},
                                    dict(quantity_step='0.01',max_shares='1000'))
        self.assertIsNotNone(result['cash'])
        self.assertNotIn('net_floor',result)
        self.assertNotIn('priced',result)
        self.assertIsNone(result['cash']['budget_fit'])

    def test_common_cap_cash_failure_even_if_shares_pass(self):
        a,b=(replace(x,minimum_shares=D(5),minimum_cash=D(5)) for x in self.books)
        a=replace(a,asks=((D('.1'),D('9.009')),(D('.5'),D(30))))
        b=replace(b,asks=((D('.6'),D('17.207')),))
        args=[self.a,self.b]
        effect=timing.cash_requirement(args,[a,b],D('17.20'),D(5),D('.01'),{})
        self.assertEqual(effect['first'],'17.20')
        self.assertEqual(effect['limits'],[])
        self.assertEqual(D(effect['legs'][0]['available']),D(5))
        self.assertIsNone(effect['budget_fit'])
        bad=timing.cash_requirement(args,[a,b],D('17.19'),D(5),D('.01'),{})
        self.assertIsNone(bad['first'])
        self.assertEqual(bad['limits'],['a'])
        self.assertEqual(D(bad['legs'][0]['available']),D('4.995'))
        cfg=dict(fixed_cost='0.05',budget_per_trade='15.32',buffer_per_pair='0')
        constrained=timing.cash_requirement(args,[a,b],D('17.20'),D(5),D('.01'),cfg)
        self.assertFalse(constrained['budget_fit'])
        self.assertGreater(D(constrained['minimum_capital']),D('15.32'))

    def test_first_joint_minimum_matches_per_level_enumeration(self):
        rng=Random(1226)
        fx=[self.a,self.b]
        fees=list(map(Fee.market,fx))
        hits=0
        for _ in range(60):
            books=[]
            for b in self.books:
                price=D(rng.randint(5,75))/100
                asks=((price,D(rng.randint(90,450))/100),(price+D('.08'),D(20)))
                books.append(replace(b,asks=asks,minimum_cash=D(rng.randint(1,8)),minimum_shares=D(5)))
            cfg=dict(budget_per_trade='12',fixed_cost='0.06',buffer_per_pair='0.001')
            step=D('.25')
            info=timing.cash_requirement(fx,books,D(15),D(5),step,cfg)
            for n in range(20,61):
                q=n*step
                try:
                    cost=sum(f['fees']+f['notional'] for f in
                             (sweep(b,q,fee,step=step) for b,fee in zip(books,fees)))
                except Blocked:
                    continue
                hits+=1
                capital=cost+D('.06')+q*D('.001')
                self.assertEqual(D(info['first']),q)
                self.assertEqual(D(info['minimum_capital']),capital)
                self.assertEqual(info['budget_fit'],capital<=12)
                break
            else:
                self.assertIsNone(info['first'])
        self.assertTrue(5<hits<55)
