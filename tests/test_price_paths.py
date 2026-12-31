import copy
import tempfile
import unittest
from collections import Counter

from polyarb import price_paths as p
from polyarb.store import Store
from polyarb.util import Blocked, epoch, utc


def fact(n,*rows):
    # A/B reflect the order of the trade. Survey stores a canonical unordered pair.
    begin=epoch('2026-12-23T01:00:00Z')+n*100
    checks=[]; survey=[]; recovered=[]
    for a,b,g,stage in rows:
        ok=stage!='miss'
        checks.append([a,b,g,False,'no_positive_size' if ok else 'quote_blocked'])
        survey.append([*sorted((a,b)),'politics',g,False,ok,False,False])
        if stage=='push':
            recovered.append([*sorted((a,b)),'stale_book'])
    r=dict(id=str(n),at=utc(begin+10),first=0,repeat=len(rows),positive=0,
           valid=sum(q[5] for q in survey),blocked=dict(stale_book=sum(not q[5] for q in survey)),
           checks=checks,first_groups=0,
           survey=dict(rows=survey,day='2026-12-23',recovered=recovered,new_events=[],started=utc(begin)),
           stream=dict(run=str(n),requested_seconds=60,covered_seconds=55,state='completed',
                       finished_at=utc(begin+70),recovered_pairs=len(recovered),
                       recovered_by_reason=dict(Counter(x[2] for x in recovered))))
    return r,begin+71


class PricePaths(unittest.TestCase):
    def test_same_round_initial_priority_then_later_rest_and_repeated_requests(self):
        early=fact(0,('b','a','events:1','push'),('c','d','events:1','rest'),
                   ('g','f','events:2','miss'),('i','j','events:3','push'))
        second=fact(1,('f','g','events:2','push'),('i','j','events:3','rest'))
        end=fact(2,('g','f','events:2','push'),('x','z','events:4','miss'))
        report=p.attribute([early,second,end])
        self.assertEqual(report['groups'],dict(snapshot=1,earlier=1,only_follow=1,never=1))
        self.assertEqual(report['pairs'],dict(snapshot=1,earlier=1,only_follow=2,never=1))
        self.assertEqual([report[k] for k in ('requests','initial','recovered')],[8,2,4])
        two=next(x for x in report['items'] if x['group']=='events:2')
        self.assertEqual([two[k] for k in ('attempts','pairs','first_priced_round')],[3,1,2])
        self.assertEqual(two['witness']['a'],'f')
        self.assertEqual(two['witness']['reason'],'stale_book')
        # Only the later receipt separates a head start from a unique observation.
        self.assertEqual(p.attribute([early])['groups']['only_follow'],1)
        self.assertEqual(report['items'][0]['witness']['a'],'c')

    def test_not_a_group_and_missing_or_contradictory_data(self):
        x=fact(0,('a','b','unclassified','rest'))
        self.assertEqual(p.attribute([x])['unclassified'],1)
        self.assertEqual(p.attribute([x])['items'],[])
        y=fact(1,('b','a','events:7','push'))
        for edit in (lambda r:r['survey'].pop('recovered'),
                     lambda r:r['survey']['recovered'][0].reverse(),
                     lambda r:r['checks'][0].__setitem__(2,'other'),
                     lambda r:r['stream'].update(recovered_pairs=0),
                     lambda r:r['stream'].update(covered_seconds=1000),
                     lambda r:r.update(valid=0),
                     lambda r:r.update(positive=1),
                     lambda r:r['survey']['rows'][0].__setitem__(5,1)):
            record=copy.deepcopy(y)
            edit(record[0])
            with self.assertRaises(Blocked):p.attribute([record])
        with self.assertRaises(Blocked):p.attribute([y,x])
        with self.assertRaises(Blocked):p.attribute([x,x])
        with self.assertRaises(Blocked):p.attribute([fact(0,('b','a','events:1','rest'),('a','b','events:1','push'))])

    def test_selected_dates_missing_legacy_and_empty(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d)
            self.assertEqual(p.history(s,'2026-12-23',1)['state'],'empty')
            r,t=fact(1,('b','a','events:2','push'))
            s.put('scout_round',r['id'],r)
            with s.connect() as db:
                db.execute("UPDATE objects SET updated=? WHERE kind='scout_round'",(t,))
            self.assertEqual(p.history(s,'2026-12-24',1)['state'],'empty')
            data=p.history(s,'2026-12-24',4)
            self.assertEqual(data['groups']['only_follow'],1)
            self.assertEqual(len(data['missing_days']),3)
            self.assertEqual(data['leg_history']['state'], 'unknown')
            self.assertNotIn('comparison', data['leg_history'])
            self.assertNotIn('leg_history', p.history(s,'2026-12-23',1))
            s.put('scout_round','legacy',dict(id='legacy',at=r['at']))
            self.assertEqual(p.history(s,'2026-12-23',1)['state'],'unknown')
            for day,count in [('2026-02-29',1),('2026-12-24',2)]:
                with self.assertRaises(Blocked):p.history(s,day,count)

    def test_original_group_marker_and_unreliable_follow(self):
        x,at=fact(1,('b','a','events:1','push'))
        x.update(first_groups=1)
        x['survey']['new_events']=[['events:1','politics','']]
        x['stream'].update(state='observation_gap',covered_seconds=0)
        result=p.attribute([(x,at)])
        self.assertEqual(result['new']['only_follow'],1)
        self.assertEqual(result['incomplete_only'],1)
        self.assertTrue(result['items'][0]['new_group'])
        self.assertEqual(result['items'][0]['witness']['stream_state'],'observation_gap')
        # A later complete observation supports the group, without moving its first hit.
        later=fact(2,('f','e','events:1','push'))
        result=p.attribute([(x,at),later])
        self.assertEqual(result['incomplete_only'],0)
        self.assertEqual(result['items'][0]['witness']['index'],1)
        with self.assertRaises(Blocked):
            p.attribute([fact(0,('a','b','events:1','miss')),(x,at)])
        x['survey']['new_events'][0][0]='events:unknown'
        with self.assertRaises(Blocked):p.attribute([(x,at)])

    def test_group_display_title_can_come_only_from_prior_archives(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(d)
            for n,day,example in [(-864,'2026-12-22','Earlier'),(0,'2026-12-23',None),
                                  (864,'2026-12-24','Future')]:
                r,t=fact(n,('b','a','events:1,2','push'))
                r['survey']['day']=day
                if example:
                    r['survey']['new_events']=[['events:1,2','politics',example]]
                    r['first_groups']=1
                store.put('scout_round',r['id'],r)
                with store.connect() as db:
                    db.execute("UPDATE objects SET updated=? WHERE key=?",(t,r['id']))
            report=p.history(store,'2026-12-23',1)
            self.assertEqual(report['items'][0]['title'],'Earlier')
            self.assertEqual(report['items'][0]['title_day'],'2026-12-22')
            self.assertEqual(report['composite']['only_follow'],1)
            self.assertEqual(sum(report['new'].values()),0)
            self.assertEqual(report['rounds'],1)

    def test_anonymous_rounds_and_edited_projection(self):
        import json
        from scripts.replay_price_paths import FROZEN, replay
        data=json.loads(FROZEN.read_text())
        result=replay(data)
        self.assertEqual(result['total']['groups'],dict(snapshot=64,earlier=105,only_follow=22,never=21))
        self.assertEqual(result['total']['new_only_topics'],dict(sports=8,crypto=4))
        topics=result['total']['domains']
        self.assertEqual(sum(v['requests'] for v in topics.values()),32735)
        self.assertEqual(sum(sum(v['new'].values()) for t,v in topics.items() if t not in ('sports','crypto')),2)
        self.assertEqual(result['2026-12-25']['incomplete_only'],1)
        self.assertEqual(result['total']['incomplete_only'],0)
        data['rounds'].pop()
        with self.assertRaisesRegex(ValueError,'different projection'):
            replay(data)


class RetainedNovelty(unittest.TestCase):
    """Archived request identity outlives the three-day pricing feature window."""

    def read(self, old, current, *, first, old_day=22, corrupt=False, wrong_day=False):
        with tempfile.TemporaryDirectory() as d:
            store=Store(d)
            samples=[(old_day,old,True),(23,('h','i','events:1'),False),
                     (24,('j','k','events:2'),False),(25,('l','m','events:3'),False),
                     (26,current,first)]
            for n,(day,legs,is_first) in enumerate(samples):
                r,t=fact((day-23)*864+n,(*legs,'rest'))
                r['survey']['day']=f'2026-12-{day:02d}'
                if is_first:
                    r['survey']['rows'][0][4]=r['checks'][0][3]=True
                    r.update(first=1,repeat=0)
                if day==26:
                    r['survey']['new_events']=[[legs[2],'politics','Debut']]
                    r['first_groups']=1
                if n==0 and corrupt:
                    r['checks'][0][0]='other'
                if n==0 and wrong_day:
                    if wrong_day=='missing':
                        r['survey'].pop('day')
                    else:
                        r['survey']['day']=wrong_day
                store.put('scout_round',r['id'],r)
                with store.connect() as db:
                    db.execute("UPDATE objects SET updated=? WHERE key=?",(t,r['id']))
            return p.history(store,'2026-12-26',4)

    def test_older_retained_identity_blocks_duplicate_firsts(self):
        for old in [('b','a','events:6'),('x','y','events:7')]:
            with self.subTest(old=old):
                data=self.read(old,('a','b','events:7'),first=True)
                self.assertEqual(data['leg_history']['state'],'unknown')
                self.assertNotIn('arrival',data['leg_history'])

    def test_retained_revisit_can_debut_under_new_group(self):
        for old_day in (22,23):
            with self.subTest(old_day=old_day):
                data=self.read(('a','b','unclassified'),('a','b','events:7'),first=False,old_day=old_day)
                leg=data['leg_history']
                self.assertEqual(leg['state'],'recorded')
                self.assertEqual(leg['first'],0)
                self.assertEqual(leg['arrival_groups'],{'events:7':'revisit'})
                self.assertEqual(leg['lanes']['revisit']['prior'],[1,0,0] if old_day==22 else [0,0,1])

    def test_old_contradiction_cannot_certify_revisit(self):
        data=self.read(('a','b','unclassified'),('a','b','events:7'),first=False,corrupt=True)
        self.assertEqual(data['state'],'recorded')
        self.assertEqual(data['leg_history']['state'],'unknown')

    def test_prior_timestamp_prevents_hiding_a_repeated_first_with_a_changed_day(self):
        for wrong in ('missing','2026-12-27'):
            with self.subTest(day=wrong):
                data=self.read(('b','a','events:7'),('a','b','events:7'),first=True,wrong_day=wrong)
                self.assertEqual(data['leg_history']['state'],'unknown')

    def test_next_day_cannot_affect_this_date(self):
        data=self.read(('b','a','events:7'),('a','b','events:7'),first=True,old_day=27)
        self.assertEqual(data['leg_history']['arrival_groups'],{'events:7':'debut'})


class PublicationConsistency(unittest.TestCase):
    def test_optional_stream_fields_cannot_contradict_a_recovery(self):
        original,t=fact(0,('b','a','events:7','push'))
        for key,value in [('started_at',utc(t+2)),('started_at',utc(t-90)),
                          ('ticks',0),('ticks',True),('admitted',0),
                          ('observation_only',True),('valid_pairs',0),('synchronized_pairs',0)]:
            with self.subTest(key=key,value=value):
                r=copy.deepcopy(original)
                r['stream'][key]=value
                with self.assertRaises(Blocked):
                    p.attribute([(r,t)])
        original['stream'].update(started_at=utc(t-60),ticks=30,admitted=1,
                                  observation_only=False,valid_pairs=1,synchronized_pairs=1)
        self.assertEqual(p.attribute([(original,t)])['recovered'],1)

    def test_revision_and_publication_bound_when_present(self):
        from polyarb.util import digest
        original,t=fact(0,('a','b','events:7','push'))
        for offset in (-2,1,0):
            r=copy.deepcopy(original)
            r['published_at']=utc(t+offset)
            r['revision_id']=digest(r)
            if offset:
                with self.subTest(offset=offset),self.assertRaises(Blocked):
                    p.attribute([(r,t)])
            else:
                self.assertEqual(p.attribute([(r,t)])['recovered'],1)
                r['checks'][0][:2]=['b','a']
                with self.assertRaises(Blocked):
                    p.attribute([(r,t)])

    def test_same_round_has_witnesses_for_both_first_and_revisit(self):
        r,t=fact(0,('b','a','events:2','rest'),('d','c','events:2','rest'))
        r['survey']['rows'][1][4]=r['checks'][1][3]=True
        r.update(first=1,repeat=1)
        item=p.attribute([(r,t)])['items'][0]
        self.assertEqual(item['witness']['a'],'b')
        self.assertEqual(item['other_source']['a'],'d')
        self.assertTrue(item['other_source']['first_request'])
        later=fact(1,('d','c','events:2','rest'))
        self.assertNotIn('other_source',p.attribute([fact(0,('b','a','events:2','rest')),later])['items'][0])

    def test_resealed_stream_counts_and_covered_duration_must_agree(self):
        from polyarb.util import digest
        original,t=fact(0,('a','b','events:7','push'))
        original['stream'].update(started_at=utc(t-61),ticks=30,admitted=1,frames=42,
            synchronized_pairs=1,valid_pairs=1,positive_pairs=0,observation_only=False,
            observations={'no_positive_size':1,'waiting_for_depth':29})
        for patch in [dict(started_at=utc(t-1)), dict(observations={'waiting_for_depth':30}),
                      dict(observations={'no_positive_size':1}), dict(valid_pairs=2),
                      dict(positive_pairs=1), dict(frames=0), dict(state='no_frames_retry_next_scan'),
                      dict(state='websocket_unavailable'), dict(requested_seconds=0,covered_seconds=0),
                      dict(ticks=1,observations={'no_positive_size':1}),dict(synchronized_pairs=2),
                      dict(ticks=0), dict(recovered_by_reason={'changed_rules':1})]:
            with self.subTest(patch=patch):
                r=copy.deepcopy(original)
                r['stream'].update(patch)
                if 'recovered_by_reason' in patch:
                    r['survey']['recovered'][0][-1]='changed_rules'
                r['published_at']=utc(t)
                r['revision_id']=digest(r)
                with self.assertRaises(Blocked):
                    p.attribute([(r,t)])
        self.assertEqual(p.attribute([(original,t)])['recovered'],1)
