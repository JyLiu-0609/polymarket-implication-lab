import json
import sqlite3
import tempfile
from pathlib import Path
import unittest

from polyarb.market_catalog import connection
from polyarb.prerequisites import links, experiment, archive, collect
from polyarb.research_explorer import nominations
from polyarb.util import Blocked, utc


def row(i, q, desc, event=None, **kwargs):
    return dict(id=str(i),question=q,description=desc,events=[{'id':str(event or 100+i)}],
                _fetched_at=utc(2),createdAt=utc(i),endDate=utc(1_850_000_000),active=True,
                closed=False,acceptingOrders=True,negRisk=False,conditionId=str(i),liquidityNum=1234,
                outcomes=['Yes','No'],clobTokenIds=['a','b'],fallbackResolutionType='none',
                resolutionMechanism='oracle',**kwargs)


def valuation():
    return row(1,"Example FDV above $20M one day after launch?",
               "This market will resolve to \"Yes\" if the Fully Diluted Valuation of Example's token is greater than the value specified in the title 1 day after launch. "
               "The token must be actively and publicly tradable to be considered a launch. "
               "If Example (https://x.com/Example) doesn't launch a token by December 31, 2027, 11:59 PM ET, this market will resolve to \"No\".")


def launch():
    return row(2,'Will Example launch a token by December 31, 2027?',
               'This market will resolve to "Yes" if Example officially launches a token by the specified date, 11:59 PM ET. '
               'Only an official token launched by Example after the creation of this market will qualify. '
               'The token must be actively and publicly tradable.',groupItemTitle='December 31, 2027')


def sample(*rows):
    return dict(now=100,eligible=list(rows),prior=[],past=[],queue=[],config={},total=len(rows),reasons={})


class Preconditions(unittest.TestCase):
    def test_requires_both_subject_and_positive_clause(self):
        a,b=valuation(),launch()
        edge,=links([b,a])
        self.assertEqual((edge['a'],edge['b']),('1','2'))
        self.assertIn('later_start',edge['flags'])
        for change in [dict(question=b['question'].replace('Example','Example II')),
                       dict(description=b['description'].replace('Example','Else')),
                       dict(description='Does not include official launch'),
                       dict(events=a['events']),dict(events=[]),dict(clarifications=['change']),
                       dict(groupItemTitle='April 3, 2027')]:
            self.assertFalse(links([a,dict(b,**change)]),change)

    def test_league_team_season_and_round(self):
        def team(i,stage):
            return row(i,'Will Lake Club advance to the '+stage+' in the 2027 NBA Playoffs?',
                       'This market will resolve “Yes” if the listed team reaches the '+stage+' of the 2027 NBA Playoffs.',
                       groupItemTitle='Lake Club',resolutionSource='https://www.nba.com/')
        h,l=team(1,'Eastern Conference Finals'),team(2,'Eastern Conference Semifinals')
        self.assertEqual(links([l,h])[0]['a'],'1')
        for change in (dict(groupItemTitle='Other'),dict(question=l['question'].replace('2027','2028')),
                       dict(resolutionSource='not NBA'),dict(description='Eastern Conference Finals'),
                       dict(question=l['question'].replace('Eastern','Western'))):
            self.assertFalse(links([dict(l,**change),h]))

    def test_duplicate_and_reverse_prior_requests_do_not_count(self):
        a,b=valuation(),launch()
        alt=dict(a,id='3',question=a['question'].replace('20M','50M'))
        d=sample(a,b,alt)
        receipt=experiment(d)
        self.assertEqual(len(receipt['leads']),1)
        self.assertEqual(receipt['leads'][0]['kind'],'token')
        self.assertEqual(experiment(d,visited={'101'})['leads'],[])
        self.assertEqual(experiment(dict(d,prior=['events:107,102']))['leads'],[])
        self.assertEqual(experiment(dict(sample(a,b),past=[['2','1']]))['leads'],[])
        self.assertEqual(experiment(dict(sample(a,b),queue=[receipt['leads'][0]['key']]))['leads'],[])
        self.assertEqual(experiment(sample(a,b),quota=0)['leads'],[])

    def test_archive_is_idempotent_and_not_a_proof(self):
        d=sample(valuation(),launch())
        with tempfile.TemporaryDirectory() as tmp, connection(Path(tmp)/'catalog') as db:
            self.assertEqual(archive(db,d)['inserted'],1)
            self.assertEqual(archive(db,d)['inserted'],0)
            r=nominations(db)
            self.assertEqual(r['total'],1)
            item=nominations(db,key=r['rows'][0]['id'])
            self.assertEqual((item['status'],item['last_request']),('needs_review',None))
            self.assertEqual((item['a']['id'],item['b']['id']),('1','2'))
            self.assertEqual(item['review']['status'],'needs_review')

    def test_two_disjoint_event_labels_for_one_business_still_count_once(self):
        a,b=valuation(),launch()
        a2=dict(a,id='3',events=[dict(id='103')])
        b2=dict(b,id='4',events=[dict(id='104')])
        self.assertEqual(len(experiment(sample(a,b,a2,b2))['leads']),1)

    def test_ipo_grace_period_is_a_risk_not_a_proof(self):
        a=row(1,'Example $1t+ IPO before 2027?',
              'This market will resolve to "Yes" if Example completes an initial public offering (IPO) valued at $1 trillion USD or higher at the time of the IPO by December 31, 2026, 11:59 PM ET. Up to 30 calendar days.')
        b=row(2,'Will Example IPO by December 31 2026?',
              'This market will resolve to "Yes" if Example completes an Initial Public Offering (IPO) by the listed date, 11:59 PM ET.',
              groupItemTitle='December 31, 2026')
        lead,=experiment(sample(b,a))['leads']
        self.assertEqual(lead['flags'],['grace_period'])
        self.assertEqual(lead['status'],'needs_review')
        self.assertFalse(links([dict(a,question='Example $1t+ IPO before 2028?'),b]))

    def test_roster_and_time_filters_preserve_unknown(self):
        from polyarb.markets import rule_hash
        cfg=dict(background=True,catalog_ttl_seconds=60,min_liquidity=100,min_volume_24h=0,topics=[])
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        with self.assertRaises(Blocked):
            collect(db,cfg,100)
        db.executescript("""CREATE TABLE discovery_pool(id TEXT,body TEXT,seen REAL);
            CREATE TABLE discovery_seen(id TEXT,rule_hash TEXT);
            CREATE TABLE discovery_queue(key TEXT);
            CREATE TABLE quoted_groups(family TEXT);
            CREATE TABLE quoted_pairs(lo TEXT,hi TEXT);""")
        for i in range(1,7):
            m=dict(valuation(),id=str(i),_fetched_at=utc(101 if i==5 else 99),
                   negRisk=i==4,submitted_by='excluded')
            db.execute('INSERT INTO discovery_pool VALUES (?,?,?)',
                       (m['id'],json.dumps(m),1 if i==3 else 99))
            db.execute('INSERT INTO discovery_seen VALUES (?,?)',(m['id'],'changed' if i==2 else rule_hash(m)))
        db.execute('PRAGMA query_only=ON')
        x=collect(db,cfg,100)
        self.assertEqual(x['total'],6)
        self.assertEqual([m['id'] for m in x['eligible']],['1','6'])
        self.assertEqual(x['reasons'],dict(changed=1,future=1,negative_risk_or_unknown_unsupported=1))
        self.assertNotIn('submitted_by',json.dumps(x))

    def test_cli_preview_and_isolated_persistence(self):
        from scripts.discover_prerequisites import run
        from polyarb.markets import rule_hash
        from polyarb.store import Store
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            src,dst=Path(tmp)/'source',Path(tmp)/'lab'
            store=Store(src)
            cfg=dict(background=True,catalog_ttl_seconds=120,min_liquidity=100,min_volume_24h=0,topics=[])
            store.put('run','r',dict(id='r',candidates=[],config=cfg,mode='LIVE_PUBLIC_DATA_PAPER_ONLY'))
            store.put('latest','run',dict(id='r'))
            with store.connect() as db:
                db.executescript("""CREATE TABLE discovery_pool(id TEXT,body TEXT,seen REAL);
                    CREATE TABLE discovery_seen(id TEXT,rule_hash TEXT);
                    CREATE TABLE discovery_queue(key TEXT);
                    CREATE TABLE quoted_groups(family TEXT);
                    CREATE TABLE quoted_pairs(lo TEXT,hi TEXT);""")
                for m in (valuation(),launch()):
                    db.execute('INSERT INTO discovery_pool VALUES (?,?,?)',(m['id'],json.dumps(m),2))
                    db.execute('INSERT INTO discovery_seen VALUES (?,?)',(m['id'],rule_hash(m)))
                before=list(db.iterdump())
            with patch('scripts.discover_prerequisites.time.time',return_value=100):
                self.assertEqual(run(src)['pending'][0]['kind'],'token')
                for unsafe in (src,src/'nested',Path(tmp)):
                    with self.assertRaises(Blocked):
                        run(src,unsafe)
                self.assertFalse(dst.exists())
                self.assertEqual(run(src,dst)['inserted'],1)
                self.assertEqual(run(src,dst)['inserted'],0)
            with store.connect() as db:
                self.assertEqual(before,list(db.iterdump()))
