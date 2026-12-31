"""Group IDs, underlying title subjects and settlement claims are separate units."""
import unittest

from polyarb import price_paths as p
from test_price_paths import fact


class Subjects(unittest.TestCase):
    def setUp(self):
        self.title='Will the price of Ethereum be above $1,600 on December 26?'

    def item(self,n,title,topic='crypto',kind='snapshot',new=True):
        return dict(group='events:'+str(n),topic=topic,title=title,new_group=new,kind=kind)

    def test_multiple_dates_one_asset_no_skip_of_misses(self):
        rows=[self.item(1,self.title,kind='never'),
              self.item(2,self.title.replace('26','27').replace('600','800'),kind='only_follow'),
              self.item(3,self.title.replace('Ethereum','Bitcoin'),kind='never'),
              self.item(4,self.title,new=False)]
        d=p.subject_reach(rows)
        self.assertEqual((d['groups'],d['classified'],len(d['buckets'])),(3,3,2))
        eth=d['buckets'][0]
        self.assertEqual(eth,dict(topic='crypto',subject='Ethereum',groups=['events:1','events:2'],priced=1))
        self.assertEqual(rows[0]['kind'],'never')
        self.assertEqual(d['buckets'][1]['priced'],0)

    def test_matchup_and_stock_are_title_proxies(self):
        rows=[self.item(1,'A vs. B: O/U 123.5','sports'),self.item(2,'B vs. A: O/U 85','sports'),
              self.item(3,'A vs. C: O/U 8','sports'),
              self.item(4,'Will One Inc. (ONE) hit (LOW) $10.50 in December?','stocks'),
              self.item(5,'Will One Inc. (ONE) hit (HIGH) $24 in January?','stocks')]
        d=p.subject_reach(rows)
        self.assertEqual(sorted(len(k['groups']) for k in d['buckets']),[1,2,2])
        self.assertEqual(set(t['topic'] for t in d['buckets']),{'sports','stocks'})

    def test_no_guesses_for_unsupported_or_partial_evidence(self):
        rows=[self.item(1,self.title,'mixed'),self.item(2,''),self.item(3,self.title+' or below?'),
              self.item(4,self.title,'politics'),self.item(5,'A vs. B vs. C: O/U 1.5','sports'),
              self.item(6,self.title.replace('26','32')),self.item(7,self.title.replace('Ethereum','Ether')),
              self.item(8,self.title),self.item(9,'','sports',new=False)]
        rows[7]['group']='events:8,9'
        d=p.subject_reach(rows)
        self.assertEqual(d['groups'],8)
        self.assertEqual(d['classified'],0)
        self.assertEqual(d['buckets'],[])
        self.assertEqual(p.subject_reach([]),dict(groups=0,classified=0,buckets=[]))

    def test_prior_title_cannot_upgrade_a_returning_group(self):
        first=fact(0,('a','b','events:1','miss'),('c','d','events:2','rest'))
        later=fact(1,('a','b','events:1','push'))
        for r,_ in (first,later):
            for row in r['survey']['rows']:row[2]='crypto'
        first[0]['first_groups']=1
        first[0]['survey']['new_events']=[['events:1','crypto',self.title]]
        report=p.attribute([first,later])
        self.assertEqual(report['subjects']['groups'],1)
        self.assertEqual(report['subjects']['buckets'][0]['priced'],1)
        self.assertEqual(report['requests'],3)
        self.assertEqual(report['groups']['only_follow'],1)

    def test_frozen_subject_recount_and_date_boundaries(self):
        from scripts.replay_price_paths import FROZEN, replay
        import json
        rows=replay(json.loads(FROZEN.read_text()))
        self.assertEqual(rows['total']['title_subjects'],
                         dict(subjects=101,priced=98,groups=125,repeated=[4,6,8,10]))
        self.assertEqual(rows['2026-12-23']['title_subjects']['subjects'],101)
        self.assertEqual(rows['2026-12-25']['title_subjects']['subjects'],4)

    def test_projection_bytes_are_stable_across_hash_seeds(self):
        import os
        from pathlib import Path
        import subprocess
        import sys
        script=Path(__file__).resolve().parents[1]/'scripts'/'replay_price_paths.py'
        def run(n):
            return subprocess.check_output([sys.executable,str(script)],env=dict(os.environ,PYTHONHASHSEED=str(n)))
        base=run(1)
        for n in (2,3,4):
            self.assertTrue(base==run(n),'unstable JSON byte order at seed '+str(n))
