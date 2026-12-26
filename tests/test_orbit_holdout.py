import json
from pathlib import Path
import unittest

from polyarb.util import digest
from scripts.check_orbit_holdout import readiness


class HoldoutReadinessTests(unittest.TestCase):
    def test_prior_event_excludes_sibling_market_pairs_known_only_to_study(self):
        root=Path(__file__).resolve().parents[1]
        b=json.loads((root/'data/v1_rule_cases.json').read_text())['markets'][0]
        a=dict(b,id='8000001',question='Will US unemployment reach at least 5.5% in 2026?',
               groupItemTitle='5.5%')
        data=dict(at=1798190000.,prev=[],excluded=[],rules={m['id']:m for m in (a,b)})
        key=digest(data)
        unrelated=dict(study='control',cases=[dict(event='15515',pair=['12','13'])])
        prior=dict(study='older labor pilot',cases=[dict(event='138976',pair=['18','19'])])
        self.assertEqual(readiness(data,key,[unrelated])['counts']['eligible_to_consider_for_freeze'],1)
        checked=readiness(data,key,[prior])
        self.assertEqual(checked['counts']['eligible_to_consider_for_freeze'],0)
        self.assertEqual(checked['counts']['in_prior_study'],1)
        self.assertEqual(checked['books_requested'],0)
        with self.assertRaisesRegex(ValueError,'frozen input'):
            readiness(data,'0'*64,[prior])

    def report_fixture(self):
        root=Path(__file__).resolve().parents[1]
        base=json.loads((root/'data/v1_rule_cases.json').read_text())['markets'][0]
        high=dict(base,id='8000001',question='Will US unemployment reach at least 5.5% in 2026?',
                  groupItemTitle='5.5%')
        previous=dict(base,id='80',question='A different cutoff from the same event.')
        data=dict(at=1798190000.,prev=[],excluded=[],rules={m['id']:m for m in (base,high,previous)})
        plan=dict(study='control',cases=[dict(event='1500',pair=['12','13'])])
        report=dict(strata=[dict(pair=['80','80'],stats={'observations':15})])
        return data,plan,report

    def test_older_result_excludes_a_sibling_even_when_not_in_collector_or_s1(self):
        data,plan,report=self.report_fixture()
        before=readiness(data,digest(data),[plan])
        self.assertEqual(before['counts']['eligible_to_consider_for_freeze'],1)
        checked=readiness(data,digest(data),[plan],prior_reports=[('earlier observations',report)])
        self.assertEqual(checked['counts']['in_prior_study'],1)
        self.assertEqual(checked['counts']['eligible_to_consider_for_freeze'],0)
        self.assertEqual(checked['prior_report_coverage']['events'],['138976'])

    def test_zero_observations_do_not_create_a_quote_and_unknowns_fail_the_strict_check(self):
        data,plan,report=self.report_fixture()
        report['strata'][0]['stats']['observations']=0
        out=readiness(data,digest(data),[plan],prior_reports=[('earlier observations',report)])
        self.assertEqual(out['counts']['eligible_to_consider_for_freeze'],1)
        report['strata']=[dict(pair=['91','92'],stats={'observations':2})]
        out=readiness(data,digest(data),[plan],prior_reports=[('earlier observations',report)])
        self.assertEqual(out['prior_report_coverage']['unmapped_market_ids'],['91','92'])
        with self.assertRaisesRegex(ValueError,'unmapped'):
            readiness(data,digest(data),[plan],prior_reports=[('earlier observations',report)],strict_history=True)

    def test_archived_market_evidence_reconciles_eviction_and_checks_timestamps(self):
        data,plan,report=self.report_fixture()
        report['strata']=[dict(pair=['91','92'],stats={'observations':2})]
        fields=dict(events=[{'id':'138976'}])
        receipt=dict(received_at='2026-12-25T07:00:00Z',
                     markets={'91':dict(fields,id='91'),'92':dict(fields,id='92')})
        archives=[('study/metadata.ndjson',[receipt])]
        args=dict(prior_reports=[('earlier observations',report)],prior_metadata=archives,strict_history=True)
        out=readiness(data,digest(data),[plan],**args)
        self.assertEqual(out['counts']['in_prior_study'],1)
        self.assertEqual(out['prior_report_coverage']['unmapped_market_ids'],[])
        receipt['received_at']='2027-01-01T00:00:00Z'
        with self.assertRaisesRegex(ValueError,'after the candidate cutoff'):
            readiness(data,digest(data),[plan],**args)

    def test_saved_workbench_uses_quote_attempt_not_rule_only_or_saved_fill(self):
        from scripts.check_orbit_holdout import workbench_observations

        t='2026-12-25T10:00:00Z'
        actual=dict(id='1'*32,a='12',b='12',started_at=t,finished_at=t,decided_at=t,
                    records=[None,None],reason='book_unavailable',source='live_public_market_metadata_and_books',
                    markets={'12':{'id':'12','events':[{'id':'99'}]}})
        rules=dict(actual,id='2'*32,a='12',b='13',records=[],rules_only=True,
                   source='live_public_market_metadata',decided_at=None)
        report,archive=workbench_observations([actual,rules],1798196400)
        self.assertEqual(report['strata'],[dict(pair=['12','12'],stats={'observations':1})])
        self.assertEqual(archive,[dict(received_at=t,markets=actual['markets'])])
        self.assertEqual(workbench_observations([actual],1798100000),({'strata':[]},[]))

    def test_control_exposure_excludes_sibling_under_explicit_anchor(self):
        from scripts.check_orbit_holdout import review_candidates

        now='2026-12-25T15:48:00Z'
        source=dict(strata=[dict(pair=['81','81'],stats={'observations':30})])
        rows=[dict(received_at='2026-12-25T15:15:00Z',markets={
            '81':dict(id='81',events=[{'id':'51'}])})]
        a=dict(id='71',events=[{'id':'50'}])
        b=dict(id='72',events=[{'id':'50'}])
        receipt=dict(id='a'*32,a='71',b='72',finished_at='2026-12-25T15:40:00Z',
            review=dict(status='needs_review',reason='common_deadline'),markets={'71':a,'72':b})
        case=dict(name='one common subject',topic='economy',pair=['71','72'],
                 equivalent_events=['50','51'],study=receipt['id'])
        result=review_candidates([(case,receipt)],{},now,
            [('native_control',source)],[('native_control',rows)],set())
        self.assertEqual(result['candidates'][0]['history'],'prior_same_market_control')
        self.assertFalse(result['candidates'][0]['eligible_for_pricing_trial'])
        self.assertEqual(result['counts']['history_clear_pending_review'],0)

    def test_unresolved_quote_history_prevents_novelty_claim(self):
        from scripts.check_orbit_holdout import review_candidates

        receipt=dict(id='a'*32,a='71',b='72',finished_at='2026-12-25T15:40:00Z',
            review=dict(status='needs_review',reason='common_deadline'),markets={
             mid:dict(id=mid,events=[{'id':'50'}]) for mid in ('71','72')})
        case=dict(name='one common subject',topic='economy',pair=['71','72'],
                 equivalent_events=['50'],study=receipt['id'])
        result=review_candidates([(case,receipt)],{},'2026-12-25T15:48:00Z',
            [('unmapped',dict(strata=[dict(pair=['81','82'],stats={'observations':1})]))],[],set())
        self.assertEqual(result['candidates'][0]['history'],'incomplete_history_mapping')
        self.assertEqual(result['counts']['history_clear_pending_review'],0)

    def test_overlapping_economic_anchors_are_rejected_even_with_distinct_pairs(self):
        from scripts.check_orbit_holdout import review_candidates

        cases=[]
        for n,(a,b) in enumerate((('71','72'),('73','74')),1):
            markets={mid:dict(id=mid,events=[{'id':str(n)}]) for mid in (a,b)}
            receipt=dict(id=str(n)*32,a=a,b=b,finished_at='2026-12-25T15:40:00Z',markets=markets)
            cases.append((dict(name=str(n),topic='economy',pair=[a,b],
                               equivalent_events=['1','2'],study=receipt['id']),receipt))
        with self.assertRaisesRegex(ValueError,'repeats a declared event family'):
            review_candidates(cases,{},'2026-12-25T15:48:00Z',[],[],set())

    def test_declared_history_stays_fixed_when_another_preview_is_created(self):
        from tempfile import TemporaryDirectory
        from scripts.check_orbit_holdout import scoped_histories

        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            a=root/'known'/'workbench.sqlite3'
            b=root/'new'/'workbench.sqlite3'
            for path in (a,b):
                path.parent.mkdir()
                path.touch()
            declared='known/workbench.sqlite3'
            self.assertEqual(scoped_histories(root,[declared]),{declared:a})
            for keys in ([declared,declared],['../workbench.sqlite3'],['missing/workbench.sqlite3']):
                with self.assertRaises(ValueError):
                    scoped_histories(root,keys)
