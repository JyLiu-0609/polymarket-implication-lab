from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from polyarb.demo import DEMO_NOW
from polyarb.http import HttpStatusError
from polyarb.markets import CLOB, GAMMA
from polyarb.workbench import public_client, sample
import test_workbench


class WorkbenchMetadataRecovery(TestCase):
    def setUp(self):
        fixture=test_workbench.WorkbenchTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.f=fixture
        self.calls=[]
        self.fail_market_once=False
        self.fail_clarifications=False
        self.omit_leg=False
        self.public=public_client(fixture.cfg)
        self.enterContext(patch('polyarb.markets.time',SimpleNamespace(time=lambda:fixture.now)))
        self.enterContext(patch('polyarb.markets.utc',return_value=DEMO_NOW))
        self.enterContext(patch('polyarb.certificates.utc',return_value=DEMO_NOW))
        self.enterContext(patch('polyarb.http.Http._request',autospec=True,side_effect=self.fake_request))

    def fake_request(self, client, url, data, headers):
        parsed=urlsplit(url)
        qs=parse_qs(parsed.query)
        self.calls.append((url.split('?')[0],qs,client.cfg['request_timeout_seconds']))
        if parsed.path=='/markets/keyset':
            if self.fail_market_once:
                self.fail_market_once=False
                raise URLError(TimeoutError('synthetic transport timeout'))
            items=[m for m in (self.f.a,self.f.b) if m['id'] in qs['id']]
            if self.omit_leg:
                items=items[:1]
            return {'markets':deepcopy(items),'next_cursor':'example-unused-cursor'},200
        if parsed.path=='/market-clarifications':
            if self.fail_clarifications:
                raise URLError(TimeoutError('synthetic transport timeout'))
            return [],200
        if parsed.path=='/books':
            return [r['raw'] for r in self.f.books.values()],200
        raise AssertionError(parsed.path)

    def run_sample(self):
        return sample('100','101',Decimal(20),self.f.cfg,self.public,clock=lambda:self.f.now)

    def test_metadata_uses_one_batch_then_independent_clarification_reads(self):
        row=self.run_sample()
        self.assertEqual(row['status'],'positive_conditional_quote')
        markets=[p for endpoint,p,_ in self.calls if endpoint==GAMMA+'/markets/keyset']
        self.assertEqual([sorted(q['id']) for q in markets],[['100','101']])
        self.assertEqual(sorted(r['state'] for r in row['metadata_reads']),['ok']*3)
        self.assertEqual([x[0] for x in self.calls].count(CLOB+'/books'),1)

    def test_transient_batch_failure_can_use_one_short_retry(self):
        self.fail_market_once=True
        row=self.run_sample()
        self.assertEqual(row['status'],'positive_conditional_quote')
        market=[x for x in self.calls if x[0]==GAMMA+'/markets/keyset']
        self.assertEqual([x[2] for x in market],[4,2])
        failures=[x for x in row['metadata_reads'] if x['state']!='ok']
        self.assertEqual([(x['state'],x['attempt']) for x in failures],[('timeout',1)])
        self.assertEqual(sum(x['attempt']==2 for x in row['metadata_reads']),1)

    def test_failed_parallel_clarifications_share_one_recovery_slot(self):
        self.fail_clarifications=True
        row=self.run_sample()
        self.assertEqual(row['reason'],'market_metadata_unavailable')
        self.assertEqual(sum(x['attempt']==2 for x in row['metadata_reads']),1)
        self.assertEqual([x[0] for x in self.calls].count(GAMMA+'/market-clarifications'),3)
        self.assertNotIn(CLOB+'/books',[x[0] for x in self.calls])

    def test_missing_batched_leg_remains_evidence_failure_without_quoting(self):
        self.omit_leg=True
        row=self.run_sample()
        self.assertEqual(row['reason'],'market_metadata_unavailable')
        self.assertEqual(list(row['metadata_errors'].values()),['market_refresh_missing']*2)
        self.assertEqual([x[0] for x in self.calls],[GAMMA+'/markets/keyset'])

    def test_http_rate_limit_is_not_retried(self):
        self.enterContext(patch('polyarb.http.Http._request',side_effect=HttpStatusError(429)))
        row=self.run_sample()
        self.assertEqual(row['reason'],'market_metadata_unavailable')
        self.assertEqual([(x['attempt'],x['state']) for x in row['metadata_reads']],[(1,'http_429')])

    def test_stop_after_initial_metadata_failure_prevents_recovery(self):
        self.fail_market_once=True
        self.public.http.stopped=lambda:True
        result=self.run_sample()
        self.assertEqual(result['reason'],'market_metadata_unavailable')
        self.assertEqual([r['attempt'] for r in result['metadata_reads']],[1])
        self.assertEqual([r[0] for r in self.calls],[GAMMA+'/markets/keyset'])
