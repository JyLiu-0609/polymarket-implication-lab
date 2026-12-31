"""The exact selected deadline rules must survive refresh and archival rotation."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from polyarb.demo import DEMO_NOW
from polyarb.market_catalog import connection,save
from polyarb.rule_comparison import compare
from polyarb.util import Blocked,epoch,load_config,utc
from polyarb.workbench import History,sample,verify_history_row
from test_market_catalog import market
from test_workbench import TestClient


class Handoff(TestCase):
    def setUp(self):
        d=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(connection(d/'catalog'))
        self.history=History(d/'workbench')
        self.cfg=load_config()
        self.pair=[]
        for mid,label,end,created in [(100,'January 31, 2027','2027-02-01T04:59:00Z',-30),
                                       (101,'June 30, 2027','2027-07-01T03:59:00Z',-31)]:
            m=market(mid,f'Event by {label}?')
            m.update(groupItemTitle=label,description='X between market creation and the specified date, 11:59 PM ET.',
                     endDate=end,createdAt=utc(DEMO_NOW+created),events=[{'id':'200','title':'X'}],
                     fallbackResolutionType='equal_split',resolutionMechanism='oracle',conditionId='c'+str(mid),
                     _fetched_at=utc(DEMO_NOW-5),_source='fixture')
            self.pair.append(m)
        self.store(self.pair)
        self.client=TestClient(*[dict(m,_fetched_at=utc(DEMO_NOW)) for m in self.pair],{})
        self.client.metadata_reads=[dict(stage=stage,market_ids=[mid],state='ok',started_at=utc(DEMO_NOW),
                                         elapsed_seconds=0,attempt=1)
                                    for mid in ('100','101') for stage in ('market_rules','clarifications')]

    def store(self,ms):
        save(self.db,ms,self.cfg,DEMO_NOW-5,DEMO_NOW-5,'fixture')

    def study(self):
        with patch('polyarb.certificates.utc',return_value=utc(DEMO_NOW)):
            return sample('100','101',Decimal(10),self.cfg,self.client,clock=lambda:DEMO_NOW,rules_only=True)

    def selection(self):
        from polyarb.deadline_windows import scan,freeze
        ref=scan(self.db)['rows'][0]['pin']
        return freeze(self.db,'100','101',ref,DEMO_NOW)

    def selected(self):
        ref=self.selection()
        return dict(self.study(),deadline_context=ref)

    def test_without_nomination_then_reopen_on_an_empty_catalog(self):
        from polyarb.deadline_windows import scan
        self.assertEqual(compare(self.db,self.study())['state'],'no_match')
        self.assertFalse(scan(self.db)['rows'][0]['nominations'])
        saved=self.selected()
        self.history.save(saved)
        self.db.execute('DELETE FROM markets')
        row=self.history.read(saved['id'])
        result=compare(None,row)
        self.assertEqual(result['state'],'matched')
        self.assertEqual(result['deadline']['pin'],saved['deadline_context']['pin'])
        self.assertEqual(result['deadline']['state'],'nested_time_only')
        self.assertEqual(result['deadline']['scope'],'per_market')
        self.assertEqual(result['pair'],['100','101'])
        self.assertEqual([leg['changed'] for leg in result['legs']],[[],[]])
        self.assertEqual(self.client.book_requests,0)
        self.assertFalse(result['deadline']['admission'])

    def test_edited_inputs_and_stale_catalog_fail_before_network(self):
        from polyarb.deadline_windows import freeze
        pin=self.selection()['pin']
        for a,b in [('101','100'),('100','100')]:
            with self.assertRaises(Blocked):freeze(self.db,a,b,pin,DEMO_NOW)
        for key,edit in [('description','new'),('_fetched_at',utc(DEMO_NOW-4)),
                         ('voidPolicy','cancel'),('groupItemTitle','June 30, 2027'),
                         ('_source','different'),('conditionId','c101')]:
            with self.subTest(key=key):
                self.store([dict(self.pair[0],**{key:edit})])
                with self.assertRaises(Blocked):freeze(self.db,'100','101',pin,DEMO_NOW)
        self.store(self.pair)
        with self.assertRaises(Blocked):freeze(self.db,'100','101',pin,DEMO_NOW-6)
        self.db.execute("UPDATE markets SET status='excluded'")
        with self.assertRaises(Blocked):freeze(self.db,'100','101',pin,DEMO_NOW)

    def test_mismatched_scope_or_tampered_frozen_copy_may_not_claim_matching(self):
        valid=self.selected()
        for change in ('pin','source','leg','scope','late','decision'):
            row=deepcopy(valid)
            ref=row['deadline_context']
            if change=='pin':ref['pin']='a'*64
            if change=='source':ref['markets'][0]['_source']='other'
            if change=='leg':ref['markets'].reverse()
            if change=='scope':row['metadata_reads'][0]['market_ids']=['101']
            if change=='late':row['metadata_reads'][1]['started_at']=utc(DEMO_NOW+5)
            if change=='decision':row['records']=[{}]
            with self.subTest(change=change),self.assertRaises(Blocked):verify_history_row(row)
        with self.assertRaises(Blocked):compare(self.db,valid,'0'*64)

    def test_current_drift_is_measured_against_original_only(self):
        self.client.markets['100']['fallbackResolutionType']='none'
        row=self.selected()
        result=compare(self.db,row)
        self.assertEqual(result['state'],'changed')
        self.assertEqual(result['legs'][0]['changed'],['fallbackResolutionType'])
        self.assertEqual(row['deadline_context']['markets'][0]['fallbackResolutionType'],'equal_split')

    def test_metadata_error_preserved_without_an_invented_match(self):
        with patch.object(self.client,'refresh',side_effect=Blocked('unavailable')):
            row=self.selected()
        report=compare(None,row)
        self.assertEqual(report['state'],'missing_current')
        self.assertNotIn('legs',report)
        self.assertEqual(report['deadline']['state'],'nested_time_only')
        self.assertEqual(self.client.book_requests,0)

    def test_office_exception_notes_require_the_exact_selection_and_direction(self):
        from polyarb import deadline_windows as module
        ref=self.selection()
        self.assertIsNone(module.office(ref['markets']))
        with patch.object(module,'OFFICE',{ref['pin']:'acting_excluded'}):
            note=module.office(ref['markets'])
            self.assertEqual(note['exception'],'acting_excluded')
            self.assertGreater(epoch(note['after_a']),epoch(self.pair[0]['endDate']))
            self.assertLess(epoch(note['after_a']),epoch(self.pair[1]['endDate']))
            self.assertEqual(note['reverse_payout'],0)
            self.assertIsNone(module.office(ref['markets'][::-1]))
            ref['markets'][0]['description']='Changed'
            self.assertIsNone(module.office(ref['markets']))

    def test_material_clarification_is_never_an_empty_match(self):
        note=dict(id='7',marketId='100',createdAt=utc(DEMO_NOW-60),content='New exclusion')
        with patch.object(self.client,'get',side_effect=lambda url,q:[note] if q['market_id']=='100' else []):
            row=self.selected()
        result=compare(None,row)
        self.assertEqual(result['state'],'clarification_gap')
        self.assertEqual(result['legs'][0]['earlier_notices'],1)
        self.assertEqual(result['deadline']['scope'],'needs_review')
        self.assertFalse(result['deadline']['admission'])

    def test_batched_success_with_earlier_failed_read(self):
        def refresh(ids):
            return {mid:self.client.markets[mid] for mid in ids}
        self.client.refresh_markets=refresh
        self.client.metadata_reads=[
            dict(stage=stage,market_ids=['100','101'],state=state,started_at=utc(DEMO_NOW),
                 elapsed_seconds=0,attempt=attempt)
            for stage,state,attempt in [('market_rules','timeout',1),('market_rules','ok',2),
                                        ('clarifications','ok',1)]]
        row=self.selected()
        report=compare(None,row)
        self.assertEqual((report['deadline']['scope'],report['state']),('batch','matched'))
        row['metadata_reads'][2]['market_ids']=['101']
        with self.assertRaises(Blocked):
            compare(None,row)

    def test_context_does_not_authorize_a_quote_or_reassign_an_ordinary_study(self):
        valid=self.selected()
        ordinary=self.study()
        self.assertNotIn('deadline',compare(self.db,ordinary))
        valid['rules_only']=False
        with self.assertRaises(Blocked):verify_history_row(valid)
