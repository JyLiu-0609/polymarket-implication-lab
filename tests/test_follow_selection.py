"""Selection tests use fixtures only. They never create or promote a quote."""
import json
import tempfile
import unittest

from polyarb.markets import rule_hash
from polyarb.observation_window import first_clock, follow_selection
from polyarb.store import Store
from polyarb.util import ROOT, load_config, utc


def row(i,age,hit=False):
    status='no_positive_size' if hit else 'asynchronous_books'
    return dict(id=str(i),initial='stale_book',observations=[status]*30,priced_ticks=[1] if hit else [],
                clock=None if age is None else dict(age=age,interval=[12,13],stale=True,exchange=True,arrival=False,slow=False))


class SelectionTests(unittest.TestCase):
    def test_select_before_outcomes_and_keep_unknown_age(self):
        rows=[row(i,x) for i,x in enumerate([None,5,4,12,2,5])]
        rows.append(dict(row(6,1),observations=None,priced_ticks=None))
        rows.append(dict(row(7,0),initial='no_positive_size'))
        before=follow_selection(rows)
        self.assertEqual(before['ordered'],[0,1,2,3])
        self.assertEqual(before['freshest'],[4,2,1,5])
        self.assertEqual((before['eligible'],before['unobserved'],before['clock_missing']),(6,1,1))
        rows[0]=row(0,None,True)
        self.assertEqual(before,follow_selection(rows))
        self.assertEqual(follow_selection(rows[:2])['freshest'],[1,0])

    def test_same_clock_interval_is_not_five_requests_and_gates_overlap(self):
        rows=[row(i,45) for i in range(5)]
        rows[1]['clock'].update(slow=True)
        rows[2]['clock'].update(interval=None,slow=None)
        r=follow_selection(rows)
        self.assertEqual((r['intervals'],r['shared_pairs']),(1,4))
        self.assertEqual((r['slow'],r['latency_unknown'],r['stale_and_exchange']),(1,1,5))
        rows[1]['clock'].update(interval=[12,13.000001])
        self.assertEqual(follow_selection(rows)['intervals'],2)
        self.assertIsNone(follow_selection([row(1,None)])['intervals'])
        self.assertEqual(follow_selection([])['freshest'],[])

    def test_original_book_time_bounds_and_binding(self):
        case=json.loads((ROOT/'data/timing_trial.json').read_text())['examples'][0]
        a,b=case['markets']
        markets={m['id']:m for m in (a,b)}
        left,right=case['books']
        for raw,ts in zip((left,right),(70,72)):
            raw.update(sent_at=100,received_at=101)
            raw['raw']['timestamp']=ts
        with tempfile.TemporaryDirectory() as path:
            v=Store(path)
            review=dict(status='proven',rule_hash_a=rule_hash(a),rule_hash_b=rule_hash(b))
            c=dict(a=a['id'],b=b['id'],review=review,constraint_ids=[v.evidence('book',x) for x in (left,right)])
            run=dict(started_at=utc(99),finished_at=utc(102),config=load_config())
            run['config'].update(max_book_age_seconds=30,max_book_skew_seconds=2)
            x=first_clock(v,run,c,markets)
            self.assertEqual((x['age'],x['interval'],x['stale'],x['exchange']),(31,[100,101],False,False))
            for change in (dict(finished_at=utc(100)),dict(started_at=utc(101))):
                self.assertIsNone(first_clock(v,dict(run,**change),c,markets))
            for change in (dict(review={}),dict(review=dict(review,rule_hash_a='other')),
                           dict(constraint_ids=c['constraint_ids'][::-1]),dict(constraint_ids=['missing','refs'])):
                self.assertIsNone(first_clock(v,run,dict(c,**change),markets))
            right.update(request_latency_measured=False)
            c['constraint_ids'][1]=v.evidence('book',right)
            x=first_clock(v,run,c,markets)
            self.assertIsNone(x['slow'])
            self.assertIsNone(x['interval'])

    def test_retained_projection_against_four_pair_selection(self):
        p=ROOT/'docs/acceptance/orbit-follow-selection-2026-12-26.json'
        sample=json.loads(p.read_text())
        arms=[[],[]]
        all_rows=[]
        deltas=[]
        shared=0
        for r in sample['rounds']:
            rows=[]
            for values in r['rows']:
                row=dict(zip(sample['columns'],values,strict=True))
                row['clock']={k:row[k] for k in ('age','slow','stale','exchange','arrival')}
                row['clock']['interval']=[row['interval']]
                row['observations']=None if row['priced_ticks'] is None else 'retained'
                rows.append(row)
            all_rows.extend(rows)
            x=follow_selection(rows)
            self.assertEqual(x['intervals'],2)
            self.assertEqual(x['clock_missing']+x['unobserved'],0)
            shared+=len(set(x['ordered'])&set(x['freshest']))
            hits=[]
            for key,arm in zip(('ordered','freshest'),arms):
                subset=[rows[i] for i in x[key]]
                self.assertEqual(len(subset),4)
                arm.extend(subset)
                hits.append(sum(bool(y['priced_ticks']) for y in subset))
            deltas.append(hits[1]-hits[0])
        self.assertEqual((len(all_rows),shared,deltas.count(1),deltas.count(-1)),(96,10,2,1))
        self.assertEqual(sum(r['initial']=='no_positive_size' for r in all_rows),4)
        self.assertEqual(sum(r['final']=='no_positive_size' for r in all_rows),18)
        self.assertFalse(any(r['final']=='positive_conditional_quote' for r in all_rows))
        self.assertEqual(sum(r['matched_cost'] and r['certificate']=='missing_or_mismatched' and
                             r['clarifications']=='not_cleared' for r in all_rows if r['matched_cost']),14)
        total=follow_selection(all_rows)
        self.assertEqual([total[k] for k in ('intervals','stale','exchange','stale_and_exchange','slow','arrival')],
                         [16,76,83,69,0,0])
        for arm,expected in zip(arms,((32,19,3,3),(32,18,4,4))):
            self.assertEqual((len({x['pair'] for x in arm}),len({x['family'] for x in arm}),
                              sum(bool(x['priced_ticks']) for x in arm),sum(x['matched_cost'] is True for x in arm)),expected)
