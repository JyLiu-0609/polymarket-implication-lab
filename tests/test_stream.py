import unittest
from polyarb.stream import apply_event

class StreamTests(unittest.TestCase):
    def test_delta_needs_initial_snapshot(self):
        cache={}
        change={'event_type':'price_change','timestamp':'20','price_changes':[{'asset_id':'t','side':'SELL','price':'.5','size':'9'}]}
        self.assertEqual(apply_event(cache,change),[]);self.assertEqual(cache,{})
    def test_delta_is_absolute_and_zero_removes_level(self):
        cache={};apply_event(cache,{'event_type':'book','asset_id':'t','timestamp':'10','asks':[{'price':'.5','size':'10'}],'bids':[]})
        change={'event_type':'price_change','timestamp':'20','price_changes':[{'asset_id':'t','side':'SELL','price':'0.50','size':'4'}]}
        apply_event(cache,change);self.assertEqual(cache['t']['asks'][0]['size'],'4')
        change['price_changes'][0]['size']='0';apply_event(cache,change)
        self.assertEqual(cache['t']['asks'],[])
    def test_heartbeat_and_trades_do_not_refresh_depth_timestamp(self):
        cache={'t':{'timestamp':'10'}}
        self.assertEqual(apply_event(cache,{'event_type':'last_trade_price','asset_id':'t','timestamp':'20'}),[])
        self.assertEqual(cache['t']['timestamp'],'10')
    def test_reconnect_full_snapshot_replaces_old_depth(self):
        cache={'t':{'asks':[{'price':'.1','size':'1000'}]}}
        apply_event(cache,{'event_type':'book','asset_id':'t','timestamp':'30','asks':[],'bids':[]})
        self.assertEqual(cache['t']['asks'],[])
