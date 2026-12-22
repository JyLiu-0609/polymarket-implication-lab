import json
import tempfile
import unittest
from collections import Counter
from itertools import permutations
from unittest.mock import patch

from polyarb.audit import discover
from polyarb.discovery import catalog, init
from polyarb.logic import deterministic_review
from polyarb.markets import MarketClient, rule_hash
from polyarb.rotation import history, plan
from polyarb.routes import archived_film_ids
from polyarb.scopes import revalidate
from polyarb.store import Store
from polyarb.survey import topic
from polyarb.util import ROOT, Blocked, epoch, load_config


class FilmScores(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(tmp.name)
        self.cfg=dict(load_config(),background=True,cross_discovery=True,event_search=True,
                      seed_market_ids=[],event_tags=['movies'])
        self.now=epoch('2026-12-22T01:41:31Z')
        data=json.loads((ROOT/'data/movie_v1_cases.json').read_text())
        self.ms={m['id']:m for m in data['markets']}
        self.a,self.b=self.ms['7179124'],self.ms['7351303']
        init(self.store)
        with self.store.connect() as db:
            for mid,m in self.ms.items():
                db.execute('INSERT INTO discovery_seen VALUES(?,?)',(mid,rule_hash(m)))
                db.execute('INSERT INTO discovery_rules VALUES(?,?)',(rule_hash(m),json.dumps(m)))

    def test_four_films_twenty_directions_no_cross_film_proofs(self):
        counts=Counter()
        for a,b in permutations(self.ms.values(),2):
            result=deterministic_review(a,b,self.now)
            if a['events']!=b['events']:
                self.assertNotEqual(result['status'],'proven')
                continue
            x,y=(int(m['groupItemTitle'][:-1]) for m in (a,b))
            self.assertEqual(result['status'],'proven' if x>y else 'rejected')
            self.assertEqual(topic({'review':result}),'entertainment')
            if x>y:
                counts[result['measurement']['film_event']]+=1
                # If no score is published by the deadline, both resolve No.
                for score in [None,*range(101)]:
                    paid=int(score is None or score<x)+int(score is not None and score>=y)
                    self.assertGreaterEqual(paid,1)
            else:
                self.assertIn('pays 0',result['counterexample_attempt'])
        self.assertEqual(counts,{'1426897':10,'1426898':6,'1450555':3,'1450556':1})

    def test_point_in_time_allows_different_start_but_rejects_changes(self):
        a,b=self.a,self.b
        self.assertLess(epoch(a['createdAt']),epoch(b['createdAt']))
        proof=deterministic_review(a,b,self.now)
        self.assertEqual(proof['status'],'proven')
        revalidate(proof,a,b)
        for change in (dict(groupItemTitle='44+'),dict(events=[]),dict(events=[{'id':'1426898'}]),
                       dict(startDate=a['endDate']),dict(createdAt=a['endDate']),
                       dict(fallbackResolutionType='none'),dict(clobTokenIds='[]'),
                       dict(version='v2',positionIds=json.loads(a['clobTokenIds'])),
                       dict(description=a['description'].replace('All Critics','Top Critics')),
                       dict(description=a['description'].replace('January 1','January 2')),
                       dict(description=a['description'].replace('10:00 AM','10:00 PM')),
                       dict(clarifications=['New scoring policy'])):
            revised=dict(a,**change)
            self.assertNotEqual(deterministic_review(revised,b,self.now)['status'],'proven')
            if rule_hash(revised)==rule_hash(a):
                with self.assertRaisesRegex(Blocked,'film_event_or_score_changed'):
                    revalidate(proof,revised,b)

    def test_refresh_rotates_expires_and_ignores_quoted_or_changed_ids(self):
        def ids(hour,**opts):
            return archived_film_ids(self.store,self.cfg,set(),self.now+hour*3600,**opts)
        self.assertEqual(len(ids(0,limit=4)),4)
        first=set(ids(1,limit=4))
        self.assertEqual(len(first),4)
        self.assertFalse(ids(1.5))
        self.assertFalse(first.intersection(ids(2,limit=4)))
        self.assertFalse(archived_film_ids(self.store,dict(self.cfg,versions=['v2']),set(),self.now+10800))
        self.assertFalse(archived_film_ids(self.store,dict(self.cfg,min_liquidity='9000'),set(),self.now+14400))
        with self.store.connect() as db:
            db.execute("UPDATE discovery_seen SET rule_hash='new' WHERE id='7298997'")
        remaining=archived_film_ids(self.store,self.cfg,{'1426897'},self.now+18000)
        self.assertEqual({self.ms[mid]['events'][0]['id'] for mid in remaining},{'1426898','1450555'})
        self.assertFalse(ids(7*24))

    def test_empty_pool_recovers_only_ids_and_rechecks_canonical_responses(self):
        records=self.ms
        class Replay:
            def get(inner,url,params):
                if url.endswith('/events/keyset'):
                    return {'events':[]}
                return {'markets':[records[k] for k in params.get('id',[]) if k in records]}
        with patch('polyarb.discovery.time.time',return_value=self.now):
            result=catalog(MarketClient(Replay(),self.store,self.cfg),'offline')
        self.assertFalse(result['errors'])
        self.assertEqual(set(result['discovery']['event_search']['film_refresh_ids']),set(records))
        self.assertEqual(result['discovery']['new_market_ids'],0)
        ms=result['markets']
        def requests(items):
            chosen,_=discover(items,dict(self.cfg,discovery_queue_limit=0),self.store)
            byid={m['id']:m for m in items}
            valid=[c for c in chosen if deterministic_review(
                byid[c['a']],byid[c['b']],self.now)['status']=='proven']
            return plan(valid,[],byid,self.cfg,history(self.store),self.now)
        selected=requests(ms)
        self.assertEqual(len(selected),20)
        self.assertEqual(len({v['family'] for v in selected[:4]}),4)
        # Missing one two-level leg or changing its canonical rule removes that pair.
        self.assertEqual(len(requests([m for m in ms if m['id']!='7298997'])),19)
        changed=[dict(m,description='New rule') if m['id']=='7298997' else m for m in ms]
        self.assertEqual(len(requests(changed)),19)
        self.assertFalse(history(self.store))
        self.assertFalse(self.store.all('codex_attempt'))
        self.assertFalse(self.store.all('book'))
        self.assertFalse(self.store.trades())
