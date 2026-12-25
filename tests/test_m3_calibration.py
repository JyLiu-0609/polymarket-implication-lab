import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal as D, ROUND_FLOOR, ROUND_CEILING
from random import Random
from polyarb.demo import fixtures, DemoClient
from polyarb.pricing import Book, size_curve, Fee, sweep, quote
from polyarb.store import Store
from polyarb.util import Blocked, load_config


class GridTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(tmp.name)
        self.cfg=load_config()
        self.a,self.b=fixtures()[-2:]
        client=DemoClient(self.store)
        records,_=client.books(['demo-150-no','demo-100-yes'])
        self.now=client.clock
        self.A=Book.parse(records['demo-150-no'],self.a,'no')
        self.B=Book.parse(records['demo-100-yes'],self.b,'yes')

    def test_fee_rounding_creates_an_interior_optimum(self):
        a=dict(self.a,feeSchedule=dict(self.a['feeSchedule'],rate='.033'))
        def leg(book,p):
            return replace(book,asks=((D(p),D('1.10')),),minimum_cash=D(0),minimum_shares=D('.01'))
        cfg=dict(self.cfg,fixed_cost='0',min_net_profit='.0004')
        result=size_curve(a,self.b,leg(self.A,'.12'),leg(self.B,'.87'),self.now,cfg)
        self.assertEqual(result['decision'],'positive_conditional_quote')
        self.assertEqual(result['best']['quantity'],D('1.06'))
        self.assertEqual(result['best']['net_floor'],D('.0004'))

    def test_minimum_is_checked_before_partial_ioc(self):
        book=replace(self.A,asks=((D('.35'),D('3.12')),))
        self.assertEqual(sweep(book,D(20),Fee.market(self.a),partial=True,
                         submitted=True)['filled'],D('3.12'))

    def test_document_precision_is_separate(self):
        result=quote(self.a,self.b,self.A,self.B,D('15.01'),self.now,self.cfg)
        self.assertEqual(result['a']['fees'],D('.0342'))
        self.assertEqual(result['document_sensitivity']['fee_a'],D('.03415'))
        self.assertFalse(result['document_sensitivity']['eligible_for_paper'])

    def test_grid_matches_independent_brute_force(self):
        rng=Random(121223)
        feasible=0
        for _ in range(140):
            step=rng.choice([D('.01'),D('.1'),D('.25')])
            rates=[D(rng.choice([0,13,31,77]))/1000 for _ in range(2)]
            a,b=[dict(m,feeSchedule=dict(m['feeSchedule'],rate=str(rate))) for m,rate in zip((self.a,self.b),rates)]
            def random_book(base):
                return replace(base,asks=tuple((D(p)/100,step*rng.randint(1,10)+D('.006'))
                               for p in sorted(rng.sample(range(7,95),rng.randint(1,4)))),
                               minimum_cash=step*rng.randint(0,3),minimum_shares=step*rng.randint(1,3))
            books=[random_book(x) for x in (self.A,self.B)]
            cap=rng.randint(1,25)
            budget=step*rng.randint(1,30)
            cfg=dict(self.cfg,quantity_step=str(step),max_shares=str(step*cap),budget_per_trade=str(budget))
            edges=[]
            for i in range(1,cap+1):
                q=i*step
                total=D('.02')+D('.005')*q
                for book,rate in zip(books,rates):
                    left,cost,fees=q,D(0),D(0)
                    for price,qty in book.asks:
                        take=min(left,(qty/step).to_integral_value(rounding=ROUND_FLOOR)*step)
                        cost+=price*take
                        fees+=(price*(1-price)*rate*take*10000).to_integral_value(rounding=ROUND_CEILING)/10000
                        left-=take
                    if left or cost<book.minimum_cash or q<book.minimum_shares:
                        break
                    total+=cost+fees
                else:
                    if total<=budget:
                        edges.append(q-total)
            if not edges:
                with self.assertRaises(Blocked):
                    size_curve(a,b,*books,self.now,cfg)
            else:
                feasible+=1
                self.assertEqual(size_curve(a,b,*books,self.now,cfg)['best']['net_floor'],max(edges))
        self.assertGreater(feasible,20)

    def test_peak_limit_and_available_budget_reoptimize(self):
        from polyarb.paper import feasible_quote
        from polyarb.util import dumps
        with self.store.connect() as db:
            db.execute("INSERT INTO accounts VALUES('synthetic:lenient','15','20')")
            prior=dict(unhedged_shares='3',plan={'quote':{'buffer':'0.5'}},status='unhedged_partial')
            db.execute("INSERT INTO trades VALUES('prior','synthetic:lenient',?,'5',1)",(dumps(prior),))
        q,limits=feasible_quote(self.store,self.a,self.b,self.A,self.B,self.now,self.cfg)
        self.assertEqual(limits['available_peak'],17)
        self.assertEqual(limits['available_budget'],D('14.5'))
        self.assertLessEqual(q['capital'],D('14.5'))
        self.assertLess(q['quantity'],17)
        self.assertGreater(q['quantity'],15)
        with self.assertRaises(Blocked):
            feasible_quote(self.store,self.a,self.b,self.A,self.B,self.now,dict(self.cfg,max_unhedged_shares='3'))


class Settlement(unittest.TestCase):
    """Artificial live-shaped HTTP responses and synthetic account in a temporary DB."""
    def setUp(self):
        from polyarb.ledger import save_plan
        from polyarb.markets import rule_hash
        from polyarb.util import dumps,utc
        from unittest.mock import Mock
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(tmp.name)
        markets=[dict(m,id=str(index+1),version='v1',conditionId='0x'+str(index+1)*64,
                      outcomes=['Yes','No'],clobTokenIds=['y'+str(index),'n'+str(index)],_fetched_at=utc())
                 for index,m in enumerate(fixtures()[-2:])]
        self.markets={m['id']:m for m in markets}
        p={'id':'p','run':'run','quote':{'buffer':'0.12'}}
        for k,m in zip('ab',markets):
            p[k]=m['id']
            p['metadata_snapshot_'+k]=self.store.evidence('market',m)
            p['rule_hash_'+k]=rule_hash(m)
        save_plan(self.store,p)
        trade=dict(id='t',account='live:lenient',origin='live',paper_only=True,plan=p,
                   fills_a={'filled':20},fills_b={'filled':20},cash_spent=18,unhedged_shares=0,
                   status='pending_resolution',realized_pnl=0)
        with self.store.connect() as db:
            db.execute("INSERT INTO accounts VALUES('live:lenient','982','1000')")
            db.execute("INSERT INTO trades VALUES('t','live:lenient',?,'18',0)",(dumps(trade),))
        self.client=Mock()
        self.client.cfg=load_config()
        self.winners={'1':0,'2':1}
        self.dispute=True
        self.conflict=False
        def gamma(mid):
            y=self.winners[mid]
            return dict(self.markets[mid],closedTime=utc(1),outcomePrices=[y,1-y],closed=True,
                        acceptingOrders=False,umaResolutionStatus='disputed' if self.dispute else 'resolved')
        def get(url,params=None):
            if params:
                return []
            mid=url[-1]
            m=self.markets[mid]
            y=self.winners[mid]^self.conflict
            return dict(closed=True,accepting_orders=False,condition_id=m['conditionId'],
                        question=m['question'],description=m['description'],
                        tokens=[dict(token_id=tid,outcome=name,winner=bool(val),price=val)
                                for tid,name,val in zip(m['clobTokenIds'],m['outcomes'],(y,1-y))])
        self.client.refresh.side_effect=gamma
        self.client.http.get.side_effect=get

    def test_holds_reversal_and_idempotency(self):
        from polyarb.settlement import settle
        def check(status,cash,realized,reserve):
            row=settle(self.store,self.client,'t')
            self.assertEqual(row['status'],status)
            account=self.store.accounts()[0]
            self.assertEqual(D(account['cash']),cash)
            self.assertEqual(D(row['realized_pnl']),realized)
            self.assertEqual(D(account['reserved_buffer']),D(reserve))
            return row
        check('settlement_hold',982,0,'.12')
        self.dispute=False
        self.conflict=True
        check('settlement_hold',982,0,'.12')
        self.conflict=False
        check('settled_public',1022,22,'0')
        self.assertTrue(check('settled_public',1022,22,'0')['duplicate_ignored'])
        self.winners['1']=1
        check('settled_public',1002,2,'0')
        self.winners['2']=0
        check('settlement_hold',982,0,'.12')
        self.assertEqual(len(self.store.all('settlement_revision')),5)

    def test_transport_cannot_reverse_an_existing_credit(self):
        from polyarb.settlement import settle
        self.dispute=False
        settle(self.store,self.client,'t')
        self.client.http.get.side_effect=Blocked('timeout')
        with self.assertRaises(Blocked):
            settle(self.store,self.client,'t')
        self.assertEqual(D(self.store.accounts()[0]['cash']),1022)
