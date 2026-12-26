"""Follow-up accounting on synthetic fixtures, never a research sample."""
from copy import deepcopy
import unittest

from polyarb.observation_window import audit, PRICED
from polyarb.util import Blocked, utc
from scripts.replay_follow_windows import compact, compare_windows


def fixture(priced=(2,10)):
    """Small activity window with an initial failure and 30 saved tick rows."""
    key='round-a'
    stale='stale_book'
    no_gain=PRICED[0]
    final=no_gain if priced else 'quote_blocked'
    c=dict(id='first',a='1',b='2',family='group',first_quote=False,status=final,
           initial_quote=dict(status='quote_blocked',quote_error=stale),constraint_ids=['ref-1','ref-2'])
    if priced:
        c.update(stream_tick=priced[0],stream_checked_at=utc(1000+2*(priced[0]-1)))
    observations={k:v for k,v in ((stale,30-len(priced)),(no_gain,len(priced))) if v}
    stream=dict(run=key,started_at=utc(1000),finished_at=utc(1060),state='completed',
                ticks=30,interval_seconds=2,requested_seconds=60,observation_only=False,
                observations=observations,admitted=1,synchronized_pairs=int(bool(priced)),
                valid_pairs=int(bool(priced)),covered_seconds=58)
    run=dict(id=key,mode='LIVE_PUBLIC_DATA_PAPER_ONLY',finished_at=utc(999),candidates=[c],
             stream_observation=stream,quote_attempts=1,valid_quotes=int(bool(priced)))
    summary=dict(id=key,at=run['finished_at'],first=0,repeat=1,valid=run['valid_quotes'],
                 stream=deepcopy(stream),checks=[['1','2','group',False,final]])
    ticks=[]
    for k in range(1,31):
        ref=dict(file='part',seq=k,tape_session='tape')
        at=1000+2*(k-1)
        row=dict(id='first',synchronized=k in priced,status=no_gain if k in priced else stale,
                 refs=[ref,dict(ref)],constraints=['ref-1','ref-2'])
        if k in priced:
            row.update(best=dict(quantity='5'))
        ticks.append(dict(at=at,session=key,stream=dict(state='connected',connection_healthy=True,
                          connection_session='s',updated_at=utc(at)),rows=[row]))
    return summary,run,ticks


class FollowWindowTests(unittest.TestCase):
    def test_one_credit_per_request_and_unique_pair(self):
        rows=[audit(*fixture(x)) for x in [(2,3,10),(4,),(30,),(12,),()]]
        out=compare_windows(compact(rows))
        self.assertEqual([out[k]['priced'] for k in ('early','spread','all_ticks')],[2,2,4])
        self.assertEqual(out['spread']['planned_checks'],20)
        self.assertEqual(out['early']['pairs'],1)
        self.assertEqual(out['spread']['latest_first_hit'],58)
        for key in ('shared','lost','gained','missed_by_both'):
            self.assertEqual(out[key],1)

    def test_missing_data_never_score_as_no_price(self):
        summary,run,ticks=fixture()
        bad=[audit(summary,None,[]),audit(summary,run,ticks[:-1]),audit(summary,run,[None]+ticks[1:])]
        x=compare_windows(compact([*bad,audit(*fixture(()))]))
        self.assertEqual((x['requests'],x['unknown_requests'],x['compared']),(4,3,1))
        self.assertEqual(x['all_ticks']['priced'],0)

    def test_unknown_when_evidence_conflicts(self):
        changes=[
            lambda s,r,t:t[0].update(session='other'),
            lambda s,r,t:t[1].update(at=999),
            lambda s,r,t:t[1]['rows'][0].update(constraints=['ref-2','ref-1']),
            lambda s,r,t:t[1]['rows'][0]['refs'][1].update(tape_session='foreign'),
            lambda s,r,t:t[1]['rows'][0].update(synchronized=False),
            lambda s,r,t:t[1]['rows'][0].pop('best'),
            lambda s,r,t:t[1]['rows'].append(t[1]['rows'][0]),
            lambda s,r,t:t[1]['stream'].update(updated_at=utc(800)),
            lambda s,r,t:t[2]['stream'].update(connection_session='reconnect'),
            lambda s,r,t:r['candidates'][0].update(stream_tick=10),
            lambda s,r,t:r['candidates'][0].update(proof_withdrawn=True),
            lambda s,r,t:s.update(valid=0),
            lambda s,r,t:r.update(mode='SYNTHETIC_DEMO'),
            lambda s,r,t:s['checks'][0].reverse(),
            lambda s,r,t:s['stream'].update(state='paused'),
        ]
        for i,change in enumerate(changes):
            with self.subTest(i=i):
                entry=fixture()
                change(*entry)
                self.assertEqual(audit(*entry)['state'],'unknown')

    def test_projection_blocks_duplicate_ticks_and_missing_denominator(self):
        for invalid in ([2,2],[0],[31],[True]):
            x=compact([audit(*fixture())])
            x[0]['cohort'][0][-1]=invalid
            with self.assertRaises(Blocked):
                compare_windows(x)
        with self.assertRaises(Blocked):
            compare_windows([dict(state='unknown',requests=None)])


class DecisionClockTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        self.books=[SimpleNamespace(exchange=100.),SimpleNamespace(exchange=101.)]
        self.c=dict(curve=dict(best=dict(age_a=3.,age_b=2.)))

    def test_legacy_check_takes_both_ages_and_binds_tick(self):
        from polyarb.web import decision_time
        self.assertEqual(decision_time(self.c,self.books),(103.,'two_recorded_ages'))
        self.c.update(stream_tick=2,stream_checked_at=utc(103))
        self.assertEqual(decision_time(self.c,self.books),(103.,'stream_tick_and_ages'))
        self.c.update(decision_at=103)
        self.assertEqual(decision_time(self.c,self.books),(103.,'decision_at'))
        self.c.update(stream_checked_at=utc(102))
        with self.assertRaisesRegex(Blocked,'saved_quote_time_mismatch'):
            decision_time(self.c,self.books)

    def test_unknown_and_inconsistent_times_stay_unavailable(self):
        from polyarb.web import decision_time
        for value in (None,'nan',3,True):
            self.c['curve']['best']['age_b']=value
            with self.assertRaises(Blocked):
                decision_time(self.c,self.books)
        with self.assertRaises(Blocked):
            decision_time(dict(stream_tick=2,curve=dict(best=dict(age_a=3,age_b=2))),self.books)

    def test_unchanged_ids_do_not_substitute_config_or_books(self):
        from polyarb.web import snapshot_version
        run=dict(id='r',config=dict(quantity_step='.01'))
        markets={'1':dict(id='1'),'2':dict(id='2')}
        c=dict(id='i',a='1',b='2',book_ids=['a','b'])
        old=snapshot_version(run,c,markets)
        self.assertEqual(old,snapshot_version(run,deepcopy(c),markets))
        self.assertNotEqual(old,snapshot_version(run,dict(c,book_ids=['a','c']),markets))
        self.assertNotEqual(old,snapshot_version(dict(run,config={}),c,markets))
        self.assertNotEqual(old,snapshot_version(run,c,dict(markets,**{'2':dict(id='2',version='changed')})))
