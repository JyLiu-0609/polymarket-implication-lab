"""Rule drift is a diagnostic on two identified snapshots, never quote admission."""
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from polyarb.demo import fixtures, DEMO_NOW
from polyarb.market_catalog import FILE,connection
from polyarb.rule_comparison import compare
from polyarb.util import Blocked, epoch, load_config, utc
from polyarb.workbench import sample
from test_workbench import TestClient


class RuleComparisonTests(TestCase):
    def setUp(self):
        self.db=self.enterContext(connection(Path(self.enterContext(TemporaryDirectory()))/FILE))
        self.markets=[dict(m,id=str(i),_fetched_at=utc(epoch(DEMO_NOW)-120),events=[dict(id='4',title='Test')],
                           groupItemTitle='A' if i==11 else 'B') for i,m in enumerate(fixtures()[-2:],11)]
        self.item=dict(markets=self.markets,candidate=dict(a='11',b='12'),as_of=utc(epoch(DEMO_NOW)-100))
        self.key='3'*64
        self.put(self.key)
        self.client=TestClient(*[dict(m,_fetched_at=DEMO_NOW) for m in self.markets],{})

    def put(self,key):
        self.db.execute('INSERT OR REPLACE INTO nominations VALUES(?,?,?,?,?)',
                        (key,'other','unreviewed',epoch(self.item['as_of']),json.dumps(self.item)))

    def read(self,a='11',b='12'):
        with patch('polyarb.certificates.utc',return_value=DEMO_NOW):
            return sample(a,b,Decimal(10),load_config(),self.client,clock=lambda:epoch(DEMO_NOW),rules_only=True)

    def test_unchanged_is_not_approval_and_does_not_touch_the_book(self):
        row=self.read()
        before=deepcopy(row)
        report=compare(self.db,row)
        self.assertEqual(report['state'],'matched')
        self.assertEqual(report['nomination'],self.key)
        self.assertEqual(report['study'],row['id'])
        self.assertEqual([leg['changed'] for leg in report['legs']],[[],[]])
        self.assertEqual(row,before)
        self.assertEqual(self.client.book_requests,0)
        self.assertNotIn('proven',report)

    def test_unhashed_context_and_version_are_both_compared(self):
        self.client.markets['11']['groupItemTitle']='Changed'
        self.client.markets['12']['description']='Completely different rule'
        report=compare(self.db,self.read(),self.key)
        self.assertEqual(report['state'],'changed')
        x,y=report['legs']
        self.assertIn('groupItemTitle',x['changed'])
        self.assertEqual(x['frozen_hash'],x['current_hash'])
        self.assertIn('description',y['changed'])
        self.assertNotEqual(y['frozen_hash'],y['current_hash'])

    def test_wrong_direction_missing_duplicate_and_too_late(self):
        row=self.read()
        self.assertEqual(compare(self.db,self.read('12','11'))['state'],'no_match')
        with self.assertRaises(Blocked):compare(self.db,self.read('12','11'),self.key)
        self.put('5'*64)
        self.assertEqual(compare(self.db,row)['state'],'ambiguous')
        self.assertEqual(compare(self.db,row,self.key)['state'],'matched')
        self.item['as_of']=utc(epoch(DEMO_NOW)+2)
        self.put(self.key)
        self.assertEqual(compare(self.db,row,self.key)['state'],'later_nomination')
        self.item['markets'].reverse()
        self.put(self.key)
        with self.assertRaises(Blocked):compare(self.db,row,self.key)

    def test_preexisting_clarification_missing_from_unchecked_catalog(self):
        note=dict(id='1',marketId='11',createdAt=utc(epoch(DEMO_NOW)-500),content='Correction')
        with patch.object(self.client,'get',side_effect=lambda url,q:[note] if q['market_id']=='11' else []):
            study=self.read()
        report=compare(self.db,study)
        self.assertEqual(report['state'],'clarification_gap')
        self.assertEqual(report['legs'][0]['earlier_notices'],1)
        self.assertFalse(report['legs'][0]['prior_check'])
        self.assertIsNone(report['challenge'])
        # A genuine rule difference must remain visible alongside the notice.
        self.item['markets'][0]['description']='Previously different'
        self.put(self.key)
        self.assertEqual(compare(self.db,study)['state'],'changed')

    def test_unconfirmed_times_and_snapshot_evidence_remain_unknown(self):
        row=self.read()
        row['markets']['11']['_fetched_at']=utc(epoch(DEMO_NOW)-150)
        self.assertEqual(compare(self.db,row)['state'],'unverified_time')
        self.item['review']={'developer_triage':{'evidence':[]}}
        self.put(self.key)
        with self.assertRaisesRegex(Blocked,'nomination_evidence_mismatch'):
            compare(self.db,self.read())
        del self.item['markets'][0]['_fetched_at']
        self.put(self.key)
        self.assertEqual(compare(self.db,self.read())['state'],'incomplete_frozen')

    def test_unknown_unverified_and_price_inputs_do_not_look_current(self):
        with patch.object(self.client,'refresh',side_effect=Blocked('failed')):
            self.assertEqual(compare(self.db,self.read())['state'],'missing_current')
        self.client.markets['11']['additionalContext']='New ruling'
        report=compare(self.db,self.read())
        self.assertEqual(report['state'],'changed')
        self.assertIn('additionalContext',report['legs'][0]['changed'])
        with self.assertRaises(Blocked):compare(self.db,dict(self.read(),rules_only=False))
        row=self.read()
        row['review']['status']='proven'
        with self.assertRaises(Blocked):compare(self.db,row)
        self.assertEqual(self.client.book_requests,0)
