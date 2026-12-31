from unittest import TestCase

from polyarb.clause_bridges import clause_candidates, outcome_clause, select_events, title_terms
from polyarb.markets import rule_hash
from scripts.compare_rule_bridges import checked_triage


class ClauseBridges(TestCase):
    def market(self, mid, event, title, rule):
        return dict(id=mid,events=[{'id':event}],question=title,description=rule,
                    endDate='2027-03-31T00:00:00Z')

    def test_selects_shared_operative_terms_without_shared_title_words(self):
        body='This market resolves to “Yes” if the Republic of Aster ratifies the trade protocol. Otherwise, it resolves to “No”.'
        lhs=self.market('10','101','Will diplomatic credentials be signed by March?',body)
        rhs=self.market('20','201','Does Aster conclude accession talks before spring?',
            body.replace('trade protocol.','trade protocol and deposits its accession instrument.'))
        outside=self.market('30','301','Is a treaty withdrawal announced?',
            'The Republic of Aster ratifies the trade protocol in a historical example. '
            'This market resolves to "Yes" if the Lake Council publishes a final ruling.')
        self.assertFalse(title_terms(lhs)&title_terms(rhs))
        rows=clause_candidates({m['id']:m for m in (lhs,rhs,outside)})
        self.assertEqual([(r['a'],r['b']) for r in rows],[('10','20')])
        self.assertIn('ratifies the trade',rows[0]['shared_phrases'])
        self.assertEqual(rows[0]['title_overlap'],[])
        self.assertNotIn('otherwise',outcome_clause(body).lower())

    def test_same_event_pair_and_reused_families_do_not_consume_new_slots(self):
        by_id={'10':self.market('10','1','',''), '11':self.market('11','1','',''),
               '20':self.market('20','2','',''), '30':self.market('30','3','',''),
               '40':self.market('40','4','',''), '50':self.market('50','5','','')}
        proposals=[dict(a=a,b=b) for a,b in (('10','11'),('10','20'),('11','30'),('40','50'))]
        self.assertEqual(select_events(proposals,by_id,2),
                         [dict(a='10',b='20'),dict(a='40',b='50')])

    def test_frozen_counterexample_requires_a_true_and_b_false_and_exact_version(self):
        markets={'1':self.market('1','20','One','First rule'),
                 '2':self.market('2','30','Two','Second rule')}
        catalog=dict(at=1,rules=markets)
        report=dict(arms={'control':{'rows':[dict(a='1',b='2')]}})
        witness=dict(antecedent='1',consequent='2',outcomes={'1':True,'2':False},scenario='A only.')
        receipts=[dict(market_id=mid,excerpt=m['description'],rule_hash=rule_hash(m)) for mid,m in markets.items()]
        case=dict(pair=['1','2'],evidence=receipts,witnesses=[witness],finding='Different rule.',open_question='')
        notes=dict(kind='developer_frozen_rule_triage',observed_at='1970-01-01T00:01:00Z',cases=[case])
        self.assertEqual(checked_triage(catalog,report,notes)['1','2']['witnesses'][0]['paired_payout'],0)
        witness['outcomes']['2']=True
        with self.assertRaisesRegex(ValueError,'counterexample outcomes'):
            checked_triage(catalog,report,notes)
        witness['outcomes']['2']=False
        markets['2']['description']='Updated rule'
        with self.assertRaisesRegex(ValueError,'no longer matches'):
            checked_triage(catalog,report,notes)
