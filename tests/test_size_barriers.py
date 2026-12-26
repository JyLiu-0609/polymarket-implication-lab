from dataclasses import replace
from decimal import Decimal as D
import unittest

from polyarb.pricing import Book,Fee
from polyarb.size_barriers import explain
from polyarb.util import Blocked


def leg(*levels):
    return Book('t',tuple((D(p),D(q)) for p,q in levels),(),50,50,50,D(5),D(5),
                D('.001'),'snapshot','live',False)


class Limits(unittest.TestCase):
    def setUp(self):
        self.cfg=dict(budget_per_trade='100',quantity_step='.01',fixed_cost='.02',
                      buffer_per_pair='.005',max_shares='1000')
        self.f=Fee(D(0),'test')

    def inspect(self,left,right):
        return explain([left,right],[self.f,self.f],self.cfg)

    def test_cash_failure_is_opposite_leg_from_depth_limit(self):
        r=self.inspect(leg(('.999','10.009')),leg(('.054','120')))
        self.assertEqual((r['quantity_cap'],r['cash_at_cap'],r['shortfall']),
                         (D('10'),[D('9.99'),D('.54')],[D(0),D('4.46')]))
        self.assertEqual(r['ask_sum'],D('1.053'))
        self.assertEqual(r['cause'],'cash')
        self.assertIsNone(r['min_order'])

    def test_cash_and_budget_conflict_uses_next_level_and_fees(self):
        self.f=Fee(D('.04'),'test')
        r=self.inspect(leg(('.98','500')),leg(('.02','10'),('.05','500')))
        self.assertEqual(r['min_order'],D(106))
        self.assertGreater(r['capital'],D('109.43'))
        self.assertEqual(r['cause'],'budget')

    def test_distinguish_empty_substep_share_max_and_valid(self):
        b=leg(('.5','2000'))
        for a,cause in [(leg(),'empty'),(leg(('.4','.009')),'dust'),
                        (leg(('.4','4.99')),'shares'),(b,'feasible')]:
            self.assertEqual(self.inspect(a,b)['cause'],cause)
        self.cfg['max_shares']='4.5'
        self.assertEqual(self.inspect(b,b)['quantity_cap'],D('4.5'))

    def test_frozen_fee_and_precision_boundary(self):
        b=replace(leg(('.5','2000')),minimum_shares=D('10.001'))
        self.cfg['budget_per_trade']='10.08005'
        self.assertEqual(self.inspect(b,b)['cause'],'feasible')
        self.cfg['quantity_step']='0'
        with self.assertRaises(Blocked):
            self.inspect(b,b)

    def test_changed_receipts_and_unmatched_status_are_not_evidence(self):
        from polyarb.size_barriers import diagnose
        from polyarb.markets import rule_hash
        from polyarb.util import digest
        cfg=dict(self.cfg,catalog_ttl_seconds=60,max_request_latency_seconds=5,
                 max_book_age_seconds=30,max_book_skew_seconds=2)
        markets=[dict(id=str(i),outcomes=['Yes','No'],clobTokenIds=['y'+str(i),'n'+str(i)],
                      question='Question',description='Rules',conditionId='c'+str(i),endDate=120,
                      active=True,closed=False,negRisk=False,acceptingOrders=True,
                      _fetched_at=42,orderMinSize=5,feesEnabled=False) for i in (1,2)]
        sources=[dict(origin='live',sent_at=43,received_at=44,
                      raw=dict(asset_id=tid,market=m['conditionId'],timestamp=43,
                               min_order_size=5,tick_size='.01',asks=[]))
                 for m,tid in zip(markets,['n1','y2'])]
        states=[(dict(s['raw'],timestamp=50),[50,50]) for s in sources]
        review=dict(a='1',b='2',rule_hash_a=rule_hash(markets[0]),rule_hash_b=rule_hash(markets[1]))
        r=dict(synchronized=True,status='empty_ask_book',constraints=[digest(s) for s in sources])
        def check(row):
            return diagnose(markets,review,sources,states,row,51,cfg)
        self.assertEqual(check(r)['cause'],'empty')
        for row in [dict(r,constraints=r['constraints'][::-1]),dict(r,status='no_feasible_size:other'),
                    dict(r,age_a=3,age_b=3,skew=0),dict(r,synchronized=False)]:
            with self.assertRaises(Blocked):
                check(row)
        states[0][0]['market']='other'
        with self.assertRaises(Blocked):
            check(r)
