import json
import os
import tempfile
import unittest
from unittest.mock import patch

from polyarb import bridges as b
from polyarb.audit import validate_answer
from polyarb.bridge_index import archive, corpus, domain, events, follow_queries, keywords, slate, template
from polyarb.discovery import init
from polyarb.intake import run_one
from polyarb.logic import deterministic_review, payoff
from polyarb.markets import rule_hash
from polyarb.routes import standalone
from polyarb.store import Store
from polyarb.survey import report
from polyarb.util import Blocked, ROOT, epoch, load_config


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=Store(tmp.name)
        self.s.put('control','watch',True)
        self.cfg=dict(load_config(),cross_discovery=True)
        self.data=json.loads((ROOT/'data/bridge_cases.json').read_text())
        self.now=epoch(self.data['at'])
        self.cases=self.data['cases']
        self.a,self.b=[self.cases[1][k] for k in 'ab']
        self.env=dict(LLM_PROVIDER='codex_cli',LLM_MODEL='test',POLYARB_CODEX_DAILY='24')
        self.reply=dict(picks=[dict(a=0,b=1,bridge='机制',challenge='例外')],queries=[])

    def test_frozen_live_slate_and_counterexamples(self):
        self.assertEqual(len(set(self.data['events'])),93)
        self.assertEqual(sum(self.data['topics'].values()),93)
        self.assertEqual(len(self.data['topics']),16)
        self.assertEqual([c['verdict'] for c in self.cases],['rejected','needs_review','rejected'])
        self.assertEqual(sum(not c['in_existing_queue'] for c in self.cases),2)
        for row in self.cases:
            a,c=row['a'],row['b']
            validate_answer(row['answer'],a,c)
            self.assertEqual(row['answer']['verdict'],row['verdict'])
            self.assertFalse(set(events(a)) & set(events(c)))
            self.assertNotEqual(domain(a),domain(c))
            self.assertTrue(keywords(a['question']) & keywords(c['question']))
            for k in 'ab':
                self.assertEqual(row['rule_hash_'+k],rule_hash(row[k]))
                self.assertEqual(row[k]['id'],self.data['market_ids'][row['index_'+k]])
                self.assertEqual(row[k]['events'][0]['id'],self.data['events'][row['index_'+k]])
            self.assertEqual(deterministic_review(a,c,self.now)['status'],'needs_review')
        failure=next(r for r in payoff(1,1,False) if r['A']==1 and r['B']==0)
        self.assertEqual(failure['payout'],0)

    def test_scalar_variants_singletons_rotation_and_closed_markets(self):
        a,c=self.a,self.b
        twin=dict(a,id='third',events=[dict(id='other')],question='Fed abolished by May 15, 2029?')
        self.assertEqual(template(twin['question']),template(a['question']))
        bad=dict(c,id='closed',closed=True,events=[dict(id='closed')])
        self.assertFalse(domain(dict(a,question='Will the Carolina Hurricanes score?')))
        ms={m['id']:m for m in [a,c,twin,bad]}
        result=slate(ms,self.cfg,self.now)
        self.assertEqual(len(result),2)
        self.assertEqual(standalone([dict(id='only',markets=[a])],set(),self.cfg,self.now),[a['id']])
        prior=[dict(events=events(a),templates=[template(a['question'])])]
        self.assertEqual(slate(ms,self.cfg,self.now,prior)[0],c)
        init(self.s)
        with patch('time.time',return_value=self.now):
            archive(self.s,ms.values(),self.cfg)
        with self.s.connect() as db:
            db.execute('INSERT INTO discovery_seen VALUES(?,?)',(a['id'],rule_hash(a)))
        self.assertEqual(corpus(self.s),{a['id']:a})
        with self.s.connect() as db:
            db.execute('UPDATE discovery_seen SET rule_hash=?',('changed',))
        self.assertFalse(corpus(self.s))

    def test_followup_can_find_a_different_domain_without_a_shared_title_word(self):
        a=dict(self.a,question='Will trade sanctions take effect?')
        c=dict(self.b,question='Will the orbital launch succeed?',description='Requires an export permit.')
        d=dict(c,question='Will the export permit launch trade sanctions?',id='x',events=[dict(id='other')])
        self.assertFalse(keywords(a['question']) & keywords(c['question']))
        search=dict(index=0,mechanism='claim to test',terms=['export permit'])
        reply=dict(self.reply,queries=[search])
        queries=list(b.queries([a,c],reply))
        prev=dict(events=events(a),queries=queries)
        ms={m['id']:m for m in [a,c,d]}
        ids=follow_queries(ms,prev,self.cfg,self.now)
        self.assertEqual(ids,[a['id'],c['id']])
        self.assertEqual(slate(ms,self.cfg,self.now,[prev],ids)[:2],[a,c])
        self.assertFalse(list(b.proposals([a,c],reply))[0]['filtered'])
        ms[a['id']]=dict(a,description='new')
        self.assertFalse(follow_queries(ms,prev,self.cfg,self.now))

    def test_validation_and_deduplication(self):
        for i in (False,-1,2,1.5):
            bad=dict(self.reply,picks=[dict(self.reply['picks'][0],a=i)])
            with self.assertRaises(Blocked):
                list(b.proposals([self.a,self.b],bad))
            with self.assertRaises(Blocked):
                list(b.queries([self.a,self.b],dict(queries=[dict(index=i,terms=['abc'],mechanism='t')])))
        for c in (dict(self.b,events=self.a['events']),dict(self.b,conditionId=self.a['conditionId']),
                  dict(self.b,question='Fed abolished by 2030?'),dict(self.b,description=self.a['description'])):
            self.assertTrue(list(b.proposals([self.a,c],self.reply))[0]['filtered'])
        reply=dict(self.reply,picks=self.reply['picks']+[dict(self.reply['picks'][0],a=1,b=0)])
        picks=list(b.proposals([self.a,self.b],reply))
        self.assertFalse(picks[0]['filtered'])
        self.assertTrue(picks[1]['filtered'])
        self.assertFalse(b.packet([self.a],dict(self.cfg,model_max_input_chars=40)))

    def run_cycle(self,changed=False):
        markets={m['id']:m for m in [self.a,self.b]}
        fake_answer=dict(self.cases[1]['answer'],relation='implies',verdict='supported')
        def fresh(cfg,items):
            return [markets[m['id']] for m in items]
        with patch.dict(os.environ,self.env),patch('time.time',return_value=self.now), \
                patch('polyarb.bridges.corpus',return_value=markets),patch('polyarb.bridges.refresh',side_effect=fresh), \
                patch('polyarb.codex_review.connection',return_value={'logged_in':True}), \
                patch('polyarb.codex_review.review',side_effect=[(self.reply,{}),(fake_answer,{})]) as review:
            run_one(self.s,self.cfg)
            self.assertEqual(review.call_count,1)
            self.assertEqual(len(review.call_args.args[1]),2)
            if changed:
                markets[self.b['id']]=dict(self.b,additionalContext='changed')
            self.s.put('control','emergency_stop',True)
            run_one(self.s,self.cfg)
            self.assertEqual(review.call_count,1)
            self.s.put('control','emergency_stop',False)
            run_one(self.s,self.cfg)
            run_one(Store(self.s.directory),self.cfg)
            self.assertEqual(review.call_count,1 if changed else 2)
            if not changed:
                packet=review.call_args.args[1]
                self.assertEqual(packet['A']['description'],self.a['description'])
                self.assertNotIn('bridge',packet)
            return report(self.s,'2026-12-18')

    def test_unconfirmed_model_support_never_becomes_a_quote(self):
        r=self.run_cycle()
        self.assertEqual(r['codex_calls'],2)
        x=r['cross_domain']
        self.assertEqual(x['verdicts'],{'supported':1})
        self.assertEqual((x['proven'],x['priced'],x['positive']),(0,0,0))
        key=x['entries'][0]['key']
        info=b.inspect(self.s,key)
        self.assertEqual(info['review']['state'],'needs_human_review')
        self.assertFalse(list(b.validated(self.s,{m['id']:m for m in [self.a,self.b]},self.now)))
        self.s.put('bridge_rules',info['review']['snapshot'],[self.b,self.a])
        with self.assertRaises(Blocked):
            b.inspect(self.s,key)

    def test_changed_rules_skip_review_without_spending_or_substitution(self):
        r=self.run_cycle(True)
        self.assertEqual(r['codex_slots'],1)
        self.assertEqual(r['cross_domain']['entries'][0]['state'],'changed')
        self.assertEqual(r['cross_domain']['reviews'],0)

    def test_one_slot_no_nomination_and_daily_stop(self):
        with patch.dict(os.environ,dict(self.env,POLYARB_CODEX_DAILY='1')),patch('polyarb.bridges.nominate') as n:
            run_one(self.s,self.cfg)
            n.assert_not_called()

    def test_malformed_refresh_or_missing_leg(self):
        with patch('polyarb.bridges.Http.get',return_value=dict(markets=[self.b,self.a])):
            x=b.refresh(self.cfg,[self.a,self.b])
            self.assertEqual(x[0]['id'],self.a['id'])
            self.assertIn('_fetched_at',x[1])
        with patch('polyarb.bridges.Http.get',return_value=dict(markets=[self.b])):
            self.assertIsNone(b.refresh(self.cfg,[self.a,self.b])[0])
        with patch('polyarb.bridges.Http.get',return_value=dict(markets=[self.a,self.a])):
            with self.assertRaises(Blocked):
                b.refresh(self.cfg,[self.a,self.b])

    def test_skip_source_only_search_and_non_target_labels(self):
        a=dict(self.a,question='Will the governor resign?')
        c=dict(self.b,question='Will a meteor strike Earth?',
               description='The primary resolution source will be the Department of Defense.')
        self.assertEqual(domain(c),'science')
        self.assertEqual(domain(dict(c,question='Will Bruno Mars release an album?')),'culture')
        prev=dict(events=events(a),queries=[dict(id=a['id'],hash=rule_hash(a),terms=['Department of Defense'])])
        self.assertEqual(follow_queries({m['id']:m for m in (a,c)},prev,self.cfg,self.now),[])

    def test_no_new_events_no_model_calls(self):
        market_map={m['id']:m for m in [self.a,self.b]}
        prev=[dict(events=events(self.a)+events(self.b))]
        with patch('polyarb.bridges.corpus',return_value=market_map), \
                patch('polyarb.bridges.refresh',return_value=list(market_map.values())), \
                patch('polyarb.codex_review.connection',return_value={'logged_in':True}), \
                patch('polyarb.codex_review.review') as call:
            b.nominate(self.s,self.cfg,prev,24,self.now)
            call.assert_not_called()
            self.assertFalse(self.s.all('codex_attempt'))

    def test_atomic_cross_midnight_search_limit(self):
        from polyarb.intake import reserve
        midnight=epoch('2026-12-18T16:00:00Z')
        self.assertTrue(reserve(self.s,dict(key='a',kind='bridge_search'),24,midnight-30))
        self.assertFalse(reserve(self.s,dict(key='b',kind='bridge_search'),24,midnight+30))
        self.assertTrue(reserve(self.s,dict(key='c',kind='bridge_search'),24,midnight+7200))

    def test_query_loop_with_one_hidden_rule_and_reversed_pair(self):
        # Synthetic rule dependency across unrelated titles. Only the complete
        # description of A states that export authorization is mandatory.
        a=dict(self.a,question='Will a lunar launch succeed?',
               description='Yes only if the launch succeeds and an export permit has been issued by noon.')
        c=dict(self.b,question='Will trade restrictions ease?',
               description='Yes if an export permit is issued by the end of the day, or sanctions are lifted.')
        reply=dict(picks=[],queries=[dict(index=0,terms=['export permit'],mechanism='necessary license')])
        previous=dict(events=events(a),queries=list(b.queries([a],reply)))
        markets={m['id']:m for m in (a,c)}
        follow=follow_queries(markets,previous,self.cfg,self.now)
        self.assertEqual(follow,[a['id'],c['id']])
        picks=list(b.proposals([a,c],self.reply))
        self.assertFalse(picks[0]['filtered'])
        self.assertEqual(deterministic_review(a,c,self.now)['status'],'needs_review')
        batch=dict(kind='bridge_search',state='nominated',key='x',picks=[dict(picks[0],search='x')],
                   events=events(a)+events(c),topics={'technology':1,'trade':1},ids=follow,excluded=[])
        result=b.report([batch],set(),[])
        self.assertEqual([result[k] for k in ('disjoint','reviews','proven','priced')],[1,0,0,0])
