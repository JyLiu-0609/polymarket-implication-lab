"""Private, isolated transports only, no market requests."""
import json
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import test_published_clock
from polyarb.observation_window import read_rounds
from polyarb.util import Blocked, digest, dumps


class PortableQuote(TestCase):
    def setUp(self):
        self.fx=test_published_clock.PublishedClock()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.rid=self.fx.run['id']
        self.cid=self.fx.c['id']
        self.cost=read_rounds(self.fx.reader)['rounds'][0]['entries'][0]['cost']
        self.assertEqual(self.cost['state'],'cost_matched')

    def capture(self):
        from polyarb.receipt import capture
        return capture(self.fx.reader,self.rid,self.cid,self.cost['receipt_pin'])

    def test_reopen_after_all_cache_rows_are_evicted(self):
        from polyarb.receipt import capture, verify
        from polyarb.store import Store
        actual=self.capture()
        encoded=dumps(actual)
        self.assertLess(len(encoded.encode()),512*1024)
        for excluded in ('accounts','trades','timeline','paper_capital','model_call_limit',
                         'net_floor','payout','private_note','submitted_by','resolvedBy'):
            self.assertNotIn('"'+excluded+'"',encoded)
        with self.fx.archive.connect() as db:
            db.execute('DELETE FROM scout_cache')  # only our temporary synthetic store
        with self.assertRaises(Blocked):
            capture(self.fx.reader,self.rid,self.cid,self.cost['receipt_pin'])
        with patch.object(Store,'connect',side_effect=AssertionError('offline replay opened a DB')):
            result=verify(json.loads(encoded))
            self.assertTrue(result['rule_reproduced'])
            self.assertEqual(result['state'],'cost_matched')
            self.assertEqual(result['spend'],self.cost['spend'])
            self.assertFalse(result['execution_ready'])
            self.assertNotIn('net_floor',result)
            self.assertEqual(verify(actual,'1')['alternative']['reason'],'below_minimum_shares')
            self.assertEqual(str(verify(actual,'12')['alternative']['quantity']),'12')

    def test_current_row_must_match_pinned_request_and_published_round(self):
        from polyarb.receipt import capture
        for args in [(self.rid,self.cid,'a'*64),(self.rid,'missing',self.cost['receipt_pin']),
                     ('missing',self.cid,self.cost['receipt_pin'])]:
            with self.assertRaises(Blocked):
                capture(self.fx.reader,*args)
        self.fx.archive.begin(self.rid)
        changed=deepcopy(self.fx.run)
        changed['config']['fixed_cost']='0.0045'
        self.fx.archive.put('run',self.rid,changed)
        with self.assertRaises(Blocked):
            self.capture()

    def test_modified_copies_remain_invalid_after_fresh_checksums(self):
        from polyarb.receipt import verify
        original=self.capture()
        for field in ('amount','age','tick','clock','leg','fee','ask','proof','version','trace','conditions'):
            with self.subTest(field=field):
                receipt=deepcopy(original)
                x=receipt['body']
                if field=='amount':x['cost']['spend']='0.001'
                if field=='age':x['cost']['age_b']=999999
                if field=='tick':x['tick']['session']='other'
                if field=='clock':x['tick']['at']+=60
                if field=='leg':x['markets'].reverse()
                if field=='fee':x['markets'][1]['feeSchedule']['rate']='0.04'
                if field=='ask':x['books'][0]['raw']['asks'][0]['size']='999999'
                if field=='proof':x['proof']['id']='changed'
                if field=='version':x['schema']='untested'
                if field=='trace':x['tick']['refs'][0]['seq']+=5
                if field=='conditions':x['cost']['conditions'][0]['market']='wrong'
                receipt['digest']=digest(x)
                with self.assertRaises(Blocked):
                    verify(receipt)

    def test_missing_or_bad_input_never_reprices(self):
        from polyarb.receipt import decode, verify, MAX_BYTES
        x=self.capture()
        with self.assertRaises(Blocked):
            verify({**x,'digest':'wrong'},'12')
        for data in [b'',b'{}',b'{"x":1,"x":1}',b' '* (MAX_BYTES+1),b'NaN']:
            with self.assertRaises(Blocked):
                decode(data)
        with self.assertRaises(Blocked):
            verify(x,'1e99999999')

    def test_disposable_first_group_survives_only_in_the_saved_receipt(self):
        from polyarb.demo import DEMO_NOW
        from polyarb.receipt import capture, verify
        from polyarb.survey import day
        fx=test_published_clock.PublishedClock()
        self.addCleanup(fx.doCleanups)
        fx.prepare()
        # Another candidate already used today's negative stratum. This new
        # event must therefore age out of the normal, unchanged eight slots.
        fx.archive.put('negative_sample',day(DEMO_NOW)+'/no_positive_size',{'run':'fixture-prior'})
        fx.publish(DEMO_NOW)
        first=fx.run['id']
        cid=fx.c['id']
        summary=fx.reader.get('scout_round',first)
        self.assertEqual((summary['first_groups'],summary['valid'],summary['retained']),(1,1,False))
        cost=read_rounds(fx.reader)['rounds'][0]['entries'][0]['cost']
        receipt=dumps(capture(fx.reader,first,cid,cost['receipt_pin']))
        for k in range(1,9):
            fx.publish(DEMO_NOW+k*1200)
            self.assertFalse(fx.c['first_quote'])
            if k<8:
                self.assertIsNotNone(fx.reader.get('run',first))
        self.assertIsNone(fx.reader.get('run',first))
        self.assertTrue(fx.reader.get('eviction',first)['removed'])
        self.assertEqual(fx.reader.get('scout_round',first),summary)
        with self.assertRaisesRegex(Blocked,'saved_price_evicted'):
            capture(fx.reader,first,cid,cost['receipt_pin'])
        result=verify(json.loads(receipt))
        self.assertEqual((result['run'],result['spend']),(first,cost['spend']))
        self.assertTrue(result['rule_reproduced'])

    def test_missing_proof_is_not_repaired_using_current_rules(self):
        from polyarb.receipt import verify
        x=self.capture()
        x['body']['proof']=None
        x['body']['metadata_source']='legacy_round'
        x['digest']=digest(x['body'])
        result=verify(x)
        self.assertFalse(result['rule_reproduced'])
        self.assertFalse(result['execution_ready'])
        self.assertEqual(result['spend'],self.cost['spend'])

    def test_nonprice_fields_do_not_enter_local_projection(self):
        from polyarb.receipt import public_book, terms
        market=deepcopy(self.fx.markets[self.fx.c['a']])
        market.update(private_note='not needed',submitted_by='not needed',resolvedBy='not needed')
        market['events'][0]['extra']='not needed'
        self.assertNotIn('not needed',dumps(terms(market)))
        book=self.fx.reader.get('book',self.fx.c['book_ids'][0])
        with self.assertRaises(Blocked):
            public_book(dict(book,private_note='irrelevant'))
