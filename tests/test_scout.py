import json
import tempfile
import threading
import unittest
from unittest.mock import patch

from polyarb.audit import discover
from polyarb.logic import deterministic_review
from polyarb.rotation import history, identity, mark_requested, plan
from polyarb.scout import RollingStore, Scout
from polyarb.store import Store
from polyarb.util import ROOT, Blocked, load_config, utc


class ScoutTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.store = Store(d.name)
        self.cfg = load_config()
        self.cases = json.loads((ROOT/'data/close_low_cases.json').read_text())['markets']

    def test_common_low_and_close_never_mix_directions_or_dates(self):
        low, high, lower_close, higher_close = self.cases
        for a, b, op in ((low,high,'<='),(higher_close,lower_close,'>')):
            r = deterministic_review(a, b, 0)
            self.assertEqual((r['status'],r['measurement']['operator']), ('proven',op))
            reverse = deterministic_review(b, a, 0)
            self.assertEqual(reverse['status'],'rejected')
            self.assertIn('pays 0', reverse['counterexample_attempt'])
            for change in ({'resolutionSource':'another exchange'}, {'additionalContext':'price override'},
                           {'description':a['description']+' Extra rule.'},{'createdAt':None},
                           {'endDate':'2026-12-20T17:00:00Z'},{'negRisk':True}):
                self.assertNotEqual(deterministic_review({**a,**change},b,0)['status'],'proven')
        self.assertNotEqual(deterministic_review(high,lower_close,0)['status'],'proven')
        tomorrow = {**higher_close, 'endDate':'2026-12-12T17:00:00Z',
                    'question':higher_close['question'].replace('December 11','December 12')}
        self.assertNotEqual(deterministic_review(tomorrow,lower_close,0)['status'],'proven')

    def test_full_queue_still_checks_new_templates_without_overwriting(self):
        cfg = dict(self.cfg,background=True,discovery_queue_limit=1)
        rows, counts = discover(self.cases,cfg,self.store)
        self.assertEqual(counts['baselines'],0)
        self.assertTrue(counts['transient_reviews'])
        self.assertEqual(len({identity(c) for c in rows}),2)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM discovery_queue').fetchone()[0],1)

    def test_direction_version_and_control_cannot_inflate_first_quotes(self):
        old = {'a':'b','b':'a','family':'group','review':{'status':'proven'}}
        self.store.put('run','previous',{'id':'previous','finished_at':utc(500),
                                         'candidates':[old,dict(old,b='ignored',status='deferred_by_book_budget'),
                                                       dict(old,b='other',quote_error='metadata_revalidation:lost')]})
        self.assertEqual(history(self.store),{('a','b'):500})
        batch = [dict(old,a='a',b='b',rule_hash_b='changed'),dict(old,b='c'),
                 dict(old,b='d',family='new'),dict(old,b='b')]
        mark_requested(self.store,batch,'now')
        self.assertEqual([c.get('first_quote') for c in batch],[False,True,True,None])
        self.assertEqual([c.get('first_group') for c in batch],[False,False,True,None])
        self.assertEqual(set(history(Store(self.store.directory))),{('a','b'),('b','c'),('b','d')})

    def test_cooldown_limits_revisits_and_fresh_groups_come_first(self):
        markets = {k:{} for k in 'abcdef'}
        cfg = dict(self.cfg,max_book_pairs=4,revisit_seconds=600,revisit_limit=1,control_quote_limit=1)
        past = {('a','b'):20,('a','c'):10,('a','d'):950}
        rows = [dict(a='a',b=b,family='seen' if b!='f' else 'unseen') for b in 'bcdef']
        rows.append(dict(a='f',b='a',family='unseen'))
        controls = [dict(a='b',b='b'),dict(a='c',b='c')]
        result = plan(rows,controls,markets,cfg,past,1000,{'seen'})
        self.assertEqual([c['b'] for c in result],list('fecb'))
        cfg['max_book_pairs']=2
        self.assertEqual([c['b'] for c in plan(rows,controls,markets,cfg,past,1000,{'seen'})],list('fe'))

    def test_recent_price_hints_can_only_use_one_third_of_spare_revisits(self):
        markets={k:dict(bestAsk='0.8',bestBid='0.5',_fetched_at=utc(995)) for k in 'abcdefgh'}
        for k in 'efgh':
            markets[k]['bestAsk']='0.4'
        markets['e'].update(bestAsk='0.01',_fetched_at=utc(500))
        markets['f'].update(bestAsk='0.10')
        rows=[dict(a='a',b=k,family=k) for k in 'bcdefgh']
        past={('a',k):i for i,k in enumerate('bcdef',1)}
        past[('a','g')]=990
        cfg=dict(self.cfg,max_book_pairs=4,revisit_limit=9,revisit_seconds=600)
        chosen=plan(rows,[],markets,cfg,past,1000)
        self.assertEqual([r['b'] for r in chosen],list('hfbc'))
        self.assertEqual([r['revisit_hint_cost'] for r in chosen if 'revisit_hint_cost' in r],['0.60'])
        self.assertFalse(any('status' in r or 'curve' in r for r in chosen))

    def test_restart_does_not_fabricate_a_watch_transition(self):
        worker=Scout(self.store,self.cfg,True)
        worker.set_enabled(False,source='dashboard')
        def updated():
            with self.store.connect() as db:
                return db.execute("SELECT updated FROM objects WHERE kind='control' AND key='watch'").fetchone()[0]
        stamp=updated()
        restarted=Scout(self.store,self.cfg,True)
        restarted.set_enabled(False,source='local_api')
        self.assertEqual(stamp,updated())
        self.assertEqual([r['body'] for r in self.store.timeline('watch')],
                         [dict(source='startup',enabled=True),dict(source='dashboard',enabled=False)])

    def test_pause_persists_and_emergency_latch_blocks_new_cycle(self):
        worker = Scout(self.store,self.cfg,True)
        self.assertEqual(worker.cfg['model_call_limit'],0)
        self.assertFalse(worker.cfg['control_quote_limit'])
        with self.assertRaises(Blocked):
            worker.set_enabled('true')
        worker.set_enabled(False)
        restarted = Scout(self.store,self.cfg,True)
        self.assertFalse(restarted.snapshot()['enabled'])
        self.store.put('control','emergency_stop',True)
        restarted.set_enabled(True)
        observed = threading.Event()
        update = restarted.update
        def capture(**kw):
            update(**kw)
            if kw.get('stage')=='stopped':
                observed.set()
        with patch.object(restarted,'cycle') as cycle, patch.object(restarted,'update',side_effect=capture):
            restarted.thread.start()
            try:
                self.assertTrue(observed.wait(2))
                cycle.assert_not_called()
            finally:
                restarted.close()
                restarted.thread.join(2)
        self.assertFalse(restarted.thread.is_alive())

    def test_failed_cycle_backs_off_and_can_be_paused(self):
        worker=Scout(self.store,self.cfg,True)
        with patch.object(worker,'cycle',side_effect=Blocked('offline')), patch.object(worker.wake,'wait',side_effect=lambda seconds: worker.close()) as wait:
            worker.loop()
        self.assertEqual(worker.snapshot()['error'],'offline')
        wait.assert_called_once_with(20)

    def test_rolling_cache_never_deletes_prior_cli_or_positive_evidence(self):
        store=RollingStore(self.store.directory)
        self.store.put('run','manual',{'id':'manual'})
        self.store.put('book','manual-book',{'original':1})
        for i in range(1,5):
            run=f'live-{i:012x}'
            store.begin(run)
            result={'id':run,'coverage':dict(first_quotes=1,repeat_quotes=0,quoted_groups=1,first_groups=0),
                    'discovery':{'catalog':{'new_market_ids':2}},'finished_at':utc(),'valid_quotes':0,
                    'positive_snapshot_quotes':int(i==2),'trades_this_run':[],'candidates':[],
                    'stream_observation':{'positive_pairs':int(i==3)}}
            store.put('run',run,result)
            store.put('book',run,{'i':i})
            store.event(run,'sample',{'i':i})
            (store.directory/'discovery_stream'/'rolling'/run).mkdir(parents=True)
            store.finish(result,keep=1)
        self.assertEqual(self.store.get('book','manual-book'),{'original':1})
        self.assertEqual(self.store.get('run','manual'),{'id':'manual'})
        self.assertIsNone(self.store.get('book','live-000000000001'))
        self.assertFalse(self.store.timeline('live-000000000001'))
        self.assertEqual(len(self.store.all('scout_round')),4)
        self.assertEqual(len(self.store.all('run')),4)
        for i in (2,3,4):
            self.assertEqual(self.store.get('book',f'live-{i:012x}'),{'i':i})

    def test_movie_score_exact_cutoff_and_missing_data_branch(self):
        a,b=json.loads((ROOT/'data/movie_cases.json').read_text())['markets']
        result=deterministic_review(a,b,0)
        self.assertEqual(result['status'],'proven')
        self.assertEqual(result['measurement']['operator'],'>=')
        self.assertIn('both resolve No',result['counterexample_attempt'])
        self.assertEqual(deterministic_review(b,a,0)['status'],'rejected')
        for change in ({'question':a['question'].replace('Artificial','Another movie')},
                       {'endDate':'2027-01-11T16:00:00Z'},
                       {'description':a['description'].replace('15, 2027','16, 2027')},
                       {'description':a['description'].replace('All Critics','Top Critics')}):
            self.assertNotEqual(deterministic_review({**a,**change},b,0)['status'],'proven')

    def test_public_trial_counts_unique_requests_independently(self):
        from collections import Counter
        from polyarb.util import dec
        data=json.loads((ROOT/'data/orbit_trial.json').read_text())
        seen=set(map(tuple,data['prior_unordered_pairs']))
        groups=set(data['prior_groups'])
        before=len(seen)
        hits=Counter()
        labels=set()
        for run in data['rounds']:
            first=0
            for a,b,family,is_first,decision,net in run['checks']:
                key=tuple(sorted((a,b)))
                self.assertEqual(is_first,key not in seen)
                first+=int(is_first)
                seen.add(key)
                labels.add(family)
                hits[decision]+=1
                if net is not None:
                    self.assertLessEqual(dec(net),0)
            self.assertEqual((first,len(run['checks'])-first),(run['first'],run['repeats']))
            self.assertEqual((run['positive'],run['paper'],run['model_calls']),(0,0,0))
        summary=data['summary']
        self.assertEqual(hits,summary['snapshot_outcomes'])
        self.assertEqual(len(seen)-before,summary['first_pairs'])
        self.assertEqual(len(labels-groups),summary['new_groups'])
        self.assertEqual(len(labels),summary['quoted_groups'])

    def test_lookback_uses_only_completed_background_records_across_restarts(self):
        import time
        from polyarb.scout import last_day
        self.assertEqual(last_day(self.store)['rounds'],0)
        history(self.store)
        mark_requested(self.store,[dict(a='1',b='2',family='film'),dict(a='1',b='3',family='film')],'r')
        self.store.put('scout_round','r',dict(at=utc(),first=2,repeat=0,new=3,valid=1,positive=0,
                                            trades=0,stream={'covered_seconds':14.657}))
        result=last_day(Store(self.store.directory))
        self.assertEqual((result['first_groups'],result['first'],result['covered_seconds']),(1,2,14.657))
        self.assertEqual(last_day(self.store,time.time()+86401)['first_groups'],0)

    def test_trial_does_not_extrapolate_first_three_rounds(self):
        first=json.loads((ROOT/'data/orbit_trial.json').read_text())['rounds']
        runs=json.loads((ROOT/'data/orbit_ten_rounds.json').read_text())['rounds']
        self.assertEqual([r['id'] for r in first], [r['id'] for r in runs[:3]])
        self.assertEqual([r['first'] for r in runs],[60,60,58,42,28,28,12,8,3,0])
        groups=[g for r in runs for g in r['new_event_groups']]
        self.assertEqual(len(groups),len(set(groups)))
        self.assertEqual(len(groups),13)
        for key,total in dict(first=299,repeat=79,new=4332,valid=42,positive=0,
                              trades=0,stream_positive=0,stream_seconds=479.702).items():
            self.assertAlmostEqual(sum(r[key] for r in runs),total)
