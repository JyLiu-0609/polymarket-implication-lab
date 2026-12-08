import tempfile
import unittest
from copy import deepcopy
from unittest.mock import Mock
from polyarb.health import stream_live,stream_status,coverage_interval,audit_coverage
from polyarb.continuous import Collector
from polyarb.pricing import Book,fresh
from polyarb.util import Blocked,load_config,utc


class StreamHealthTests(unittest.TestCase):
    def status(self,at=100,connection='one'):
        return {'state':'connected','updated_at':utc(at),'connection_session':connection}

    def test_expired_and_future_heartbeat_never_look_healthy(self):
        original={**self.status(),'error':'old disconnection'};before=deepcopy(original)
        self.assertTrue(stream_live(original,110))
        self.assertFalse(stream_live(original,136))
        self.assertFalse(stream_live(original,97))
        result=stream_status(original,136)
        self.assertEqual(result['state'],'heartbeat_stale')
        self.assertEqual(result['updated_at'],original['updated_at'])
        self.assertEqual(original,before)
        recovered=stream_status(original,110)
        self.assertIsNone(recovered['error']);self.assertEqual(recovered['last_error'],'old disconnection')

    def test_same_connection_and_both_live_endpoints_are_required(self):
        a={'at':100,'session':'process','stream':self.status()}
        b={'at':110,'session':'process','stream':self.status(110)}
        self.assertEqual(coverage_interval(a,b),(10,None))
        for changed in [dict(b,session='other'),dict(b,at=200),dict(b,stream=self.status(1)),dict(b,stream=self.status(110,'two'))]:
            self.assertEqual(coverage_interval(a,changed)[0],0)
        old={'at':90,'session':'process','stream':self.status(1)}
        self.assertEqual(coverage_interval(old,a)[0],0)

    def test_legacy_counters_detect_between_sample_reconnects(self):
        a={'at':100,'session':'process','stream':{'state':'connected','updated_at':utc(100),'connections':2,'reconnects':3}}
        b={'at':110,'session':'process','stream':{'state':'connected','updated_at':utc(110),'connections':3,'reconnects':4}}
        self.assertEqual(coverage_interval(a,b)[1],'connection_changed_between_samples')
        rows=[{'at':100,'session':'process','covered':0,'body':a['stream']},
              {'at':110,'session':'process','covered':10,'body':b['stream']}]
        result=audit_coverage(rows)
        self.assertEqual(result['legacy_seconds'],10);self.assertEqual(result['validated_seconds'],0)
        self.assertEqual(rows[1]['covered'],10)

    def test_watchdog_aborts_only_the_stale_socket_and_once(self):
        with tempfile.TemporaryDirectory() as d:
            c=Collector(['no'],d,load_config());c.ws=Mock();c.status=self.status()
            original=deepcopy(c.status)
            self.assertTrue(c.recover_if_stale(200));self.assertFalse(c.recover_if_stale(201))
            c.ws.abort.assert_called_once();self.assertEqual(c.status,original)
            c.state.capture=Mock(return_value={'should':'not be exposed'})
            self.assertEqual(c.capture({},200),{});c.state.capture.assert_not_called()
            c.status=self.status(200,'two');self.assertFalse(c.recover_if_stale(201))
            c.tape.close()

    def test_live_pong_does_not_make_old_depth_fresh(self):
        base=1796600000
        with tempfile.TemporaryDirectory() as d:
            c=Collector(['no'],d,load_config())
            raw={'event_type':'book','asset_id':'no','market':'condition','timestamp':str(base*1000),
                 'asks':[{'price':'.5','size':'20'}],'bids':[]}
            c.state.ingest([raw],base,{})
            c.status=self.status(base+100)
            constraints={'no':{'raw':{'min_order_size':'5','tick_size':'.01'}}}
            record=c.capture(constraints,base+100)['no']
            self.assertEqual(record['received_at'],base)
            self.assertEqual(record['raw']['timestamp'],str(base*1000))
            market={'outcomes':['Yes','No'],'clobTokenIds':['yes','no'],'conditionId':'condition','orderMinSize':'1'}
            book=Book.parse(record,market,'no')
            with self.assertRaisesRegex(Blocked,'stale_book'):
                fresh([book],base+100,load_config())
            c.tape.close()
