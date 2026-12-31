import json
import sqlite3
import unittest
from unittest.mock import patch

from polyarb import rule_boundaries as rb
from polyarb.research_explorer import link_reviews, pool_list
from polyarb.util import digest


def meteor(mid, value):
    token = '1 megaton (1000 kilotons)' if value == 1000 else f'{value} kilotons'
    title = '1 megaton' if value == 1000 else f'{value}kt'
    return dict(id=str(mid), question=f'{title} meteor strike in 2026?',
                description=f'Example greater than or equal to {token} of TNT.',
                endDate='2027-03-01T04:59:00Z', negRisk=False,
                resolutionSource='https://cneos.jpl.nasa.gov/fireballs/',
                version='v1', resolutionMechanism='oracle', fallbackResolutionType='none',
                outcomes=['Yes','No'], umaResolutionStatuses='[]', groupItemTitle='')


def fed(mid, rate):
    return dict(meteor(mid, 100), question=f"Will the Fed's upper bound reach {rate}% or higher in 2027?",
                groupItemTitle=f'↑ {rate}%', version='v2', fallbackResolutionType='equal_split',
                resolutionSource='https://www.federalreserve.gov/monetarypolicy/openmarket.htm',
                endDate='2028-01-01T04:59:00Z',
                description=f'Example at or above {rate}%, early at or above {rate}%.')


class BoundaryCases(unittest.TestCase):
    def test_unseen_full_body_fails_closed(self):
        for item in (meteor(1,5),fed(2,'5.25'),{},dict(question=[],description={})):
            self.assertIsNone(rb.parse(item))

    def setUp(self):
        self.anchors = patch.dict(rb.TEMPLATES, {
            'meteor':digest('Example greater than or equal to # of TNT.'),
            'fed':digest('Example at or above #%, early at or above #%.')})

    def test_unit_conversion_and_witness_for_both_selections(self):
        with self.anchors:
            high,low=meteor(1,1000),meteor(2,10)
            low['question']='Major meteor strike (10kt+) in 2026?'
            for seed,peer in [(high,low),(low,high)]:
                result=rb.compare(seed,[peer,seed,dict(peer,id='3',clarifications=['changed'])])
                self.assertEqual(result['scope'],'conditional_only')
                self.assertEqual(len(result['choices']),1)
                choice=result['choices'][0]
                self.assertEqual((choice['high'],choice['low']),('1','2'))
                self.assertEqual((choice['upper'],choice['lower']),('1000','10'))
                self.assertEqual(choice['payouts'],[[1,1],[2,0],[1,1]])
                self.assertEqual(choice['peer']['id'],peer['id'])

    def test_bound_full_body_sources_and_title_including_early_yes(self):
        with self.anchors:
            m=meteor(1,100)
            r=fed(2,'5.25')
            self.assertEqual(rb.compare(r,[fed(3,'5.5')])['choices'][0]['lower'],'5.25')
            for item in (dict(m,description=meteor(2,5)['description']),
                         dict(m,description=m['description']+' Except…'),
                         dict(m,additionalContext='manual'),dict(m,negRisk=True),
                         dict(m,resolutionSource='elsewhere'),dict(m,outcomes='["No","Yes"]'),
                         dict(m,endDate=None),dict(m,umaResolutionStatuses='["disputed"]'),
                         dict(m,fallbackResolutionType='equal_split'),
                         dict(r,description=r['description'].replace('early at or above 5.25','early at or above 5.5')),
                         dict(r,groupItemTitle='↓ 5.25%'),dict(r,version='v1')):
                self.assertIsNone(rb.parse(item))
            self.assertIsNone(rb.compare(m,[r,meteor(3,100),meteor(1,500)]))

    def test_link_both_directions_only_for_the_same_versions(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        with self.anchors:
            high,low=meteor(1,100),meteor(2,5)
            item=dict(id='2',boundary=rb.compare(low,[high]))
        choice=item['boundary']['choices'][0]
        link_reviews(db,item)
        self.assertIsNone(choice.get('reviews'))
        db.executescript("""
            CREATE TABLE discovery_queue(key TEXT PRIMARY KEY, a TEXT,b TEXT,status TEXT,reason TEXT);
            CREATE TABLE objects(kind TEXT,key TEXT);
        """)
        a,b=choice['peer_version'],item['boundary']['version']
        for key in (digest(['1','2',a,b]),digest(['2','1',b,'prior'])):
            db.execute("INSERT INTO discovery_queue VALUES (?,?,?,?,?)",
                       (key,'1','2','needs_review','model_budget_exhausted'))
        db.execute("INSERT INTO objects VALUES ('discovery_quote',?)",(digest(['2','1',b,'prior']),))
        link_reviews(db,item)
        forward,reverse=choice['reviews']
        self.assertEqual(forward['status'],'needs_review')
        self.assertFalse(forward['requested'])
        self.assertIsNone(reverse['status'])
        self.assertFalse(reverse['requested'])
        db.execute("INSERT INTO objects VALUES ('discovery_quote',?)",(digest(['2','1',b,a]),))
        link_reviews(db,item)
        self.assertTrue(choice['reviews'][1]['requested'])
        self.assertIsNone(choice['reviews'][1]['status'])

    def test_moved_peer_is_never_offered_for_handoff(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.executescript("""
            CREATE TABLE discovery_pool(id TEXT PRIMARY KEY,body TEXT,seen REAL);
            CREATE TABLE discovery_seen(id TEXT PRIMARY KEY,rule_hash TEXT);
        """)
        for m in (meteor(1,5),meteor(2,1000)):
            m['submitted_by']='REDACT'
            db.execute("INSERT INTO discovery_pool VALUES(?,?,?)",(m['id'],json.dumps(m),1))
            db.execute("INSERT INTO discovery_seen VALUES(?,?)",(m['id'],rb.rule_hash(m)))
        with self.anchors:
            item=pool_list(db,market_id='1')
            self.assertEqual(item['boundary']['choices'][0]['high'],'2')
            self.assertNotIn('REDACT',json.dumps(item))
            db.execute("UPDATE discovery_seen SET rule_hash='later' WHERE id='2'")
            self.assertIsNone(pool_list(db,market_id='1')['boundary'])
