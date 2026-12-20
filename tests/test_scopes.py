import json
import tempfile
import unittest
from unittest.mock import patch

from polyarb import breadth, rule_links, scopes
from polyarb.audit import discover, retrieve
from polyarb.logic import deterministic_review, payoff
from polyarb.markets import rule_hash, tradable
from polyarb.rotation import history, mark_requested, plan
from polyarb.routes import discover_events
from polyarb.store import Store
from polyarb.util import ROOT, Blocked, epoch, load_config


class EventScopeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(tmp.name)
        self.cfg=dict(load_config(),background=True,cross_discovery=True)
        self.data=json.loads((ROOT/'data/event_scopes.json').read_text())
        self.markets={m['id']:m for m in self.data['markets']}
        self.now=epoch('2026-12-18T08:30:32Z')
        self.control=json.loads((ROOT/'data/disjoint_trial.json').read_text())

    def test_post_study_counts_and_identity(self):
        d=self.control
        index={m:i for i,m in enumerate(d['markets'])}
        group={m:g for g,ids in enumerate(d['groups']) for m in ids}
        old={tuple(v) for v in d['control']}
        self.assertEqual(self.data['id'],d['summary']['id'])
        self.assertEqual(len(self.data['links']),4)
        self.assertEqual(sum(v['different_batches'] for v in self.data['links']),3)
        for lead in self.data['links']:
            a,b=[self.markets[lead[k]] for k in 'ab']
            i,j=index[a['id']],index[b['id']]
            self.assertEqual(lead['different_batches'],group[i]!=group[j])
            self.assertNotIn(tuple(sorted((i,j))),old)
            self.assertTrue(breadth.disjoint(a,b))
            for x,y in ((a,b),(b,a)):
                self.assertNotEqual(deterministic_review(x,y,self.now)['status'],'proven')
        for mid,m in self.markets.items():
            self.assertEqual(m['events'][0]['id'],d['events'][index[mid]])
        self.assertEqual([tuple(sorted(index[mid] for mid in c.ids)) in old
                          for c in scopes.CASES],[False,True])

    def test_witness_direction_rules_and_early_end(self):
        for case in scopes.CASES:
            a,b=[self.markets[k] for k in case.ids]
            for m in (a,b):
                tradable(m,self.now)
            result=deterministic_review(a,b,self.now)
            self.assertEqual(result['status'],'proven')
            self.assertEqual(result['rule_hash_a'],case.narrow.version_hash)
            self.assertEqual(result['rule_hash_b'],case.broad.version_hash)
            moved=dict(a,events=[dict(id='unrelated')])
            self.assertEqual(rule_hash(moved),rule_hash(a))
            scopes.revalidate(result,a,b)
            with self.assertRaisesRegex(Blocked,'scope_rules_changed'):
                scopes.revalidate(result,moved,b)
            self.assertFalse(breadth.disjoint(a,b))
            self.assertEqual(deterministic_review(b,a,self.now)['status'],'rejected')
            self.assertIn('pays 0',deterministic_review(b,a,self.now)['counterexample_attempt'])
            self.assertLessEqual(epoch(a['endDate']),epoch(b['endDate']))
            with self.assertRaises(Blocked):
                tradable(a,epoch(a['endDate']))
            for change in (dict(description=b['description']+' Exception.'),dict(startDate=a['endDate']),
                           dict(question='Similar question'),dict(events=[dict(id='different')]),
                           dict(resolutionSource='changed'),dict(fallbackResolutionType='last_price'),
                           dict(negRisk=True),dict(clarifications=['qualifier']),dict(sportsMarketType='totals')):
                self.assertNotEqual(deterministic_review(a,dict(b,**change),self.now)['status'],'proven')
        self.assertEqual(min(r['payout'] for r in payoff(1,1) if r['admissible']),1)
        self.assertEqual(min(r['payout'] for r in payoff(1,1,False)),0)

    def test_full_queue_routes_both_new_pairs_without_contaminating_control(self):
        items=list(self.markets.values())
        control,_=retrieve(items,self.cfg,templates=True)
        self.assertFalse(any(v['retrieval']=='reviewed_scope' for v in control))
        cfg=dict(self.cfg,discovery_queue_limit=0)
        chosen,_=discover(items,cfg,self.store)
        scope=[v for v in chosen if v['retrieval']=='reviewed_scope']
        self.assertEqual({(v['a'],v['b']) for v in scope},{c.ids for c in scopes.CASES})
        self.assertTrue(all(v['transient'] for v in scope))
        requests=plan(scope,[],self.markets,cfg,history(self.store),self.now)
        self.assertEqual(len(requests),2)
        self.assertFalse(history(self.store))
        self.assertFalse(self.store.trades())

    def test_refresh_hints_only_no_repeats_after_first_request(self):
        class Empty:
            def get(self,*args):
                return {'events':[]}
        with patch('polyarb.routes.time.time',return_value=self.now),patch('polyarb.routes.registry',return_value={}):
            planned,stats=discover_events(Empty(),self.store,self.cfg)
            self.assertEqual(set(planned),{k for c in scopes.CASES for k in c.ids})
            self.assertEqual(planned,stats['scope_refresh_ids'])
            self.assertFalse(scopes.refresh_ids(self.store,self.now+100))
            history(self.store)
            a,b=scopes.CASES[0].ids
            mark_requested(self.store,[dict(a=b,b=a)],'test')
            self.assertEqual(scopes.refresh_ids(self.store,self.now+3601),list(scopes.CASES[1].ids))
            self.assertFalse(scopes.refresh_ids(self.store,epoch('2028-01-01T00:00:00Z')))

    def test_rule_references_stay_offline_and_bind_frozen_inputs(self):
        items=list(self.markets.values())
        # Frequency counts change in this eleven-contract subset.
        t=breadth.build(items,dict(started='sample'),self.cfg)
        t['snapshot']=self.store.evidence('comparison_rules',items)
        self.store.put('comparison',t['id'],t)
        result=rule_links.report(self.store,t['id'],include_rules=True)
        hits={(p['a'],p['b']) for p in result['entries']}
        self.assertTrue({(p['a'],p['b']) for p in self.data['links']}.issubset(hits))
        self.assertEqual(len(result['reviewed_scopes']),2)
        self.assertFalse(self.store.all('codex_attempt'))
        self.assertFalse(self.store.all('book'))
        self.assertEqual(self.store.get('control','watch'),None)
        self.store.put('comparison_rules',t['snapshot'],items[:-1])
        with self.assertRaisesRegex(Blocked,'snapshot_mismatch'):
            rule_links.report(self.store)

    def test_one_way_mentions_and_boilerplate_cannot_qualify(self):
        phrase=' '.join('word'+str(j) for j in range(35))
        a,b=[dict(question=q,description=phrase+' '+w) for q,w in
             [('Will Xavia win?', 'ypsilon'),('Did Ypsilon rise?', 'xavia')]]
        self.assertEqual(len(rule_links.links([a,b])),1)
        self.assertFalse(rule_links.links([a,dict(b,description=phrase)]))
        self.assertFalse(rule_links.links([a,b]+[dict(question='Third item?',description=phrase)]*7))
        self.assertFalse(rule_links.links([a,dict(b,question='Xavia and Ypsilon?')]))
        self.assertFalse(rule_links.links([a,dict(b,description=phrase+'\nThe resolution source is Xavia.')]))
        self.assertFalse(rule_links.links([a,dict(b,description=phrase+' https://xavia.test')]))
