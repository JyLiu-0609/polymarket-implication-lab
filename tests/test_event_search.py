import json
import os
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from polyarb.audit import validate_answer
from polyarb.discovery import replay
from polyarb.expanded import predicate
from polyarb.intake import daily_cap, run_one
from polyarb.logic import deterministic_review
from polyarb.markets import rule_hash
from polyarb.pricing import Book, fresh
from polyarb.routes import discover_events, leads, quoted_events
from polyarb.rotation import history, mark_requested
from polyarb.store import Store
from polyarb.survey import report
from polyarb.util import ROOT, Blocked, load_config, epoch, utc


class EventSearchTests(unittest.TestCase):
    def setUp(self):
        self.data=json.loads((ROOT/'data/event_rules.json').read_text())
        self.markets={m['id']:m for m in self.data['markets']}
        self.cfg=load_config()
        self.now=epoch('2026-12-18T06:50:00Z')
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(tmp.name)

    def test_live_codex_slate_full_evidence_and_conditional_ruling(self):
        outcome={}
        for r in self.data['reviews']:
            a,b=self.markets[r['a']],self.markets[r['b']]
            self.assertEqual([rule_hash(a),rule_hash(b)],[r['rule_hash_a'],r['rule_hash_b']])
            self.assertTrue(r['nominated_check'])
            validate_answer(r['model_answer'],a,b)
            outcome[a['id']]=deterministic_review(a,b,self.now)['status']
            if outcome[a['id']]=='proven':
                self.assertEqual(deterministic_review(b,a,self.now)['status'],'rejected')
                self.assertNotEqual(deterministic_review(dict(a,description=a['description']+' revised'),b,self.now)['status'],'proven')
        self.assertEqual(outcome,{'690220':'needs_review','7735406':'proven','3090816':'proven'})

    def test_same_security_window_side_and_exact_fallback_required(self):
        a,b=self.markets['7335894'],self.markets['7335895']
        self.assertLess(a['createdAt'],b['createdAt'])
        self.assertEqual(deterministic_review(a,b,self.now)['status'],'proven')
        for change in (dict(startDate='2026-12-05T15:00:00Z'),
                       dict(question=b['question'].replace('HIGH','LOW')),
                       dict(description=b['description'].replace('primary exchange','third party')),
                       dict(question=b['question'].replace('NVIDIA','Tesla')),
                       dict(resolutionSource='another source'),dict(fallbackResolutionType='lfmp')):
            self.assertNotEqual(deterministic_review(a,dict(b,**change),self.now)['status'],'proven')
        self.assertNotEqual(deterministic_review(a,self.markets['7335761'],self.now)['status'],'proven')
        self.assertIsNone(predicate(dict(b,description=b['description'].replace('NVIDIA (NVDA)','{security}'))))

    def test_sector_visits_resume_across_restarts_and_skip_old_event_ids(self):
        history(self.store)
        mark_requested(self.store,[dict(a='a',b='b',family='events:old,other')],'before')
        self.assertEqual(quoted_events(self.store),{'old','other'})
        m=[dict(self.markets[k],active=True,closed=False,acceptingOrders=True,
                tradingEligible=True,liquidityNum=500) for k in ('7335894','7335895')]
        events=[dict(id=k,markets=m) for k in ['old','new']]
        self.assertEqual(list(leads(events,quoted_events(self.store),self.cfg,self.now)),['new'])
        calls={}
        class Client:
            def get(inner,url,params):
                tag=params['tag_slug']
                calls.setdefault(tag,[]).append(params.get('after_cursor'))
                if tag=='offline':
                    raise Blocked('HTTP 503')
                return dict(events=events,next_cursor=tag if 'after_cursor' not in params else None)
        cfg=dict(self.cfg,event_tags=['stocks','offline','music','science'])
        with patch('polyarb.routes.time.time',return_value=self.now),patch('polyarb.routes.registry',return_value={}):
            ids,stats=discover_events(Client(),self.store,cfg)
            self.assertEqual(set(ids),set(x['id'] for x in m))
            self.assertIn('error',stats['tags']['offline'])
            discover_events(Client(),Store(self.store.directory),cfg)
            discover_events(Client(),self.store,cfg)
        self.assertEqual(calls['stocks'],[None,'stocks'])
        self.assertEqual(calls['music'],[None])

    def test_daily_nomination_budget_pause_and_two_hour_cooldown(self):
        env={'LLM_PROVIDER':'codex_cli','LLM_MODEL':'test','POLYARB_CODEX_DAILY':'24'}
        with patch.dict(os.environ,env),patch('polyarb.intake.shortlist',return_value=[{},{}]), \
                patch('polyarb.intake.nominate') as nominate:
            self.assertEqual(daily_cap(),24)
            run_one(self.store,self.cfg)
            nominate.assert_not_called()
            self.store.put('control','watch',True)
            for i in range(4):
                self.store.put('codex_attempt',str(i),dict(at=utc(),state='needs_human_review'))
            run_one(self.store,self.cfg)
            nominate.assert_called_once()
            self.store.put('codex_attempt','n',dict(at=utc(),kind='nomination',picks=[],state='nominated'))
            run_one(self.store,self.cfg)
            nominate.assert_called_once()
            os.environ['POLYARB_CODEX_DAILY']='25'
            self.assertEqual(daily_cap(),0)

    def test_recovered_real_pair_reprices_at_its_own_clock(self):
        path=ROOT/'data/stream_recovery.json'
        x=json.loads(path.read_text())
        with self.assertRaisesRegex(Blocked,'stale_book'):
            books=[Book.parse(x['before_'+leg],x[leg],side) for leg,side in [('a','no'),('b','yes')]]
            fresh(books,max(b.received for b in books),x['config'])
        result=replay(path)
        self.assertTrue(result['matches_saved'])
        self.assertEqual(str(result['best']['net_floor']),'-5.43094')
        self.assertLess(result['best']['skew_seconds'],.004)

    def test_recount_event_trial_without_resetting_pair_or_group_history(self):
        trial=json.loads((ROOT/'data/route_trial.json').read_text())
        seen=set();events=set()
        for r in trial['rounds']:
            self.assertEqual(r['valid'],r['rest']+len(r['recovered']))
            self.assertEqual(r['valid']+sum(r['blocked'].values()),len(r['rows']))
            self.assertEqual(r['first'],sum(row[4] for row in r['rows']))
            self.assertEqual(r['new_groups'],len(r['new_events']))
            self.assertEqual(r['valid'],sum(row[5] for row in r['rows']))
            self.assertEqual(r['positive'],sum(row[6] for row in r['rows']))
            for family,topic,title in r['new_events']:
                self.assertNotIn(family,events)
                self.assertTrue(any(row[3]==family and row[4] for row in r['rows']))
            for a,b,topic,family,new,*_ in r['rows']:
                if new:
                    self.assertNotIn((a,b),seen)
                seen.add((a,b));events.add(family)
        self.assertTrue(any(r['new_groups'] for r in trial['rounds']))
        self.assertTrue(any(r['recovered'] for r in trial['rounds']))
