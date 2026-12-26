import unittest
import json
from pathlib import Path

from polyarb.revisit_replay import compare, choose, daily_comparison


class RevisitPolicy(unittest.TestCase):
    @staticmethod
    def row(pair, group, first=False, priced=False):
        return dict(pair=pair, group=group, topic='rates', first=first, priced=priced, positive=False)

    def test_same_number_of_revisits_and_no_future_outcomes(self):
        rows=[self.row(i,i,priced=(i==6)) for i in range(8)]
        picks=choose(rows,{7:4, 6:2})
        self.assertEqual([r['pair'] for r in picks],[0,1,7,6,2,3])
        self.assertEqual([r['pair'] for r in choose([dict(r,priced=not r['priced']) for r in rows],{7:4,6:2})],
                         [r['pair'] for r in picks])
        self.assertEqual(choose(rows[:1],{}),rows[:1])

    def test_history_is_arm_local_and_first_requests_are_protected(self):
        first=[self.row(7,7,True,True)]
        slate=[self.row(i,i,priced=(i==6)) for i in range(8)]
        after=[self.row(i,i,priced=(i==6)) for i in range(7)]
        data=compare([first,slate,after])
        self.assertEqual(data['first_requests'],1)
        self.assertEqual(data['baseline']['requests'],12)
        self.assertEqual(data['policy']['requests'],12)
        self.assertEqual(data['policy']['priced'],0)  # Revisit 6 was never selected.
        self.assertEqual(compare([slate])['policy']['priced'],0)  # Fresh day.
        slate[7]['priced']=True
        self.assertEqual(compare([first,slate])['policy']['priced'],1)

    def test_family_and_missing_history_do_not_fabricate_diversity(self):
        rows=[self.row(i,1 if i<5 else i) for i in range(8)]
        self.assertEqual([r['pair'] for r in choose(rows,{2:3})],[0,1,5,6,7,2])
        self.assertEqual(compare([[self.row(1,0)]])['baseline']['groups'],0)
        with self.assertRaises(ValueError):
            compare([[rows[0],rows[0]]])


    def test_more_prices_can_mean_fewer_distinct_priced_pairs(self):
        first = [self.row(n,n,True,True) for n in (6,7)]
        rows = [self.row(n,n,priced=n in (5,6,7)) for n in range(8)]
        report = compare([first,rows])
        self.assertEqual((report['baseline']['priced'], report['policy']['priced']), (1,2))
        self.assertEqual(report['breadth'], dict(
            first_priced_pairs=2, baseline_pairs=3, policy_pairs=2, gained=0, lost=1,
            baseline_groups=3, policy_groups=2))

    def test_paired_turnover_and_unknown_family(self):
        first = [self.row(6,2,True,False)]
        rows = [self.row(n,2 if n==6 else 1,priced=n in (5,6)) for n in range(7)]
        b = compare([first, rows, [self.row(9,None,priced=True)]])['breadth']
        self.assertEqual((b['gained'], b['lost']), (1,1))
        self.assertEqual((b['baseline_pairs'], b['policy_pairs']), (2,2))
        self.assertEqual((b['baseline_groups'], b['policy_groups']), (1,1))

    def test_delayed_first_success_and_repeated_reverse_direction_count_once(self):
        rounds = [dict(survey=dict(started=t,rows=[[a,b,'rates','events:1',t==10,t>10,False,False]]))
                  for t,a,b in [(10,'a','b'), (20,'b','a'), (30,'a','b')]]
        result = daily_comparison(rounds,[11,21,31])
        self.assertEqual(result['breadth']['first_priced_pairs'],0)
        self.assertEqual(result['breadth']['baseline_pairs'],1)
        self.assertEqual(result['breadth']['policy_pairs'],1)
        self.assertEqual(result['policy']['priced'],2)

    def test_same_instant_or_overlapping_feedback_remains_unknown(self):
        rounds = [dict(survey=dict(started=t, rows=[['a','b','rates','events:1',False,True,False,False]]))
                  for t in (100,110)]
        self.assertIsNone(daily_comparison(rounds, [110,111]))
        self.assertIsNone(daily_comparison(rounds, [112,113]))
        self.assertIsNone(daily_comparison(rounds, []))
        self.assertIsNone(daily_comparison([{'survey': {'rows': []}}],[10]))
        self.assertEqual(daily_comparison(rounds,[109,111])['policy']['priced'], 2)

    def test_public_replay_matches_the_frozen_day_counts(self):
        from scripts.replay_revisits import ROOT, SAMPLE, replay
        from polyarb.util import digest
        receipt=json.loads((ROOT/'docs/acceptance/orbit-request-quality-2026-12-26.json').read_text())
        days={}
        for line in SAMPLE.read_text().splitlines():
            date,rows=json.loads(line)
            days.setdefault(date,[]).append(rows)
        self.assertEqual(digest(days),receipt['sample_digest'])
        self.assertEqual(replay(days),receipt['results'])
        for date,rounds in days.items():
            quality=receipt['source_details'][date]['quality']
            for scope,first in [('first',1),('revisit',0)]:
                selected=[row for rows in rounds for row in rows if row[3]==first]
                self.assertEqual(quality[scope]['requests'],len(selected))
                self.assertEqual(quality[scope]['priced'],sum(row[4] for row in selected))
                self.assertEqual(quality[scope]['initial']+quality[scope]['recovered'],quality[scope]['priced'])

    def test_archived_clock_attribution_from_original_timestamps(self):
        path=Path(__file__).resolve().parents[1]/'docs/acceptance/orbit-clock-attribution-2026-12-26.json'
        evidence=json.loads(path.read_text())
        self.assertEqual(len(evidence['rounds']),8)
        self.assertEqual(len(evidence['pairs']),108)
        for row in evidence['pairs']:
            a,b=row['clocks']
            self.assertEqual(a[:3],b[:3])
            self.assertEqual(a[0],'POST /books')
            t=row['timing']
            self.assertTrue(t['same_response'])
            self.assertEqual(t['arrival'],0)
            exchange=[int(x[3])/1000 for x in (a,b)]
            self.assertAlmostEqual(t['exchange'],abs(exchange[0]-exchange[1]),places=5)
            if row['reason']=='stale_book':
                self.assertGreater(a[1]-min(exchange),t['age_limit'])
                self.assertEqual(t['age_stage'],'before_request')
            else:
                self.assertEqual(row['reason'],'asynchronous_books')
                self.assertGreater(abs(exchange[0]-exchange[1]),t['skew_limit'])
                self.assertEqual(t['skew_source'],'exchange_only')
