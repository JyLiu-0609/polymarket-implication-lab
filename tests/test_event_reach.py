import json
import tempfile
import unittest

from polyarb.review_window import event_reach, earlier_requests
from polyarb.store import Store
from polyarb.util import Blocked, utc
from test_price_paths import fact


def row(group, stage='unrequested', proven=False):
    return ('k',('1','2'),group,False,proven,stage)


class EventReach(unittest.TestCase):
    def test_overlapping_labels_and_same_event_with_multiple_directions(self):
        before=[('events:1,2',False),('events:2',True)]
        rounds=[[row('events:1,3'),row('events:3,4'),row('events:2','repeat_blocked',True),
                 row('events:4',proven=True),row(None),row('other')],
                [row('events:4,5','first_priced',True),row('events:1'),row('events:6',proven=True)]]
        d=event_reach(before,rounds,[[0,1,4,5],[]])
        self.assertEqual(d['unknown_visits'],2)
        self.assertEqual(d['events'],6)
        self.assertEqual(d['buckets']['unseen'],dict(no_slot=1,other=0,unquoted=1,blocked=0,priced=2))
        self.assertEqual(d['buckets']['attempted']['other'],1)
        self.assertEqual(d['buckets']['priced']['blocked'],1)
        self.assertEqual(d['by_id']['3'],['unseen','no_slot'])
        self.assertEqual(d['by_id']['4'],['unseen','priced'])
        self.assertEqual(d['by_id']['5'],['unseen','priced'])

    def test_unknown_ids_and_invalid_positions(self):
        bad=[row(x) for x in ['events:1,*','events:1,1','events:','events:01','events:7,']]
        self.assertEqual(event_reach([('events:4',True)],[bad],[[]])['events'],0)
        with self.assertRaises(Blocked):
            event_reach([('events:1',True)],[[row('events:2',proven=True)]],[[0]])
        with self.assertRaises(Blocked):
            event_reach([('events:1',True)],[[row('events:2')]],[[1]])

    def test_preceding_publications_only_never_use_current_or_later_round(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d)
            a,at=fact(0,('a','b','events:1','push'))
            b,bt=fact(1,('a','b','events:2','rest'))
            for r,w in [(a,at),(b,bt)]:
                s.put('scout_round',r['id'],r)
                with s.connect() as db:
                    db.execute('UPDATE objects SET updated=? WHERE key=?',(w,r['id']))
            with s.snapshot() as v,v.connect() as db:
                self.assertEqual(earlier_requests(db,utc(at))['state'],'empty')
                reach=earlier_requests(db,utc(bt))
                self.assertEqual(reach['prior'],[('events:1',True)])
                self.assertEqual(reach['rounds'],1)
                self.assertEqual(len(reach['missing_days']),3)
            a['valid']=0
            with s.connect() as db:
                db.execute('UPDATE objects SET body=? WHERE key=?',(json.dumps(a),a['id']))
                self.assertEqual(earlier_requests(db,utc(bt))['state'],'unknown')

    def test_anonymous_joins_and_cutoff_tampering(self):
        from scripts.replay_event_reach import LINKS,verify
        links=json.loads(LINKS.read_text())
        result=verify(links)
        self.assertEqual(result['first']['unseen']['no_slot'],183)
        self.assertEqual(result['later']['unseen'],dict(no_slot=315,other=21,unquoted=0,blocked=0,priced=0))
        self.assertEqual(result['later']['priced']['priced'],10)
        links['later']['stop']+=1
        with self.assertRaises(Blocked):
            verify(links)

    def test_review_slots_are_local_to_a_scan_and_not_the_daily_allowance(self):
        from polyarb.review_window import scan_calls
        def run(cap,count,configured=True):
            return dict(config={'model_call_limit':cap},
                        ai=dict(configured=configured,call_cap=cap,calls_this_scan=count))
        self.assertEqual(scan_calls(run(0,0)),'zero')
        self.assertEqual(scan_calls(run(4,4)),'used')
        self.assertEqual(scan_calls(run(4,1)),'remaining')
        self.assertEqual(scan_calls(run(1,0,False)),'unconfigured')
        self.assertEqual(scan_calls(run(0,1)),'unknown')
        self.assertEqual(scan_calls(run(0,False)),'unknown')
        self.assertEqual(scan_calls({}),'unknown')
        mismatch=run(0,0)
        mismatch['config']['model_call_limit']=1
        self.assertEqual(scan_calls(mismatch),'unknown')
