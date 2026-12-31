"""Synthetic terms test the candidate builder without publishing any archived book."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import zlib

from polyarb.market_catalog import connection
from polyarb.util import Blocked, epoch

PERIOD = 'January 2027'
TEXT = 'Example <issuer> on <period> closes strictly above target per <feed>.'
SOURCE = 'https://pythdata.app/explore/Equity.US.SPCX%2FUSD'


def market(mid,price,event='99'):
    name = 'SpaceX (SPCX)'
    text = TEXT.replace('<issuer>',name).replace('<period>',PERIOD).replace('<feed>',SOURCE)
    title = f'Will {name} close above ___ end of January?'
    end='2027-01-29T21:00:00Z'
    return dict(id=str(mid),conditionId=f'c{mid}',version='v2',active=True,closed=False,
                acceptingOrders=True,tradingEligible=True,negRisk=False,archived=False,
                question=title.replace('___','$'+price),groupItemTitle='$'+price,
                description=text,resolutionSource=SOURCE,events=[dict(id=event,title=title,
                description=text,resolutionSource=SOURCE,endDate=end,negRisk=False)],
                startDate='2026-12-24T00:00:00Z',createdAt='2026-12-23T18:00:00Z',
                _fetched_at='2026-12-29T18:00:00Z',endDate=end,
                fallbackResolutionType='equal_split',resolutionMechanism='oracle',
                outcomes=['Yes','No'],positionIds=[str(mid*2),str(mid*2+1)])


class EquityResearch(TestCase):
    def setUp(self):
        import polyarb.equity_research as target
        self.query=target.explore
        self.db=self.enterContext(connection(Path(self.enterContext(TemporaryDirectory()))/'index'))
        self.high=market(22,'170')
        self.low=market(21,'160')

    def synthetic(self):
        # Only this artificial text substitutes a documented test fingerprint.
        self.enterContext(patch.dict('polyarb.equity_research.BODIES',
                            {'month':sha256(TEXT.encode()).hexdigest()}))

    def put(self,*rows,status='eligible'):
        for m in rows:
            self.db.execute("INSERT OR REPLACE INTO markets VALUES(?,?,?,?,?,?,?,?,?)",
                (m['id'],m['question'],'[]','unknown',status,'collector_pool',
                 epoch(m['_fetched_at']),1,zlib.compress(json.dumps(m).encode())))

    def test_known_answer_for_one_close_and_the_reverse_counterexample(self):
        self.synthetic()
        self.put(self.low,self.high)
        listing=self.query(self.db)
        self.assertEqual(listing['total'],1)
        row=listing['rows'][0]
        self.assertEqual(row['status'],'unreviewed')
        self.assertEqual(listing['study']['old_unknown'],2)
        hit=self.query(self.db,key=row['id'])
        self.assertEqual([hit[k]['id'] for k in 'ab'],['22','21'])
        self.assertEqual(hit['analysis']['at_high'],dict(forward=2,reverse=0))
        self.assertEqual(hit['analysis']['at_low'],dict(forward=1,reverse=1))
        self.assertIsNone(hit['analysis']['priceable'])
        self.assertFalse(hit['analysis']['admission'])
        self.assertIsNone(hit['analysis']['collector_pair'])
        self.assertIsNone(hit['last_request'])

    def test_equal_text_alone_cannot_pass(self):
        self.put(self.low,self.high)
        self.assertEqual(self.query(self.db)['total'],0)
        self.synthetic()
        for field,value in [('additionalContext','amendment'),('clarifications',[{}]),
                            ('_inline_context',{'x':1}),('negRisk',True),('version','v1'),
                            ('groupItemTitle','$180'),('missingDataPolicy','other'),
                            ('fallbackResolutionType','none'),('resolutionMechanism','other'),
                            ('active',False),('conditionId','c21'),('positionIds',['42','45']),
                            ('resolutionSource',SOURCE.replace('SPCX','MSFT')),
                            ('endDate','2027-02-01T21:00:00Z'),('description',self.high['description']+'!')]:
            with self.subTest(field=field):
                self.put(dict(self.high,**{field:value}))
                self.assertEqual(self.query(self.db)['total'],0)

    def test_cross_event_and_observation_mismatch_are_not_paired(self):
        self.synthetic()
        self.put(self.low)
        for k,v in [('id','88'),('description','adjusted terms'),('title','other'),
                    ('endDate','2027-01-30T21:00:00Z'),('negRisk',True)]:
            m=deepcopy(self.high)
            m['events'][0][k]=v
            self.put(m)
            self.assertEqual(self.query(self.db)['total'],0)
        self.put(dict(self.high,question=self.high['question'].replace('January','March')))
        self.assertEqual(self.query(self.db)['total'],0)

    def test_one_per_symbol_per_date_ignores_excluded_and_merges_no_rules(self):
        self.synthetic()
        self.put(self.low,self.high,market(23,'171'),market(24,'172'))
        self.put(market(25,'174','123'),market(26,'175','123'))
        self.put(market(27,'170.01'),status='below_liquidity_filter')
        result=self.query(self.db)
        self.assertEqual(result['total'],1)
        self.assertEqual(result['study']['events'],2)
        self.assertEqual(result['study']['eligible'],6)
        self.assertEqual(result['study']['exclusions']['below_liquidity_filter'],1)
        self.assertEqual(self.query(self.db,search='spcx')['total'],1)
        self.assertEqual(self.query(self.db,search='NVDA')['total'],0)
        self.assertEqual(self.query(self.db,status='proven')['total'],0)
        self.assertEqual(self.query(self.db,page=1)['rows'],[])
        self.assertEqual(self.query(self.db,category='equity')['total'],1)

    def test_changed_or_removed_evidence_cannot_reopen_prior_row(self):
        self.synthetic()
        self.put(self.low,self.high)
        key=self.query(self.db)['rows'][0]['id']
        self.put(dict(self.high,_fetched_at='2026-12-30T18:00:00Z'))
        with self.assertRaises(Blocked):
            self.query(self.db,key=key)
        self.put(self.high,status='below_liquidity_filter')
        with self.assertRaises(Blocked):
            self.query(self.db,key=key)

    def test_ambiguous_thresholds_and_corrupt_metadata_do_not_get_silently_priced(self):
        self.synthetic()
        self.put(self.high,self.low,market(23,'170.00'))
        self.assertEqual(self.query(self.db)['total'],0)
        self.db.execute("UPDATE markets SET body=? WHERE id='21'",(b'missing',))
        with self.assertRaises(Blocked):
            self.query(self.db)

    def test_separate_catalog_requires_local_observer_and_no_collector_overlap(self):
        from polyarb.web import catalog_path
        from polyarb.market_catalog import FILE
        base=Path(self.enterContext(TemporaryDirectory())).resolve()
        storage,collector,catalog=[base/t for t in ('preview','collector','index')]
        for path in (storage,collector,catalog):
            path.mkdir()
        self.assertEqual(catalog_path(storage,None,None),storage/FILE)
        with self.assertRaises(Blocked):
            catalog_path(storage,collector,catalog)
        (catalog/FILE).touch()
        self.assertEqual(catalog_path(storage,collector,catalog),catalog/FILE)
        with self.assertRaises(Blocked):
            catalog_path(storage,None,catalog)
        (collector/FILE).touch()
        with self.assertRaises(Blocked):
            catalog_path(storage,collector,collector)
        (storage/FILE).symlink_to(catalog/FILE)
        with self.assertRaises(Blocked):
            catalog_path(storage,collector,storage)

    def test_reference_lookups_match_prior_event_not_invented_quote(self):
        self.synthetic()
        self.put(self.high,self.low)
        self.db.execute("INSERT INTO nominations VALUES(?,?,?,?,?)",
                        ('old','unknown','unreviewed',1,json.dumps(dict(markets=[market(36,'180')]))))
        self.db.execute("CREATE TABLE quoted_pairs(lo,hi)")
        first=self.query(self.db)
        self.assertEqual(first['study']['archived_events'],1)
        row=first['rows'][0]
        self.assertTrue(row['event_seen'])
        self.assertFalse(self.query(self.db,key=row['id'],observer=self.db)['analysis']['collector_pair'])
        self.db.execute("INSERT INTO quoted_pairs VALUES('21','22')")
        hit=self.query(self.db,key=row['id'],observer=self.db)
        self.assertTrue(hit['analysis']['collector_pair'])
        self.assertIsNone(hit['analysis']['priceable'])
        self.assertFalse(hit['analysis']['admission'])

    def test_malformed_event_or_identity_does_not_take_down_other_groups(self):
        self.synthetic()
        self.put(self.low,self.high)
        for field,value in [('events',{'id':'88'}),('events',1),('conditionId',['c25']),
                            ('positionIds',[True,99])]:
            with self.subTest(field=field):
                self.put(dict(market(25,'165','123'),**{field:value}),market(26,'175','123'))
                view=self.query(self.db)
                self.assertEqual(view['total'],1)
                self.assertEqual(view['study']['exclusions'].get('incomplete'),1)

    def test_matching_changed_clauses_on_both_markets_and_event_still_fail(self):
        self.synthetic()
        for m in (self.low,self.high):
            m['description']=m['description'].replace('strictly above','at or above')
            m['events'][0]['description']=m['description']
        self.put(self.low,self.high)
        view=self.query(self.db)
        self.assertEqual(view['total'],0)
        self.assertEqual(view['study']['exclusions'],{'rule_text':2})

    def test_trailing_bytes_or_large_row_stop_the_slice_instead_of_partial_counts(self):
        self.synthetic()
        self.put(self.low,self.high)
        for body in (zlib.compress(json.dumps(self.high).encode())+b'junk',
                     zlib.compress(json.dumps(dict(self.high,padding='x'*(256*1024))).encode())):
            self.db.execute("UPDATE markets SET body=? WHERE id='22'",(body,))
            with self.assertRaisesRegex(Blocked,'equity_invalid_catalog'):
                self.query(self.db)
