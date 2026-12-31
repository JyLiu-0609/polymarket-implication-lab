"""A slot is not a certified direction or a quote."""
from pathlib import Path
import tempfile
import time
import unittest

from polyarb.market_catalog import connection, save
from polyarb.util import Blocked, load_config, utc
from test_market_catalog import market


class DomainOutcomes(unittest.TestCase):
    def test_both_orders_and_repeated_curve(self):
        from polyarb.domain_outcomes import counts
        def row(a,b,subject,label):
            return dict(a=a,b=b,subject=subject,events=[a],known=subject=='curve',
                        topic=label,verdict='needs_review',clarifications=False)
        rows=[row('1','2','curve','rates'),row('3','4','curve','rates'),row('5','6','other','unknown')]
        data=counts(rows)
        self.assertEqual((data['groups'],data['subjects'],data['outside_prior']),(3,2,1))
        self.assertEqual((data['unknown'],data['topics'],data['without_checks']),(3,1,3))
        self.assertIsNone(data['priced'])
        with self.assertRaises(Blocked):counts(rows+[row('2','1','x','x')])

    def test_positive_negative_unknown_and_missing_clarifications(self):
        from polyarb.domain_outcomes import counts
        rows=[dict(a=str(i),b=str(i+10),subject=str(i),events=[str(i)],known=False,
                   topic='test',verdict=x,clarifications=(i==1))
              for i,x in enumerate(('proven','rejected','needs_review'))]
        data=counts(rows)
        self.assertEqual((data['proven'],data['rejected'],data['unknown']),(1,1,1))
        self.assertEqual(data['without_checks'],2)
        self.assertIsNone(data['priced'])

    def test_substituted_record_or_later_copy_is_not_a_match(self):
        from polyarb.domain_outcomes import pin, linked
        now=time.time()
        m=dict(market(1,'Title'),_fetched_at=utc(now))
        with tempfile.TemporaryDirectory() as d,connection(Path(d)/'fixture.db') as db:
            def store(x):
                save(db,[x],load_config(),now,time.time(),'test')
            fingerprint=pin(m)
            self.assertEqual(linked(db,'1',fingerprint)[0],'missing')
            store(m)
            self.assertEqual(linked(db,'1',fingerprint)[0],'exact')
            for k,v in [('groupItemTitle','new'),('description','new'),('events',[dict(id='66')]),
                        ('_fetched_at',utc(now+30)),('clarifications',[{}])]:
                store(dict(m,**{k:v}))
                self.assertEqual(linked(db,'1',fingerprint),('different',None))

    def test_archived_hand_off_requires_two_exact_rules(self):
        from polyarb.domain_outcomes import study
        with tempfile.TemporaryDirectory() as d,connection(Path(d)/'empty.db') as db:
            data=study(db)
            self.assertEqual(len(data['rows']),18)
            self.assertTrue(all(t['states']==['missing','missing'] and not t.get('markets') for t in data['rows']))
            self.assertEqual(data['arms']['portfolio']['slots'],12)
            self.assertEqual(data['arms']['ordinary']['slots'],12)
            self.assertEqual(data['funnel']['retained'],1144)

    def test_replayed_selections_and_version_evidence_cannot_be_replaced(self):
        import json
        from unittest.mock import patch
        from polyarb import domain_outcomes
        from polyarb.util import RESOURCES
        from scripts.replay_domain_outcomes import audit
        with tempfile.TemporaryDirectory() as d,connection(Path(d)/'fixture.db') as db:
            local=Path(d)
            name='domain_outcomes.json'
            data=json.loads((RESOURCES/name).read_text())
            self.assertEqual(data['funnel']['negative_risk_unknown'],10)
            self.assertEqual(sum(len(r['slots'])==2 for r in data['rows']),6)
            self.assertEqual(sum(len(r['pins']) for r in data['rows']),36)
            data['rows'][0]['verdict']='proven'
            (local/name).write_text(json.dumps(data))
            with patch.object(domain_outcomes,'RESOURCES',local), self.assertRaisesRegex(Blocked,'domain_receipt_mismatch'):
                domain_outcomes.study(db)
            (local/'replay-plan.json').write_text('{"budget":{"placement_slots_per_pass":5}}')
            with self.assertRaisesRegex(Blocked,'different_domain_evidence'):
                audit(local)
