"""Prior coverage is a property of the retained prefix, never a lifetime label."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from polyarb.observation_window import add_prior
from polyarb.store import Store
from polyarb.util import utc


class PriorCoverageTests(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store=Store(Path(root.name))
        self.target=dict(id='current',state='recorded',at=utc(400100),scan_start=utc(400000),
                         entries=[dict(a='2',b='1',group='g'),dict(a='5',b='9',group='unclassified')])

    def put(self,key,t,pair=('1','2'),priced=True,**changes):
        from polyarb.survey import day
        row=dict(id=key,at=utc(t-3),valid=int(priced),first=0,repeat=1,
                 checks=[[pair[1],pair[0],'g',False,'no_positive_size' if priced else 'quote_blocked']],
                 survey=dict(rows=[[*pair,'stocks','g',False,priced,False,False]],started=utc(t-4),day=day(t-3)),
                 stream=dict(finished_at=utc(t-1)))
        row.update(changes)
        self.store.put('scout_round',key,row)
        with self.store.connect() as db:
            db.execute('UPDATE objects SET updated=? WHERE key=?',(t,key))

    def read(self):
        result=deepcopy(self.target)
        with self.store.readonly(self.store.directory).snapshot() as view:
            add_prior(view,[result])
        return result

    def test_ignores_current_later_simultaneous_and_out_of_range(self):
        self.put('old',50000)
        self.put('prior',300000,priced=False)
        self.put('different',399600,pair=('1','8'))
        self.put('same-clock',400000)
        self.put('later',400100)
        self.put('current',400160)
        r=self.read()
        self.assertEqual(r['history']['rounds'],2)
        a,b=[e['prior'] for e in r['entries']]
        self.assertEqual((a['attempts'],a['priced'],a['group_priced']),(1,0,True))
        self.assertEqual(a['today'],0)
        self.assertIsNone(b['group_priced'])
        self.assertEqual(b['attempts'],0)
        self.put('paid',399900)
        after=self.read()['entries'][0]['prior']
        self.assertEqual((after['attempts'],after['priced'],after['today']),(2,1,1))
        self.assertEqual(after['last_price'],utc(399897))

    def test_absence_and_contradictions_are_not_zero(self):
        self.assertEqual(self.read()['history']['state'],'unknown')
        self.put('bad',399990,valid=0)
        r=self.read()
        self.assertEqual(r['history']['state'],'unknown')
        self.assertNotIn('prior',r['entries'][0])

    def test_reversed_order_does_not_leak_later_quote(self):
        self.put('past',399800,priced=False)
        self.put('current',400200)
        future=dict(deepcopy(self.target),id='later',scan_start=utc(400201),at=utc(400210))
        with self.store.readonly(self.store.directory).snapshot() as view:
            add_prior(view,[future,self.target])
        self.assertEqual(self.target['entries'][0]['prior']['priced'],0)
        self.assertEqual(future['entries'][0]['prior']['priced'],1)

    def test_unknown_label_and_unavailable_start(self):
        self.put('past',399800)
        self.target.pop('scan_start')
        self.assertEqual(self.read()['history']['state'],'unknown')

    def test_delayed_publication_or_conflicting_pair_is_unknown(self):
        self.put('wrong',399990,checks=[['2','7','g',False,'no_positive_size']])
        self.assertEqual(self.read()['history']['state'],'unknown')
        self.put('wrong',399990,stream=dict(finished_at=utc(400001)))
        self.assertEqual(self.read()['history']['state'],'unknown')

    def test_published_inputs_and_missing_history(self):
        import json
        from scripts.replay_prior_prices import PRIOR,REPORT,summarize
        from polyarb.util import Blocked,digest
        data=json.loads(REPORT.read_text())
        evidence=json.loads(PRIOR.read_text())
        self.assertEqual(evidence['windows'],digest(data))
        rows=evidence['rows']
        self.assertEqual(summarize(rows,data),evidence['results'])
        selected=next(r for r in rows if r['matches'])
        selected['matches'][0][4]=1000
        with self.assertRaises(Blocked):
            summarize(rows,data)
        selected['matches'].pop()
        with self.assertRaises(Blocked):
            summarize(rows,data)
