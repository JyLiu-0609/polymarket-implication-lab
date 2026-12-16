import json
import tempfile
import unittest
from collections import Counter

from polyarb.discovery import catalog, reviewed, select, watch_ids
from polyarb.logic import deterministic_review
from polyarb.markets import MarketClient, rule_hash
from polyarb.store import Store
from polyarb.util import ROOT, epoch, load_config


class ThresholdTests(unittest.TestCase):
    def setUp(self):
        self.cpi, self.lower, self.xrp, self.dollar, self.late = json.loads(
            (ROOT/'data/threshold_cases.json').read_text())['markets']
        self.now = epoch('2026-12-16T09:00:00Z')

    def check(self, a, b):
        return deterministic_review(a, b, self.now)

    def test_public_audit_matches_rules_and_attempt_counts(self):
        report = json.loads((ROOT/'data/discovery_checkin_20261216.json').read_text())
        opinion = report['pre_scan_model_advice']
        self.assertEqual((opinion['rule_hash_a'], opinion['rule_hash_b']),
                         (rule_hash(self.cpi), rule_hash(self.lower)))
        self.assertEqual(opinion['status'], 'needs_human_review')
        families = report['prior_queue_replay'].values()
        self.assertEqual(len({mid for f in families for mid in f['market_ids']}), 41)
        for f in families:
            n = len(f['market_ids'])
            self.assertEqual(f['proven'], n * (n - 1) // 2)
            self.assertEqual(f['rejected'], f['proven'])
        attempts = report['cross_market_attempts']
        self.assertEqual(Counter(row['first_block'] for row in attempts), report['cross_market_reasons'])
        self.assertEqual(len(attempts) + sum(report['same_condition_reasons'].values()),
                         report['scan']['quote_attempts'])

    def test_bls_strict_threshold_and_shared_cutoff(self):
        result = self.check(self.cpi, self.lower)
        self.assertEqual(result['status'], 'proven')
        self.assertEqual(result['measurement']['operator'], '>')
        self.assertIn('2027-01-31', result['measurement']['missing_december'])
        reverse = self.check(self.lower, self.cpi)
        self.assertEqual(reverse['status'], 'rejected')
        self.assertIn('maximum of 5', reverse['counterexample_attempt'])
        for changes in ({'description': self.cpi['description'].replace('January 31', 'January 30')},
                        {'description': self.cpi['description'].replace('greater than', 'at least')},
                        {'question': 'Will core inflation reach more than 5% in 2026?'},
                        {'resolutionSource': 'other'}, {'clarifications': ['use core CPI']},
                        {'version': 'v2'}, {'fallbackResolutionType': 'equal_split'},
                        {'outcomes': ['Yes', 'Maybe']}):
            self.assertEqual(self.check({**self.cpi, **changes}, self.lower)['status'], 'needs_review')

    def test_monthly_high_excludes_creation_relative_and_other_assets(self):
        result = self.check(self.xrp, self.dollar)
        self.assertEqual(result['status'], 'proven')
        self.assertEqual(result['measurement']['threshold_a'], '1.20')
        self.assertEqual(result['measurement']['operator'], '>=')
        self.assertEqual(self.check(self.dollar, self.xrp)['status'], 'rejected')
        for change in ({'endDate': '2028-01-01T05:00:00Z'}, {'createdAt': self.late['createdAt']},
                       {'createdAt': '2026-12-01T04:59:59Z'}, {'createdAt': '2026-12-01Tbad'},
                       {'description': self.late['description'].replace('BTC','XRP')},
                       {'description': self.xrp['description'].replace('High','Close')},
                       {'question': self.xrp['question'].replace('XRP','Bitcoin')},
                       {'additionalContext': 'Count only from launch.'}):
            self.assertEqual(self.check({**self.xrp, **change}, self.dollar)['status'], 'needs_review')
        self.assertEqual(self.check(self.cpi, self.dollar)['status'], 'needs_review')

    def test_expired_pool_refreshes_current_proof_and_drops_changed_versions(self):
        a,b = self.cpi,self.lower
        class API:
            def get(self,url,params):
                if 'id' in params:
                    self.ids = params['id']
                    return {'markets':[a,{**b,'additionalContext':'New exclusion.'}]}
                return {'markets':[]}
        cfg={**load_config(),'seed_market_ids':[]}
        with tempfile.TemporaryDirectory() as path:
            store=Store(path)
            pair={'a':a['id'],'b':b['id'],'retrieval':'same_rule_text','priority':1}
            chosen,_=select([pair],[],[a,b],cfg,store)
            c=chosen[0]
            reviewed(store,c,self.check(a,b))
            with store.connect() as db:
                for leg in ('a','b'):
                    db.execute('INSERT INTO discovery_seen VALUES(?,?)',(c[leg],c['rule_hash_'+leg]))
            self.assertFalse(watch_ids(store,[],epoch('2027-02-01T00:00:00Z')))
            self.assertFalse(watch_ids(store,[str(i) for i in range(99)],self.now))
            api=API()
            from unittest.mock import patch
            with patch('polyarb.discovery.time.time',return_value=self.now):
                result=catalog(MarketClient(api,store,cfg),'refresh')
            self.assertEqual(set(api.ids),{a['id'],b['id']})
            self.assertEqual(result['discovery']['new_market_ids'],0)
            self.assertEqual(result['discovery']['watch_ids_refreshed'],2)
            self.assertEqual(result['discovery']['changed_rule_ids'],1)
            self.assertEqual(watch_ids(store,[],self.now),[])
            chosen,_=select([pair],[],result['markets'],cfg,store)
            self.assertFalse(chosen[0].get('watchlist_recheck'))
            self.assertNotEqual(chosen[0]['queue_key'],c['queue_key'])
