from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from polyarb.audit import validate_answer
from polyarb.discovery import replay, select
from polyarb.expanded import predicate, registry, sports
from polyarb.frontier import enroll, refresh_ids
from polyarb.intake import daily_cap, nominate, reserve, signal, run_one
from polyarb.logic import deterministic_review
from polyarb.markets import token, rule_hash
from polyarb.rotation import mark_requested, history
from polyarb.store import Store
from polyarb.survey import report, day, paired
from polyarb.util import ROOT, Blocked, load_config, epoch, utc


class SectorTests(unittest.TestCase):
    def setUp(self):
        self.fixture=json.loads((ROOT/'data/sector_cases.json').read_text())
        new=json.loads((ROOT/'data/event_rules.json').read_text())
        v1=json.loads((ROOT/'data/v1_rule_cases.json').read_text())
        self.markets={m['id']:m for m in self.fixture['markets']+new['markets']+v1['markets']}
        self.game=json.loads((ROOT/'data/totals_capture.json').read_text())
        self.a,self.b=self.game['a'],self.game['b']
        self.now=self.game['observed_epoch']
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=Store(tmp.name)
        self.cfg=load_config()

    def test_real_codex_evidence_and_independent_adjudication(self):
        counts=Counter()
        for advice in self.fixture['reviews']:
            a,b=[self.markets[advice[k]] for k in 'ab']
            self.assertEqual([rule_hash(a),rule_hash(b)],[advice['rule_hash_a'],advice['rule_hash_b']])
            validate_answer(advice['model_answer'],a,b)
            self.assertEqual(advice['model_answer']['verdict'],'supported')
            result=deterministic_review(a,b,self.now)
            counts[result['status']]+=1
            self.assertEqual(deterministic_review(b,a,self.now)['status'],'rejected')
            self.assertEqual(deterministic_review(dict(a,additionalContext='new'),b,self.now)['status'],'needs_review')
            self.assertNotEqual(deterministic_review(dict(a,description=a['description']+' Override.'),b,self.now)['status'],'proven')
        self.assertEqual(counts,{'proven':3,'needs_evidence':1})

    def test_reviewed_signatures_and_nested_start_times(self):
        for spec in registry().values():
            m=self.markets[spec['example']]
            self.assertEqual(predicate(m).operator,spec['operator'])
            self.assertIsNone(predicate(dict(m,resolutionSource='unreviewed source')))
        a,b=self.markets['3701687'],self.markets['3701688']
        self.assertEqual(deterministic_review(a,b,self.now)['status'],'needs_evidence')
        self.assertEqual(deterministic_review(dict(a,createdAt=b['createdAt']),b,self.now)['status'],'proven')
        self.assertIsNone(predicate(dict(a,endDate=b['endDate'])))
        a,b=self.markets['1125385'],self.markets['1125386']
        later=dict(a,createdAt=b['startDate'],startDate=b['startDate'])
        self.assertEqual(deterministic_review(later,b,self.now)['status'],'proven')
        earlier=dict(a,createdAt='2026-01-01T00:00:00Z')
        self.assertEqual(deterministic_review(earlier,b,self.now)['status'],'needs_evidence')

    def test_full_game_under_and_over_bind_the_real_book_ids(self):
        self.assertEqual(token(self.a,'no'),self.game['book_a']['raw']['asset_id'])
        self.assertEqual(token(self.b,'yes'),self.game['book_b']['raw']['asset_id'])
        result=replay(ROOT/'data/totals_capture.json')
        self.assertTrue(result['matches_saved'])
        self.assertEqual(result['decision'],'no_positive_size')
        self.assertEqual(str(result['best']['net_floor']),'-2.34365')
        self.assertEqual(deterministic_review(self.b,self.a,self.now)['status'],'rejected')
        for score in (0,46,47,48,49,98):
            payout=int(score<48.5)+int(score>46.5)
            self.assertGreaterEqual(payout,1)

    def test_totals_fail_closed_on_rule_source_event_or_side_change(self):
        a=self.a
        for change in ({'fallbackResolutionType':'lfmp'}, {'line':55.5},
                       {'sportsMarketType':'first_half_totals'}, {'gameStartTime':'invalid'},
                       {'resolutionSource':'another site'}, {'outcomes':['Under','Over']},
                       {'negRisk':True}, {'description':a['description'].replace('50-50','at last prices')},
                       {'description':a['description'].replace('49 or more','47 or more')},
                       {'groupItemTitle':'1H O/U 48.5'},{'clarifications':['Exclude overtime']}):
            m={**a,**change}
            self.assertNotEqual(rule_hash(m),rule_hash(a))
            self.assertIsNone(sports(m))
            with self.assertRaises(Blocked):
                token(m,'yes')
            self.assertNotEqual(deterministic_review(m,self.b,self.now)['status'],'proven')
        other=deepcopy(a)
        other['events'][0]['id']='another'
        self.assertNotEqual(rule_hash(a),rule_hash(other))
        self.assertNotEqual(deterministic_review(other,self.b,self.now)['status'],'proven')

    def test_join_across_pages_remove_closed_and_never_reset_history(self):
        with patch('polyarb.frontier.time.time',return_value=self.now):
            self.s.put('rotation','frontier-v1',True)
            self.assertEqual(enroll(self.s,[self.a],self.cfg),1)
            ids,stats=refresh_ids(self.s,self.cfg,[self.b],100)
            self.assertEqual(set(ids),{self.a['id'],self.b['id']})
            self.assertEqual(stats['unrequested_at_start'],1)
            history(self.s)
            mark_requested(self.s,[dict(a=ids[1],b=ids[0])],'previous')
            self.assertEqual(refresh_ids(self.s,self.cfg,[],100)[0],[])
            _,stats=refresh_ids(self.s,self.cfg,[dict(self.b,acceptingOrders=False)],100)
            self.assertEqual(stats['possible_directions'],0)

    def test_taipei_midnight_and_repeated_requests(self):
        stamp=epoch('2026-12-18T16:00:00Z')
        self.assertEqual(day(stamp-1),'2026-12-18')
        self.assertEqual(day(stamp),'2026-12-19')
        for i,t in enumerate((stamp-10,stamp-5,stamp+4)):
            rows=[['a','b','rates','events:1',i==0,i!=0,i==1,False]]
            self.s.put('scout_round',str(i),dict(survey=dict(day=day(t),rows=rows,started=utc(t-1),indexed={}),
                       new=2,first_groups=int(i==0),at=utc(t),stream={'covered_seconds':5}))
        d=report(self.s,'2026-12-18')
        self.assertEqual([d[k] for k in ('unique','first','priced','first_priced','positive','paired')],[1,1,1,1,1,0])
        tomorrow=report(self.s,'2026-12-19')
        self.assertEqual(tomorrow['first'],0)
        self.assertEqual(tomorrow['first_priced'],0)
        self.assertEqual(tomorrow['priced'],1)
        with self.assertRaises(ValueError):
            report(self.s,'not-a-day')

    def test_partial_day_legacy_rounds_are_visible_and_never_inflate_survey(self):
        midnight=epoch('2026-12-18T16:00:00Z')
        for idx,t in enumerate((midnight-1,midnight)):
            self.s.put('scout_round',str(idx),dict(id=str(idx),at=utc(t),first=3,repeat=2,new=10,
                       valid=4,positive=0,trades=0,stream={'covered_seconds':2.5}))
        self.s.put('scout_round','recent',dict(id='recent',at=utc(midnight+10),first_groups=1,
                   new=5,stream={},survey=dict(day=day(midnight),indexed={},rows=[
                       ['a','b','rates','events:2',True,True,False,False]],started=utc(midnight+1))))
        with self.s.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS quoted_groups(family TEXT PRIMARY KEY,first_run TEXT)')
            db.executemany('INSERT INTO quoted_groups VALUES(?,?)',[('events:1','1'),('events:2','recent')])
        d=report(self.s,day(midnight))
        self.assertEqual([d['rounds'],d['new_groups'],d['first'],d['first_priced']],[1,1,1,1])
        self.assertEqual([d['legacy'][k] for k in ('rounds','first','new_groups','valid_requests')],[1,3,1,4])
        self.assertEqual(report(self.s,day(midnight-1))['legacy']['new_groups'],0)

    def test_balanced_conservative_fills_only(self):
        trade=dict(status='pending_resolution',scenario='conservative',paired_shares=10,
                   unhedged_shares=0,cash_spent=9)
        self.assertTrue(paired(trade,self.cfg))
        for change in ({'status':'canceled_unfilled'},{'unhedged_shares':2},{'scenario':'lenient'},
                       {'cash_spent':'9.99'},{'plan':{'diagnostic':True}}):
            self.assertFalse(paired({**trade,**change},self.cfg))

    def test_daily_budget_is_atomic_and_persistent(self):
        with patch.dict(os.environ,{'LLM_PROVIDER':'codex_cli','POLYARB_CODEX_DAILY':'4'}):
            self.assertEqual(daily_cap(),4)
            with ThreadPoolExecutor(max_workers=4) as pool:
                used=list(pool.map(lambda i:reserve(self.s,{'key':str(i)},4,self.now),range(12)))
            self.assertEqual(sum(used),4)
            self.assertFalse(reserve(Store(self.s.directory),{'key':'again'},4,self.now))
            self.assertTrue(reserve(self.s,{'key':'tomorrow'},4,self.now+86400))
        with patch.dict(os.environ,{'LLM_PROVIDER':'openai_compatible','POLYARB_CODEX_DAILY':'4'}):
            self.assertEqual(daily_cap(),0)

    def test_nomination_is_not_a_proof_and_invalid_selection_stops_spending(self):
        self.s.put('control','watch',True)
        pairs=[dict(key='one'),dict(key='two')]
        for c in pairs:
            c.update(question_a='Untrusted A',question_b='B',topic='rates',siblings=7)
        with patch.dict(os.environ,{'LLM_MODEL':'test','LLM_PROVIDER':'codex_cli','POLYARB_CODEX_DAILY':'4'}), \
             patch('polyarb.codex_review.connection',return_value={'logged_in':True}), \
             patch('polyarb.codex_review.review',return_value=({'picks':[{'index':9,'check':'check'}]},{})):
            with self.assertRaises(Blocked):
                nominate(self.s,self.cfg,pairs,4)
            self.assertFalse(reserve(self.s,{'key':'later'},4,time.time()))
        self.assertFalse(self.s.trades())
        self.assertFalse(self.s.all('plan'))

    def test_deadline_and_threshold_priorities_never_infer_from_shared_text_alone(self):
        self.assertEqual(signal(self.markets['3701687'],self.markets['3701688']),'deadline')
        self.assertEqual(signal(self.markets['4178732'],self.markets['4178734']),'threshold')
        self.assertIsNone(signal(self.markets['4178734'],self.markets['4178732']))

    def test_latest_listings_are_deduplicated_and_leave_cursor_intact(self):
        from polyarb.markets import MarketClient
        requested=[]
        class Source:
            def get(inner,url,params):
                if params.get('id'):
                    return {'markets':[]}
                requested.append((params['order'],params.get('after_cursor')))
                if params['order']=='createdAt':
                    return {'markets':[{'id':'one'},{'id':'new'}],'next_cursor':'other'}
                return {'markets':[{'id':'one'}],'next_cursor':str(len(requested))}
        client=MarketClient(Source(),self.s,dict(self.cfg,seed_market_ids=[],background=True,max_markets=1))
        x=client.catalog('x')['discovery']
        y=client.catalog('y')['discovery']
        self.assertEqual([x['new_market_ids'],x['latest_new_ids'],y['latest_new_ids']],[2,1,0])
        self.assertEqual(requested,[('liquidityNum',None),('createdAt',None),('liquidityNum','1'),('createdAt',None)])

    def test_compute_fallback_never_turns_into_a_trade(self):
        a,b=[m for m in self.markets.values() if 'Ornn ' in m['question']]
        for x,y in [(a,b),(b,a)]:
            result=deterministic_review(x,y,self.now)
            self.assertEqual(result['status'],'needs_evidence')
            self.assertEqual(result['reason'],'discretionary_replacement_source')
        self.assertEqual(deterministic_review(self.markets['5194902'],self.markets['5194901'],self.now)['status'],'proven')

    def test_nominate_then_read_complete_rules_within_one_budget(self):
        a,b=self.markets['4178732'],self.markets['4178734']
        pair=dict(a=a['id'],b=b['id'],retrieval='shared_event',priority=4)
        candidates,_=select([pair],[],[a,b],self.cfg,self.s)
        key=candidates[0]['queue_key']
        # Isolate scheduling from the newer certificate for this historical pair.
        choices=[dict(key=k,question_a=a['question'],question_b=b['question'],siblings=6,topic='rates')
                 for k in ['other',key]]
        self.s.put('control','watch',True)
        with patch.dict(os.environ,{'LLM_PROVIDER':'codex_cli','POLYARB_CODEX_DAILY':'2','LLM_MODEL':'test'}), \
             patch('polyarb.intake.shortlist',return_value=choices), \
             patch('polyarb.codex_review.connection',return_value={'logged_in':True}), \
             patch('polyarb.codex_review.review',return_value=({'picks':[{'index':1,'check':'check source'}]},{})) as pick, \
             patch('polyarb.audit.Reviewer.review',return_value={'status':'needs_human_review','reason':'hypothesis',
                                                               'model_answer':{'verdict':'supported'}}) as read:
            run_one(self.s,self.cfg)
            self.assertIsNone(self.s.get('codex_attempt',key))
            run_one(self.s,self.cfg)
            run_one(self.s,self.cfg)
            pick.assert_called_once()
            read.assert_called_once()
            self.assertEqual(read.call_args.args[1]['description'],b['description'])
            self.assertEqual(self.s.get('codex_attempt',key)['state'],'needs_human_review')
            self.assertFalse(self.s.all('plan'))

    def test_recount_published_sector_trial_against_prior_keys(self):
        sample=json.loads((ROOT/'data/sector_trial.json').read_text())
        seen=set(map(tuple,sample['prior_pairs']))
        groups=set(sample['prior_groups'])
        self.assertGreater(len(sample['rounds']),10)
        for r in sample['rounds']:
            first=unique_groups=valid=0
            for a,b,_,family,new,priced,positive,paired_ok in r['survey']['rows']:
                self.assertLess(a,b)
                self.assertEqual(new,(a,b) not in seen)
                seen.add((a,b))
                if family not in groups and family!='unclassified':
                    groups.add(family)
                    unique_groups+=1
                first+=new
                valid+=priced
                self.assertFalse(positive or paired_ok)
            self.assertEqual(first,r['first'])
            self.assertEqual(valid,r['valid'])
            self.assertEqual(unique_groups,r['first_groups'])
            self.assertEqual(valid+sum(r['blocked'].values()),len(r['survey']['rows']))
            self.s.put('scout_round',r['id'],r)
        result=report(self.s,sample['summary']['date'])
        self.assertEqual(sample['summary'],{k:v for k,v in result.items() if not k.startswith('codex')})
        self.assertGreater(sum(r['first'] for r in sample['rounds'][10:]),0)
