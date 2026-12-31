"""Compare blocked historical asks without granting them quote status."""
from copy import deepcopy
from decimal import Decimal as D
import gzip
import json
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase

from polyarb import follow_archive as archive
from polyarb.markets import CLOB
from polyarb.pricing import Book, quote
from polyarb.store import Store
from polyarb.util import digest, load_config, utc
from scripts.archive_follow import freeze, reopen, _replay
from test_follow_archive import publish


class Compare(TestCase):
    def setUp(self):
        self.cfg = dict(load_config(), max_book_age_seconds=30, max_book_skew_seconds=2,
                        budget_per_trade=50, quantity_step='0.01')
        self.markets = [dict(id=m, question='Q', description='Rules', negRisk=False,
                         conditionId='m'+m, active=True, closed=False, acceptingOrders=True,
                         feesEnabled=True, feeSchedule=dict(exponent=1, takerOnly=True, rate='.025'),
                         orderMinSize=1, endDate=utc(2000), outcomes=['Yes','No'],
                         clobTokenIds=['y'+m,'n'+m]) for m in '12']
        self.old = []
        self.new = []
        for token, side, market in zip(('n1','y2'),('no','yes'),self.markets):
            raw = dict(asset_id=token,market=market['conditionId'],tick_size='.01',min_order_size=5,
                       timestamp=900,asks=[dict(price='.50',size='30')],bids=[],neg_risk=False)
            rec = dict(raw=raw,source=CLOB,method='POST /books',origin='live',sent_at=970,received_at=971)
            self.old.append(rec)
            now = dict(rec,raw=dict(raw,timestamp=999),sent_at=999,received_at=999)
            self.new.append(Book.parse(now,market,side))
        self.price = quote(*self.markets,*self.new,'10',1000,self.cfg)

    def check(self):
        return archive.recovery_cost(self.old,self.markets,self.new,self.price,1000,self.cfg)

    def test_same_price_but_different_depth(self):
        self.old[0]['raw']['asks']=[dict(price='.5',size='25')]
        r=self.check()
        self.assertEqual(r['state'],'same')
        self.assertEqual(r['delta'],D('0'))
        self.assertEqual(r['depth_changed'],[True,False])
        self.assertEqual(r['top_changed'],[False,False])
        self.assertEqual(r['advanced'],[True,True])
        self.assertEqual(r['elapsed'],29)
        self.assertNotIn('profit',r)

    def test_price_move_on_second_level_and_fee_per_level(self):
        self.old[0]['raw']['asks']=[dict(price='.51',size='9'),dict(price='.5',size='2.007')]
        r=self.check()
        self.assertEqual(r['state'],'changed')
        # 2 at .50, 8 at .51. The second fee rounds up from .04998.
        self.assertEqual(r['before'],D('10.2050'))
        self.assertEqual(r['before_fees'],D('.1250'))
        self.assertEqual(r['delta'],D('-.08'))
        self.assertEqual(r['legs'],[D('-.08'),D('0')])
        self.assertFalse(any(r['top_changed']))

    def test_two_changed_legs_can_cancel(self):
        for market in self.markets:
            market['feesEnabled']=False
        self.price=quote(*self.markets,*self.new,'10',1000,self.cfg)
        for rec,p in zip(self.old,('.51','.49')):
            rec['raw']['asks']=[dict(price=p,size='10')]
        r=self.check()
        self.assertEqual((r['state'],r['delta'],r['legs']),('offset',0,[D('-.1'),D('.1')]))

    def test_insufficient_depth_cash_or_budget_is_not_zero(self):
        for size,price,reason in [('9.999','.5','insufficient_ask_depth'),('10','.09','below_minimum_cash'),
                                  ('10','.91','over_budget')]:
            self.cfg['budget_per_trade']='12'
            self.old[1]['raw']['asks']=[dict(price=price,size=size)]
            r=self.check()
            self.assertEqual((r['state'],r['reason']),('unknown',reason))
            self.assertNotIn('delta',r)

    def test_unbound_sources_and_clock_reversal(self):
        from dataclasses import replace
        old=deepcopy(self.old)
        for field,value in [('origin','demo'),('method','other'),('source','other'),('received_at',999.5)]:
            self.old=deepcopy(old)
            self.old[0][field]=value
            self.assertEqual(self.check()['state'],'unknown')
        self.old=deepcopy(old)
        for field,value in [('timestamp',976),('asset_id','y1'),('market','unknown'),('asks',None)]:
            self.old=deepcopy(old)
            self.old[0]['raw'][field]=value
            self.assertEqual(self.check()['state'],'unknown')
        self.old=old
        self.new[0]=replace(self.new[0],exchange=899)
        self.assertEqual(self.check()['state'],'unknown')
        self.new[0]=replace(self.new[0],exchange=900)
        self.assertEqual(self.check()['advanced'],[False,True])
        self.old[0]['raw']['asks']=[dict(price='.6',size='10')]
        self.assertEqual(self.check()['reason'],'ambiguous_exchange_time')

    def test_comparisons_do_not_inflate_tick_count_or_rewrite_pins(self):
        with TemporaryDirectory() as directory:
            base=Path(directory)
            src=Store(base/'src')
            src.put('scout_round','before',dict(id='before',at=utc(1000)))
            for i in range(1,5):
                publish(src,i)
            path=base/'orbit-follow-example.json.gz'
            original=freeze(src.directory,utc(1000),path)
            page=base/'orbit-follow-ask.html'
            self.assertEqual(reopen(path,original['sha256'],page),original)
            items=[]
            result=_replay(json.loads(gzip.decompress(path.read_bytes())),items)
            self.assertEqual([r['priced'] for r in result['rounds']],[1,0,0,1])
            self.assertEqual([r['recovery_cost'] for r in result['rounds']],
                             [{'unknown':1},{},{},{'unknown':1}])
            self.assertEqual([len(item['comparisons']) for item in items],[1,0,0,1])
            for r,item in zip(result['rounds'],items):
                self.assertEqual(digest(item['prices']),r['price_pin'])
                for x in item['comparisons'].values():
                    self.assertEqual((x['tick'],x['reason']),(1,'empty_ask_book'))
            self.assertEqual(page.read_text().count('data-cost="unknown"'),2)
            self.assertIn('旧卖盘不可用于定价',page.read_text())
