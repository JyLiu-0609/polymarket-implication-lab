import copy,json,tempfile,unittest
from dataclasses import replace
from pathlib import Path
from polyarb.logic import EventSpec,prove,payoff,deterministic_review,parse_event
from polyarb.util import ROOT,Blocked,epoch,dec
from polyarb.markets import rule_hash,token
from polyarb.history import verify
from polyarb.store import Store

class LogicTests(unittest.TestCase):
    def setUp(self):
        self.a=EventSpec('touch','BTCUSDT','Binance Spot','1m high',20,100,'65000')
        self.b=replace(self.a,start=10,threshold='60000')
    def test_later_high_start_implies_earlier_low(self):
        self.assertEqual(prove(self.a,self.b,25)['status'],'proven')
    def test_reverse_direction_rejected(self):
        self.assertEqual(prove(self.b,self.a,25)['status'],'rejected')
    def test_higher_starts_earlier_requires_history(self):
        a=replace(self.a,start=0)
        self.assertEqual(prove(a,self.b,25)['status'],'needs_evidence')
    def cert(self):
        return {'verified_local_raw':True,'complete':True,'source':'Binance Spot','asset':'BTCUSDT','metric':'1m high',
                'start':0,'end':10,'known_at':24,'max_high':'64999','candle_count':10,'id':'certificate'}
    def test_historical_no_touch_proves_conditional(self):
        self.assertTrue(prove(replace(self.a,start=0),self.b,25,self.cert())['conditional_on_history'])
    def test_historical_high_touch_does_not_prove(self):
        c=self.cert();c['max_high']='65000'
        self.assertEqual(prove(replace(self.a,start=0),self.b,25,c)['status'],'needs_evidence')
    def test_history_with_gap_or_wrong_source_not_proof(self):
        for changes in [{'complete':False},{'start':1},{'end':9},{'source':'Coinbase'},{'known_at':26},{'verified_local_raw':False}]:
            self.assertEqual(prove(replace(self.a,start=0),self.b,25,{**self.cert(),**changes})['status'],'needs_evidence')
    def test_future_extra_interval_cannot_be_certified_by_past(self):
        self.assertEqual(prove(replace(self.a,end=110),self.b,25,self.cert())['status'],'needs_evidence')
    def test_measurement_predicates_are_distinct(self):
        for kind,metric in [('instant','spot'),('close','1m close'),('average','TWAP')]:
            self.assertEqual(prove(self.a,replace(self.b,kind=kind,metric=metric),25)['status'],'rejected')
    def test_instant_same_time_only(self):
        a=replace(self.a,kind='instant',metric='spot');b=replace(self.b,kind='instant',metric='spot',start=20)
        self.assertEqual(prove(a,b,25)['status'],'proven')
        self.assertEqual(prove(a,replace(b,end=101),25)['status'],'rejected')
    def test_strict_boundary(self):
        a=replace(self.a,threshold='60000')
        self.assertEqual(prove(a,replace(self.b,operator='>'),25)['status'],'rejected')
        self.assertEqual(prove(replace(a,operator='>'),self.b,25)['status'],'proven')
    def test_payoff_direction_and_partial_fills(self):
        table=payoff(10,10)
        self.assertEqual(min(r['payout'] for r in table if r['admissible']),10)
        self.assertEqual(next(r['payout'] for r in table if r['A']==1 and r['B']==0),0)
        self.assertEqual(min(r['payout'] for r in payoff(20,7) if r['admissible']),7)
    def test_complete_original_rules_and_createdAt_not_startDate(self):
        ms={m['id']:m for m in json.loads((ROOT/'polyarb/resources/legacy_markets.json').read_text())['markets']}
        a,b=ms['701496'],ms['1345531']
        self.assertEqual(parse_event(b).start,epoch(b['createdAt']))
        self.assertNotEqual(parse_event(b).start,epoch(b['startDate']))
        self.assertEqual(deterministic_review(a,b,1796486400)['status'],'needs_evidence')
        changed=copy.deepcopy(a);changed['description']+='\nEXCEPTION: a closing price overrides the high.'
        self.assertIsNone(parse_event(changed))
    def test_hash_changes_with_title_source_creation_and_clarification(self):
        m={'id':'x','description':'same'}
        for k in ['question','description','resolutionSource','createdAt','clarifications','version']:
            self.assertNotEqual(rule_hash(m),rule_hash({**m,k:'changed'}))

    def test_exact_ethereum_annual_rules_have_a_separate_asset_proof(self):
        from polyarb.logic import ETH_2026_RULES
        cases=json.loads((ROOT/'data/eth_rule_cases.json').read_text());a,b=cases['a'],cases['b']
        self.assertEqual(parse_event(a).asset,'ETHUSDT')
        self.assertEqual(parse_event(a).metric,'1m high')
        self.assertEqual(parse_event(a).start,epoch('2025-11-24T14:00:00-05:00'))
        self.assertEqual(parse_event(a).end,epoch('2027-01-01T00:00:00-05:00'))
        self.assertEqual(deterministic_review(a,b,1797039540)['status'],'proven')
        self.assertEqual(deterministic_review(b,a,1797039540)['status'],'rejected')
        self.assertEqual(prove(parse_event(a),self.b,1797039540)['status'],'rejected')
        for changes in [{'description':ETH_2026_RULES+' EXCEPTION: closing price overrides.'},
                        {'description':ETH_2026_RULES.replace('“High”','“Low”')},
                        {'resolutionSource':'https://other.example/ETH'},
                        {'question':'Will Ethereum reach $10,000 by December 31, 2027?'}]:
            self.assertIsNone(parse_event({**a,**changes}))

    def test_known_rule_context_cannot_silently_authorize_cross_market_buys(self):
        cases=json.loads((ROOT/'data/eth_rule_cases.json').read_text());a,b=cases['a'],cases['b']
        for context in [{'clarifications':[{'text':'The closing price governs.'}]},
                        {'additionalContext':'Only the final close is used.'}]:
            changed={**b,**context}
            self.assertIsNone(parse_event(changed))
            self.assertEqual(deterministic_review(a,changed,1797039540)['status'],'needs_review')
            # A same-condition control remains complementary under its own rules.
            self.assertEqual(deterministic_review(changed,changed,1797039540)['status'],'proven')
    def test_outcome_mapping_and_v2(self):
        m={'version':'v2','outcomes':'["No","Yes"]','positionIds':['100','101']}
        self.assertEqual(token(m,'yes'),'101')
        with self.assertRaises(Blocked):token({**m,'positionIds':['100','100']},'yes')
    def test_shared_team_rule_template_does_not_prove_identical_events(self):
        text='This market will resolve to "Yes" if the listed team clinches a spot in the 2027 NBA Playoffs per the rules of the NBA. Otherwise, the associated market will resolve to "No".'
        a={'id':'2850871','question':'Will the Boston Celtics make the 2027 NBA Playoffs?',
           'description':text,'resolutionSource':'NBA','endDate':'2027-05-15T23:59:00-04:00'}
        b={**a,'id':'2850875','question':'Will the Cleveland Cavaliers make the 2027 NBA Playoffs?'}
        self.assertEqual(deterministic_review(a,b,1797048000)['status'],'needs_review')
        # Celtics qualify and Cavaliers are eliminated: the proposed package pays zero.
        self.assertEqual(next(r['payout'] for r in payoff(10,10,False) if (r['A'],r['B'])==(1,0)),0)
        duplicate={**a,'id':'duplicate'}
        self.assertEqual(deterministic_review(a,duplicate,1797048000)['status'],'proven')
        for missing in ('',None):
            self.assertEqual(deterministic_review({**a,'question':missing},{**duplicate,'question':missing},1797048000)['status'],'needs_review')
    def test_ceasefire_agreement_counterexample(self):
        # Agreement Dec 31, effective Jan 2. A=1, B=0 -> zero payout.
        self.assertEqual(next(r['payout'] for r in payoff(10,10,False) if (r['A'],r['B'])==(1,0)),0)
        # The other direction requires dated-commitment evidence, not just a title.
        ms={m['id']:m for m in json.loads((ROOT/'polyarb/resources/legacy_markets.json').read_text())['markets']}
        self.assertEqual(deterministic_review(ms['2264328'],ms['2243897'],1796486400)['status'],'needs_review')
    def test_timezone_deadlines(self):
        self.assertLess(epoch('2026-12-31T23:59:00+02:00'),epoch('2026-12-31T23:59:00-05:00'))
    def test_certificate_recomputes_coverage_and_peak(self):
        from polyarb.util import digest,atomic_json
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);p=Path(d)/'history';p.mkdir()
            rows=[[0,'1','9','1','1','1',59999]]
            atomic_json(p/'x.json',rows)
            cert={'complete':True,'start':0,'end':60,'candle_count':1,'max_high':'9','parts':[{'file':'x.json','sha256':digest(rows),'start':0}]}
            self.assertTrue(verify(s,cert))
            self.assertFalse(verify(s,{**cert,'max_high':'8'}))
            self.assertFalse(verify(s,{**cert,'end':120}))
            (p/'x.json').write_text('[]');self.assertFalse(verify(s,cert))
