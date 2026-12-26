"""Synthetic archives exercise provenance, not current priceability."""
from tempfile import TemporaryDirectory
from unittest import TestCase

from polyarb.price_paths import history
from polyarb.scout import RollingStore
from polyarb.store import Store
from test_price_paths import fact


class RetainedExamples(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.writer=RollingStore(tmp.name)
        self.read=Store.readonly(self.writer.directory)

    def put(self,n,*entries,ticks=30,markets=True,stored=True):
        r,stamp=fact(n,*entries)
        rid=r['id']
        r['retained']=not stored  # policy is not evidence of availability
        r['stream'].update(ticks=30,interval_seconds=2,observation_only=False)
        self.writer.begin(rid)
        self.writer.put('scout_round',rid,r)
        with self.writer.connect() as db:
            db.execute("UPDATE objects SET updated=? WHERE key=? AND kind='scout_round'",(stamp,rid))
        if stored:
            self.writer.put('run',rid,{'id':rid})
            if markets:
                self.writer.put('run_markets',rid,{})
            for i in range(ticks):
                self.writer.put('discovery_tick',f'{rid}/{i+1}',{})

    def get(self):
        data=history(self.read,'2026-12-23',1)
        self.assertEqual(data['state'],'recorded')
        return data

    def test_missing_first_keeps_original_witness_and_distinct_later_direction(self):
        self.put(1,('7','2','m','rest'),('1','2','n','miss'),stored=False)
        self.put(2,('2','7','m','push'),('3','4','z','rest'))
        data=self.get()
        m,n,z=data['items']
        self.assertEqual((m['witness']['run'],m['witness']['a']),('1','7'))
        self.assertFalse(m['witness']['indexed'])
        self.assertEqual((m['inspect']['run'],m['inspect']['a'],m['inspect']['b']),('2','2','7'))
        self.assertFalse(m['inspect']['same_direction'])
        self.assertTrue(z['witness']['indexed'])
        self.assertIsNone(n['inspect'])
        self.assertIsNone(z['inspect'])
        self.assertEqual(data['retention'],dict(indexed_rounds=1,indexed_prices=2,first_indexed=1,
                                               first_priced=2,inspectable=1))

    def test_preserve_first_exact_direction_ahead_of_newer_other_legs(self):
        self.put(1,('7','2','m','push'))
        self.put(2,('2','7','m','push'))
        item=self.get()['items'][0]
        self.assertEqual(item['inspect']['run'],'1')
        self.assertTrue(item['inspect']['same_direction'])
        self.assertEqual(item['inspect']['reason'],'stale_book')

    def test_require_market_index_and_all_ticks_in_latest_eight(self):
        self.put(1,('1','2','m','push'))
        self.put(2,('2','3','n','push'),ticks=29)
        self.put(3,('3','4','q','push'),markets=False)
        for n in range(4,10):
            self.put(n,('7','8','g','miss'),stored=False)
        data=self.get()
        self.assertEqual(data['retention']['first_indexed'],2)
        self.assertEqual(data['retention']['inspectable'],0)
        self.assertTrue(all(x['inspect'] is None for x in data['items']))

    def test_keys_in_objects_are_visible_but_do_not_claim_verified_cost(self):
        self.put(1,('7','8','g','push'),stored=False)
        s=Store(self.writer.directory)
        for kind in ('run','run_markets'):
            s.put(kind,'1',{})
        for i in range(1,31):
            s.put('discovery_tick',f'1/{i}',{})
        item=self.get()['items'][0]
        self.assertTrue(item['witness']['indexed'])
        self.assertNotIn('cost',item['inspect'])
