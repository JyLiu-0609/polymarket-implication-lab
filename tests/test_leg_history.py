"""No market access. Timelines and price markers below are synthetic."""
import copy
import unittest

from test_price_paths import fact
from polyarb.util import Blocked


def request(a,b,g,first=False,stage='miss',topic='sports'):
    return [a,b,g,topic,first,stage,False]


def sessions(rows, new=None):
    return [['2026-12-2'+str(3+i),[],[]] for i in range(3)]+[
        ['2026-12-26', new if i==0 and new else [], r] for i,r in enumerate(rows)]


class History(unittest.TestCase):
    def test_both_means_same_side_and_never_the_same_round(self):
        from polyarb.leg_history import analyze
        rounds=sessions([
            [request(1,3,1,True,'snapshot'),request(4,2,1,True,'follow'),
             request(2,5,1,True),request(1,6,1,True)],
            [request(1,2,1,True,'follow'),request(3,4,1,True),request(4,7,1,True)]],[1])
        out=analyze(rounds,'2026-12-26')
        self.assertEqual(out['lanes']['debut']['prior'],[4,0,0])
        lane=out['lanes']['other_first']
        self.assertEqual(lane['prior'],[1,1,1])
        self.assertEqual(lane['prior_priced'],[1,1,1])
        self.assertEqual(lane['priced_by_prior'],[0,0,1])
        self.assertEqual(lane['follow'],1)
        self.assertIsNone(out['version_matched_updates'])

    def test_unpriced_history_and_unknown_family(self):
        from polyarb.leg_history import analyze
        rounds=sessions([[request(1,2,1,True)], [request(1,3,0,True),request(1,2,1,False,'snapshot')]])
        d=analyze(rounds,'2026-12-26')
        self.assertEqual(d['lanes']['unknown_first']['prior'],[0,1,0])
        self.assertEqual(d['lanes']['revisit']['prior_priced'],[1,0,0])
        self.assertEqual(d['lanes']['revisit']['prior'],[0,0,1])
        self.assertEqual(d['first'],2)
        self.assertEqual(d['new_groups'],0)

    def test_missing_prefix_and_missing_target_cannot_show_zero(self):
        from polyarb.leg_history import analyze
        rows=sessions([[request(1,2,1)]])
        for broken in (rows[1:],rows[:-1]):
            with self.assertRaises(Blocked):
                analyze(broken,'2026-12-26')

    def test_late_publication_or_inconsistent_claim_fails_closed(self):
        from polyarb.leg_history import project
        r,t=fact(0,('z','a','events:13','rest'))
        second=fact(1,('a','z','events:13','miss'))
        rows=project([(r,t),second])
        self.assertEqual(rows[0][2][0][:2],rows[1][2][0][1::-1])
        self.assertNotIn('events:13',str(rows))
        with self.assertRaises(Blocked):
            project([(r,t+100),second])
        r['survey']['rows'][0][5]=False
        with self.assertRaises(Blocked):
            project([(r,t),second])

    def test_no_repeated_first_or_invented_debut(self):
        from polyarb.leg_history import analyze
        valid=sessions([[request(1,2,1,True)],[request(3,4,1,True)]],[1])
        for bad in ('first','debut','boolean','stage','same','day','group'):
            rows=copy.deepcopy(valid)
            if bad=='first': rows[-1][2][0][:2]=[2,1]
            if bad=='debut':rows[-1][1]=[1]
            if bad=='boolean':rows[-1][2][0][4]=1
            if bad=='stage':rows[-1][2][0][5]='positive'
            if bad=='same':rows[-1][2][0][0]=4
            if bad=='day':rows.reverse()
            if bad=='group':rows[-1][1]=[9]
            with self.subTest(bad=bad),self.assertRaises(Blocked):
                analyze(rows,'2026-12-26')

    def test_preceding_three_dates_only(self):
        from polyarb.leg_history import analyze
        rows=sessions([[request(1,2,3,True)],[request(1,2,3)]])
        rows[0][2]=[request(1,5,3,True,'snapshot')]
        rows.insert(0,['2026-12-22',[],[request(6,2,3,True,'snapshot')]])
        rows.append(['2026-12-27',[],[request(7,2,3,True,'snapshot')]])
        d=analyze(rows,'2026-12-26')
        self.assertEqual(d['lanes']['other_first']['prior'],[0,1,0])
        self.assertEqual(d['lanes']['revisit']['prior'],[0,0,1])
        self.assertEqual(d['lanes']['revisit']['prior_priced'],[0,1,0])

    def test_group_first_price_assigns_round_credit_and_keeps_within_round_ties(self):
        from polyarb.leg_history import analyze
        data=sessions([
            [request(1,2,1,True),request(3,4,2,True),request(5,6,3,True,'follow'),
             request(7,8,4,True),request(9,10,5,True)],
            [request(1,3,1,True,'follow'),request(3,4,2,False,'snapshot'),
             request(7,8,4,False,'snapshot'),request(7,3,4,True,'follow'),
             request(11,12,8,True,'snapshot')],
            [request(9,10,5)]],[1,2,3,4,5])
        report=analyze(data,'2026-12-26')
        self.assertEqual(report['arrival'],dict(debut=1,later_pair=1,revisit=1,tied=1,never=1))
        self.assertEqual(report['later_first'],2)
        self.assertEqual(report['earlier_group_first'],1)
        self.assertEqual(report['new_groups_priced'],4)
        self.assertEqual(report['first_groups_touched'],6)
        self.assertEqual(report['maximum_first_in_group'],2)

    def test_day_window_never_backfills_success_from_tomorrow(self):
        from polyarb.leg_history import analyze
        rows=sessions([[request(1,2,3,True)]],[3])
        rows.append(['2026-12-27',[],[request(1,2,3,False,'follow')]])
        result=analyze(rows,'2026-12-26')
        self.assertEqual(result['arrival']['never'],1)
        self.assertEqual(result['arrival']['revisit'],0)

class EqualBudget(unittest.TestCase):
    def test_firsts_fixed_daily_reset_and_original_recent_reference(self):
        from polyarb.leg_history import analyze
        from polyarb.revisit_replay import compare
        r=[request(i,i+10,i,i==8,'snapshot' if i in (6,7) else 'miss') for i in range(1,9)]
        days=sessions([r,r[:-1]])
        d=analyze(days,'2026-12-26')['comparison']
        prior=compare([[dict(pair=(a,b),group=g,first=f,topic=t,priced=s!='miss',positive=q)
                        for a,b,g,t,f,s,q in batch] for batch in [r,r[:-1]]])
        for k,ref in [('recorded','baseline'),('recent','policy')]:
            self.assertEqual(d[k]['priced'],prior[ref]['priced'])
        self.assertEqual(d['recorded']['priced'],2)
        self.assertEqual(d['explore']['priced'],2)
        for k in ('recorded','recent','explore'):
            self.assertEqual(d[k]['requests'],12)
            self.assertEqual(d[k]['including_first'],13)
        self.assertEqual(d['explore']['gain'],1)
        self.assertEqual(d['explore']['loss'],0)

    def test_unselected_or_future_outcome_cannot_leak(self):
        from polyarb.leg_history import analyze
        base=[request(i,i+10,i) for i in range(1,8)]
        day=sessions([base,copy.deepcopy(base)])
        day[-1][2][-1][5]='snapshot'
        day[-2][2][-1][5]='snapshot'
        report=analyze(day,'2026-12-26')['comparison']
        for k in ('recent','recorded','explore'):
            self.assertEqual(report[k]['priced'],0)
        day[-2][2][0][5]='follow'
        day[-1][2][0][5]='snapshot'
        self.assertEqual(analyze(day,'2026-12-26')['comparison']['explore']['priced'],2)
