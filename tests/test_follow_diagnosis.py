"""Synthetic follow-up histories. No external requests or sampler writes."""
import unittest

from polyarb.observation_window import audit
from test_observation_window import fixture


def missed(size=False):
    s,r,t=fixture(())
    if size:
        for k,reason in [(6,'no_feasible_size:below_minimum_cash'),(12,'empty_ask_book')]:
            t[k-1]['rows'][0].update(synchronized=True,status=reason)
            for record in (s['stream'],r['stream_observation']):
                record['observations']['stale_book']-=1
                record['observations'][reason]=1
                record['synchronized_pairs']=1
    return s,r,t


class FollowDiagnosis(unittest.TestCase):
    def detail(self,s,r,t):
        report=audit(s,r,t)
        self.assertEqual(report['state'],'recorded',report)
        return report['entries'][0]['diagnosis']

    def test_first_gate_is_not_always_the_last(self):
        d=self.detail(*missed(True))
        self.assertEqual(d['stage'],'synchronized_unpriced')
        self.assertEqual(d['synchronized_ticks'],[6,12])
        self.assertEqual(d['after_sync'],{'no_feasible_size:below_minimum_cash':1,'empty_ask_book':1})
        self.assertEqual(d['changes'],[29,29])
        self.assertEqual(d['early'],[4,4])

    def test_timing_lost_and_recovered(self):
        self.assertEqual(self.detail(*missed())['stage'],'no_sync')
        recovered=self.detail(*fixture())
        self.assertEqual(recovered['stage'],'priced')
        self.assertEqual(recovered['synchronized_ticks'],[2,10])
        self.assertEqual(recovered['after_sync'],{})

    def test_no_inferred_updates_from_reused_frames_or_reconnects(self):
        s,r,t=missed()
        for i,x in enumerate(t):
            x['rows'][0]['refs'][1]['seq']=1
            if i>=3:
                x['stream']['connection_session']='reconnected'
        for st in (s['stream'],r['stream_observation']):
            st['covered_seconds']=56
        d=self.detail(s,r,t)
        self.assertEqual(d['changes'],[28,0])
        self.assertEqual(d['early'],[3,0])
        self.assertEqual(d['comparable'],28)

    def test_missing_frames_break_adjacent_comparisons(self):
        s,r,t=missed()
        t[1]['rows']=[dict(id='first',synchronized=False,status='waiting_for_depth')]
        for record in (s['stream'],r['stream_observation']):
            record.update(observations={'waiting_for_depth':1,'stale_book':29})
        d=self.detail(s,r,t)
        self.assertEqual(d['early'],[2,2])
        self.assertEqual(d['changes'],[27,27])
        self.assertEqual(d['comparable'],27)

    def test_no_comparable_frames_remain_unknown(self):
        s,r,t=missed()
        for i,x in enumerate(t):
            x['stream']['connection_session']=str(i)
        for st in (s['stream'],r['stream_observation']):
            st['covered_seconds']=0
        d=self.detail(s,r,t)
        self.assertIsNone(d['early'])
        self.assertIsNone(d['changes'])
        self.assertEqual(d['comparable'],0)

    def test_reversed_reference_never_counts_as_activity(self):
        s,r,t=missed()
        t[4]['rows'][0]['refs'][0]['seq']=2
        self.assertEqual(audit(s,r,t)['state'],'unknown')

    def test_missing_depth_cannot_be_reported_as_synchronized(self):
        s,r,t=missed(True)
        t[5]['rows'][0]['status']='waiting_for_depth'
        for st in (s['stream'],r['stream_observation']):
            st['observations']['waiting_for_depth']=st['observations'].pop('no_feasible_size:below_minimum_cash')
        self.assertEqual(audit(s,r,t)['state'],'unknown')

    def test_late_updates_do_not_influence_the_early_measurement(self):
        s,r,t=missed()
        for x in t[:5]:
            for ref in x['rows'][0]['refs']:
                ref['seq']=1
        d=self.detail(s,r,t)
        self.assertEqual(d['early'],[0,0])
        self.assertEqual(d['changes'],[25,25])

    def test_order_and_changed_references_use_equal_slots(self):
        from scripts.replay_follow_diagnosis import summarize
        # The seventh is already priced at the fifth check. Four per arm continue.
        rows=[[i,i,'stale_book',active,k,'priced' if k else 'no_sync',None,'both']
              for i,active,k in [(1,0,8),(2,0,None),(3,None,None),(4,1,13),(5,2,25),(6,2,None),(7,0,5)]]
        report=summarize([dict(state='recorded',requests=7,rows=rows,covered=58)])
        self.assertEqual(report['ordered']['hits'],3)
        self.assertEqual(report['activity']['hits'],4)
        self.assertEqual(report['only_activity'],1)
        self.assertEqual(report['only_ordered'],0)
        self.assertEqual(report['assigned_per_arm'],7*5+4*25)
        self.assertEqual(report['activity']['groups'],4)
        self.assertEqual(report['activity']['pairs'],4)

    def test_unknowns_do_not_count_as_misses_or_early_observations(self):
        from scripts.replay_follow_diagnosis import summarize
        row=[1,None,'asynchronous_books',None,None,'unknown',None,None]
        totals=summarize([dict(requests=3,state='unknown'),dict(requests=1,rows=[row],state='recorded',covered=58)])
        self.assertEqual(totals['unknown'],4)
        self.assertEqual(totals['eligible'],0)
        self.assertEqual(totals['assigned_per_arm'],0)

    def test_misreported_pricing_refused(self):
        from scripts.replay_follow_diagnosis import summarize
        with self.assertRaises(ValueError):
            summarize([dict(requests=1,state='recorded',covered=58,
                            rows=[[1,None,'stale_book',2,20,'no_sync',None,'both']])])

    def test_a_subsequent_block_cannot_reuse_an_earlier_sample_or_change_an_outcome(self):
        import json
        from copy import deepcopy
        from scripts.replay_follow_diagnosis import REPORT,verify
        doc=json.loads(REPORT.read_text())
        verify(doc)
        for mutate in (lambda block:block['rounds'].pop(),
                       lambda block:block['rounds'][0].update(survey_started=doc['plan']['at']),
                       lambda block:block['result']['activity'].update(hits=12345)):
            edit=deepcopy(doc)
            mutate(edit['blocks']['subsequent'])
            with self.assertRaises(ValueError):
                verify(edit)
