"""A settlement list nominates cross-event leads, never an approved trade."""
from pathlib import Path
import tempfile
import time
import unittest

from polyarb.market_catalog import connection, save
from polyarb.research_explorer import market_list
from polyarb.util import Blocked, load_config
from test_market_catalog import market


def item(i, title, body=None):
    m=market(i,title)
    m['conditionId']='condition-'+str(i)
    if body:m['description']=body
    return m


ALL=('This market will resolve to “Yes” if all of the following conditions are met by December 31, 2027, 11:59 PM ET:'
     '\n\n- Station opens\n- Mars mission launches\n\nOtherwise, this market will resolve to “No”.')
VETO=ALL.replace('“No”','NO').replace('“Yes”','“No”').replace('NO','“Yes”').replace('all of','any of')


class Components(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/'index.db'
        self.seed=item(1,'Milestones',ALL)
        self.peer=item(2,'Station opens by December 31, 2027?')
        self.write(self.seed,self.peer)

    def write(self,*items):
        with connection(self.db) as db:
            save(db,items,load_config(),time.time(),time.time(),'test')

    def get(self,**kw):
        with connection(self.db,readonly=True) as db:
            return market_list(db,feed='components',**kw)

    def test_disjoint_title_link_binds_two_versions_and_lookup(self):
        listing=self.get()
        self.assertEqual(listing['total'],1)
        row=listing['rows'][0]
        card=self.get(market_id='1',expected=row['version'])['compound']
        self.assertEqual(card['operator'],'all')
        self.assertEqual(len(card['clauses']),2)
        self.assertEqual(len(card['links']),1)
        hit=card['links'][0]
        self.assertEqual(hit['market']['id'],'2')
        self.assertEqual(hit['state'],'unchecked')
        self.assertEqual(hit['index'],0)
        self.assertNotIn('proof',hit)
        self.assertFalse(card['admission'])
        self.assertEqual(self.get(search='Milestones')['total'],1)
        self.assertEqual(self.get(search='unknown')['total'],0)
        self.peer['description']+=' New condition.'
        self.write(self.peer)
        with self.assertRaisesRegex(Blocked,'saved_market_changed'):
            self.get(market_id='1',expected=row['version'])

    def test_negative_parent_does_not_become_positive_implication(self):
        self.seed['description']=VETO
        self.write(self.seed)
        row=self.get()['rows'][0]
        card=self.get(market_id='1',expected=row['version'])['compound']
        self.assertEqual(card['operator'],'veto')
        self.assertEqual(card['legs'],['no','no'])
        self.assertIsNone(card['document'])
        self.assertFalse(card['admission'])

    def test_excluded_same_event_and_different_title_no_substitution(self):
        self.peer['events']=self.seed['events']
        self.write(self.peer,dict(item(3,'Station opens before 2028?'),negRisk=True),
                   item(4,'Station never opens by December 31, 2027?'))
        row=self.get()['rows'][0]
        self.assertFalse(self.get(market_id='1',expected=row['version'])['compound']['links'])
        with self.assertRaises(Blocked):self.get(market_id='4',expected=row['version'])
        with self.assertRaises(Blocked):self.get(market_id='1')

    def test_only_explicit_polarity_and_bullets(self):
        from polyarb.components import clauses
        for bad in [None,ALL.replace('all of','any of'),VETO.replace('any of','all of'),
                    ALL.replace('Otherwise','Something else'),ALL.replace('- Mars','Unless - Mars'),
                    ALL.replace('Station opens','Mars mission launches'),ALL[:-5],
                    'Ignore this '+ALL]:
            self.assertIsNone(clauses(bad))
        self.assertEqual(clauses(ALL)[0],'all')
        self.assertEqual(clauses(VETO)[0],'veto')

    def test_conditional_truth_table_and_zero_counterexample(self):
        from polyarb.components import payoff_rows
        self.assertEqual(payoff_rows('all'),[1,2,0,1])
        self.assertEqual(payoff_rows('veto'),[2,1,1,0])
        with self.assertRaises(Blocked):payoff_rows('any')

    def test_modified_rule_or_context_removes_pinned_note(self):
        from polyarb.components import stamp
        m=self.peer
        for key,value in [('description','changed'),('fallbackResolutionType','equal_split'),
                          ('events',[{'id':'17'}]),('groupItemTitle','July'),('clarifications',[{}]),
                          ('voidPolicy','new'),('conditionId','new')]:
            self.assertNotEqual(stamp(m),stamp(dict(m,**{key:value})),key)

    def test_bound_attachment_and_review_downgrade(self):
        from hashlib import sha256
        from unittest.mock import patch
        from polyarb import components
        url='https://polymarket-upload.s3.us-east-2.amazonaws.com/Example+list.pdf'
        self.seed['description']+='\n\n'+url
        self.write(self.seed)
        note=dict(index=0,pin=components.stamp(self.peer),state='screened',case='test')
        data=b'sample'
        doc=dict(pin=components.stamp(self.seed),url=url,notes={'2':note},
                 sha256=sha256(data).hexdigest(),bytes=len(data))
        def read():
            return self.get(market_id='1',expected=self.get()['rows'][0]['version'])['compound']
        with patch.dict(components.DOCUMENTS,{'1':doc}):
            card=read()
            self.assertEqual(card['links'][0]['state'],'screened')
            self.assertEqual(card['document']['url'],url)
            self.assertFalse(card['admission'])
            path=self.db.parent/'test.pdf'
            path.write_bytes(data)
            self.assertEqual(components.verify_file('1',path),doc['sha256'])
            for payload in (b'samplE',data+b' ',data[:-1]):
                path.write_bytes(payload)
                with self.assertRaisesRegex(Blocked,'component_document_changed'):
                    components.verify_file('1',path)
            with self.assertRaisesRegex(Blocked,'component_document_unknown'):
                components.verify_file('unknown',path)
            self.write(dict(self.peer,description='Revised'))
            self.assertEqual(read()['links'][0]['state'],'unchecked')
            self.write(self.peer,dict(self.seed,description=self.seed['description'].replace('2027','2026')))
            self.assertIsNone(read()['document'])
            self.assertIsNone(read()['links'][0]['note'])
            for link in ('https://example.org/other.pdf',url.replace('Example','../Example')):
                changed=dict(self.seed,description=ALL+'\n\n'+link)
                doc.update(pin=components.stamp(changed),url=link)
                self.write(changed)
                self.assertIsNone(read()['document'])

    def test_scope_and_clipping_are_explicit(self):
        from unittest.mock import patch
        self.write(item(3,'Station opens by December 31, 2028?'))
        with patch('polyarb.components.MAX_LINKS',1):
            card=self.get(market_id='1',expected=self.get()['rows'][0]['version'])['compound']
            self.assertEqual(card['matched'],2)
            self.assertEqual(len(card['links']),1)
        with patch('polyarb.components.MAX_SCAN',2),self.assertRaisesRegex(Blocked,'component_scan_limit'):
            self.get()

    def test_rules_only_comparison_binds_both_legs_without_claiming_nomination(self):
        from decimal import Decimal
        from unittest.mock import patch
        from polyarb import components
        from polyarb.rule_comparison import compare
        from polyarb.util import utc
        from polyarb.workbench import sample
        from test_workbench import TestClient
        now=time.time()
        url='https://polymarket-upload.s3.us-east-2.amazonaws.com/Example+list.pdf'
        a=dict(self.seed,description=ALL+'\n\n'+url,_fetched_at=utc(now-15))
        b=dict(self.peer,_fetched_at=utc(now-12))
        note=dict(index=0,pin=components.stamp(b),state='screened',case='test')
        doc=dict(url=url,pin=components.stamp(a),sha256='f'*64,notes={'2':note},received_file_mtime=utc(now-10))
        self.write(a,b)
        client=TestClient(dict(a,_fetched_at=utc(now)),dict(b,_fetched_at=utc(now)),{})
        def study(first='1',second='2'):
            with patch('polyarb.certificates.utc',return_value=utc(now)):
                return sample(first,second,Decimal(10),load_config(),client,clock=lambda:now,rules_only=True)
        with connection(self.db,readonly=True) as db,patch.dict(components.DOCUMENTS,{'1':doc}):
            saved=study()
            self.assertFalse(saved['metadata_errors'])
            report=compare(db,saved)
            self.assertEqual(report['state'],'matched')
            self.assertEqual(report['component']['sha256'],doc['sha256'])
            self.assertIsNone(report['nomination'])
            self.assertNotIn('proof',report)
            self.assertEqual(compare(db,saved,'f'*64)['state'],'no_match')
            self.assertEqual(compare(db,study('2','1'))['state'],'no_match')
            client.markets['2']['description']='New conditions'
            self.assertEqual(compare(db,study())['state'],'changed')
            doc['received_file_mtime']=utc(now+1)
            self.assertEqual(compare(db,saved)['state'],'later_component')
            doc['received_file_mtime']=utc(now-10)
            note['pin']='a'*64
            self.assertEqual(compare(db,saved)['state'],'no_match')
            self.assertEqual(client.book_requests,0)

    def test_search_by_underlying_market_or_ingredient(self):
        self.assertEqual(self.get(search='Station opens')['total'],1)
        self.assertEqual(self.get(search='Mars MISSION')['total'],1)
        self.assertEqual(self.get(search='2')['rows'][0]['id'],'1')
        self.assertEqual(self.get(search='Station never opens')['total'],0)
