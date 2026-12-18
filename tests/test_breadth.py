import itertools
import json
import os
import tempfile
import time
import unittest
from collections import Counter
from unittest.mock import patch

from polyarb import breadth as b
from polyarb.audit import validate_answer
from polyarb.bridge_index import events
from polyarb.intake import run_one
from polyarb.markets import rule_hash
from polyarb.store import Store
from polyarb.survey import report as daily
from polyarb.util import Blocked, ROOT, dumps, epoch, load_config, utc


class BreadthTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s=Store(temp.name)
        self.cfg=load_config()
        self.d=json.loads((ROOT/'data/disjoint_trial.json').read_text())
        self.items=[self.d['cases'][0][k] for k in 'ab']
        self.now=epoch(self.d['summary']['created'])
        self.env=dict(LLM_PROVIDER='codex_cli',LLM_MODEL='test',POLYARB_CODEX_DAILY='24')
        self.row=dict(a=0,b=1,bridge='membership',challenge='effective date',strength='candidate')

    def test_public_comparison(self):
        d=self.d
        terms=list(map(set,d['term_ids']))
        n=len(terms)
        self.assertEqual(n,1200)
        self.assertEqual(len(set(d['events'])),n)
        self.assertEqual(len(set(d['markets'])),n)
        self.assertEqual(sorted(itertools.chain(*d['groups'])),list(range(n)))
        self.assertEqual([len(g) for g in d['groups']],[274,293,347,286])
        self.assertFalse(set(d['events']) & set(json.loads((ROOT/'data/bridge_cases.json').read_text())['events']))
        def count(pairs):
            return sum(terms[i].isdisjoint(terms[j]) for i,j in pairs)
        self.assertEqual(count(itertools.combinations(range(n),2)),683114)
        self.assertEqual(sum(count(itertools.combinations(g,2)) for g in d['groups']),170449)
        control={tuple(sorted(pair)) for pair in d['control']}
        self.assertEqual((len(control),count(control)),(1547,8))
        self.assertEqual(sum(d['raw_per_screen']),7)
        self.assertEqual(Counter(c['verdict'] for c in d['cases']),dict(rejected=5,needs_review=1))
        for c in d['cases']:
            i,j=c['index_a'],c['index_b']
            self.assertTrue(any(i in group and j in group for group in d['groups']))
            self.assertNotIn(tuple(sorted((i,j))),control)
            self.assertTrue(b.disjoint(c['a'],c['b']))
            self.assertTrue(terms[i].isdisjoint(terms[j]))
            validate_answer(c['answer'],c['a'],c['b'])
            self.assertEqual(c['answer']['verdict'],c['verdict'])
            for k in 'ab':
                idx=c['index_'+k]
                self.assertEqual(c[k]['id'],d['markets'][idx])
                self.assertEqual(events(c[k]),[d['events'][idx]])
                self.assertEqual(rule_hash(c[k]),c['rule_hash_'+k])
        self.assertEqual(b.vocabulary(d['excluded'][0]['a']) & b.vocabulary(d['excluded'][0]['b']),{'90'})

    def test_control_reverse_dedup_abstain_and_bad_schema(self):
        a,c=self.items
        control={'id':'k','baseline':[[c['id'],a['id'],'reverse']]}
        def picks(*rows):
            return list(b.selections(self.items,{'picks':list(rows)},control))
        self.assertEqual(picks(),[])
        v,w=picks(self.row,dict(self.row,a=1,b=0))
        self.assertTrue(v['in_baseline'])
        self.assertEqual(w['filtered'],'duplicate_pair')
        self.assertEqual(picks(dict(self.row,a=1))[0]['filtered'],'same_subject')
        for bad in (True,-1,2):
            with self.assertRaises(Blocked):
                picks(dict(self.row,a=bad))
        with self.assertRaises(Blocked):
            picks(*[self.row]*11)
        self.assertTrue('us' in b.terms('U.S. annexes?') & b.terms('US recognition?'))

    def test_inputs_unique_and_bounded(self):
        a,c=self.items
        for m in (dict(c,events=a['events']),dict(c,question=a['question'].replace('2026','2028'))):
            with self.assertRaisesRegex(Blocked,'duplicate'):
                b.build([a,m],dict(started=utc()),self.cfg)
        with self.assertRaisesRegex(Blocked,'exceeds'):
            b.layout(self.items,dict(self.cfg,model_max_input_chars=120))
        groups,cards=b.layout(self.items,self.cfg)
        self.assertEqual(sorted(itertools.chain(*groups)),[0,1])
        self.assertLess(len(dumps(cards[0]))+len(b.PROMPT)+150,30000)
        self.assertEqual(b.baseline(self.items,self.cfg),[])

    @patch('polyarb.codex_review.connection',return_value=dict(logged_in=True))
    @patch('polyarb.codex_review.review')
    def test_reservation_snapshot_and_report(self,review,_):
        review.return_value=(dict(picks=[self.row]),{})
        s=self.s
        with patch.dict(os.environ,self.env):
            key=b.create(s,self.cfg,self.items,dict(started=utc()))
            t=b.study_for(s,key)
            self.assertFalse(b.prior_events(s))
            self.assertTrue(b.advance(s,self.cfg,t,True,1))
            self.assertFalse(b.advance(s,self.cfg,t,True,1))
            self.assertFalse(b.screen(s,self.cfg,t,0,24))
            self.assertEqual(review.call_count,1)
            self.assertEqual(b.report(s)['missed'],1)
            self.assertEqual(daily(s)['disjoint']['outside_baseline'],1)
            self.assertEqual(len(b.prior_events(s)[0]['events']),2)
            s.put('comparison_rules',t['snapshot'],list(reversed(self.items)))
            with self.assertRaisesRegex(Blocked,'snapshot_mismatch'):
                b.frozen(s,t)
        self.assertEqual(s.trades(),[])

    def test_skip_old_cards_and_keep_unsent_events(self):
        s=self.s
        s.put('comparison','one',dict(groups=[[0],[1]],events=['i','j'],template_ids=['a','b']))
        s.put('codex_attempt','one',dict(kind='breadth_screen',trial='one',group=0,state='nominated'))
        s.put('codex_attempt','two',dict(kind='breadth_screen',trial='one',group=1,state='started'))
        self.assertEqual(b.prior_events(s),[dict(events=['i'],template_ids=['a'])])
        prior=[dict(events=events(self.items[0]))]
        with patch.object(b,'corpus',return_value={m['id']:m for m in self.items}),patch.object(b,'refresh_population') as fetch,patch('time.time',return_value=self.now):
            items,stats=b.populate(s,self.cfg,2,prior,unseen_only=True)
            self.assertEqual(items,[])
            self.assertEqual(stats['eligible_distinct'],1)
            fetch.assert_not_called()

    def test_auto_ownership_stop_and_cooldown(self):
        s=self.s
        cfg=dict(self.cfg,cross_discovery=True,comparison_events=2)
        with patch.dict(os.environ,self.env),patch.object(b,'populate',return_value=(self.items,dict(started=utc(),eligible_distinct=2))) as get,patch.object(b,'screen',return_value=True) as launch:
            run_one(s,cfg)
            self.assertFalse(get.called)
            s.put('control','watch',True)
            self.assertFalse(b.running(s,True))
            run_one(s,cfg)
            self.assertTrue(get.call_args.kwargs['unseen_only'])
            self.assertEqual(launch.call_count,1)
            self.assertFalse(b.study_for(s)['manual'])
            s.put('control','emergency_stop',True)
            run_one(s,cfg)
            self.assertFalse(b.running(s,False))
            self.assertFalse(b.running(s,True))
            self.assertEqual(launch.call_count,1)
            s.put('control','emergency_stop',False)
            with patch.object(b,'advance',return_value=False):
                b.automatic(s,cfg,24,[],time.time()+3600)
                self.assertEqual(get.call_count,1)
