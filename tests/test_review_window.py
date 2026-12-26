import unittest
from polyarb.util import Blocked,digest,utc
from polyarb.review_window import assign, checked, compare, totals


def fixture():
    c=dict(a='a',b='b',family='events:3',decision='proven',status='no_positive_size',
           rule_hash_a='ha',rule_hash_b='hb',transient=True,origin='live',first_quote=False)
    c['queue_key']=digest([c['a'],c['b'],'ha','hb'])
    r=dict(id='one',mode='LIVE_PUBLIC_DATA_PAPER_ONLY',started_at=utc(1),finished_at=utc(2),
           coverage=dict(baselines=0,semantic_pairs_reviewed=1,transient_reviews=1),
           review_counts={'proven':1},positive_snapshot_quotes=0,candidates=[c],
           quote_attempts=1,valid_quotes=1)
    return dict(id='one',started=utc(1),at=utc(2),published=3,checks=[
        ['a','b','events:3',False,'no_positive_size']],first=0,repeat=1,valid=1,run=r)


class ReviewWindowTests(unittest.TestCase):
    def test_linked_run_and_no_price_claim_from_deferred_review(self):
        x=fixture()
        out=checked(x)
        self.assertEqual(out[0][-1],'repeat_priced')
        self.assertEqual(totals(out+out)['temporary_versions'],1)
        c=x['run']['candidates'][0]
        c.pop('first_quote')
        c['status']='deferred_by_book_budget'
        x.update(checks=[],valid=0,repeat=0)
        x['run'].update(quote_attempts=0,valid_quotes=0)
        self.assertEqual(checked(x)[0][-1],'unrequested')
        c['status']='no_positive_size'
        with self.assertRaises(Blocked):
            checked(x)

    def test_invalid_links_fail_without_printing_zero(self):
        for edit in (lambda x:x.update(run=None),
                     lambda x:x.update(started=utc(4)),
                     lambda x:x['run'].update(mode='SYNTHETIC_DEMO'),
                     lambda x:x['run']['candidates'][0].update(proof_withdrawn=True),
                     lambda x:x['run']['candidates'][0].update(rule_hash_a='b'),
                     lambda x:x['run']['candidates'][0].update(decision='rejected'),
                     lambda x:x['checks'][0].reverse(),
                     lambda x:x['run']['coverage'].update(transient_reviews=0),
                     lambda x:x['run'].update(valid_quotes=0)):
            r=fixture()
            edit(r)
            with self.assertRaises(Blocked):
                checked(r)

    def test_different_versions_one_pair_and_unknown_groups(self):
        data=totals([[1,1,None,True,True,'unrequested'],[2,1,3,True,False,'unrequested']])
        self.assertEqual([data[k] for k in ('pairs','versions','unknown_groups','proved_groups','unrequested')],
                         [1,2,1,0,2])

    def test_keep_prefix_and_choose_without_outcomes(self):
        pool=[[k,k,1 if k<48 else k,False,False,'unrequested'] for k in range(80)]
        modified=[[k,p,g,True,True,'first_priced'] for k,p,g,*_ in pool]
        expected=list(range(24))+list(range(48,72))
        for items in (pool,modified):
            self.assertEqual([x[0] for x in assign(items,set(),set(),True)],expected)
        self.assertEqual([x[0] for x in assign(pool,set(),{48,49},True)][24:26],[50,51])
        # A changed outcome on future rows never enters the key or group histories.
        self.assertEqual(compare([pool,pool])['diverse']['groups'],compare([modified,pool])['diverse']['groups'])
        self.assertEqual(compare([pool])['recorded']['reviews'],48)
        self.assertEqual(compare([pool[:4]])['diverse']['reviews'],4)

    def test_loss_and_gain_are_not_netted(self):
        pool=[[i,i,2,False,False,'unrequested'] for i in range(50)]
        pool[26]=[26,26,2,False,True,'first_priced']
        pool[48]=[48,48,3,False,True,'unrequested']
        pool[49]=[49,49,4,False,False,'unrequested']
        r=compare([pool])
        self.assertEqual((r['proof_groups_gained'],r['proof_groups_lost']),(1,0))
        pool[26],pool[47]=pool[47],pool[26]
        r=compare([pool])
        self.assertEqual((r['proof_groups_gained'],r['proof_groups_lost']),(1,1))
        self.assertEqual(r['recorded']['priced'],1)
        self.assertEqual(r['diverse']['priced'],0)
        trace={}
        self.assertEqual(compare([pool],trace),r)
        self.assertEqual(trace[(0,48)],'gain')
        self.assertEqual(trace[(0,26)],'lost')
        self.assertNotIn((0,49),trace)

    def test_entire_group_pending_requires_every_visit_lacking_a_slot(self):
        from polyarb.review_window import pending_groups
        a=[1,1,10,False,False,'unrequested']
        b=[2,2,20,False,False,'unrequested']
        c=[3,3,None,False,False,'unrequested']
        d=[4,4,20,False,True,'repeat_priced']
        stats,groups=pending_groups([[a,b],[a,c,d]],[[0,1],[0,1]])
        self.assertEqual(groups,{10})
        self.assertEqual(stats,dict(visits=4,versions=3,groups=2,only_groups=1,only_versions=1))
        self.assertEqual(pending_groups([[a],[a]],[[0],[]])[1],set())
        for bad in ([], [[-1]], [[0,0]], [[1]], [[False]]):
            with self.assertRaises(Blocked):
                pending_groups([[a]],bad)
        with self.assertRaises(Blocked):
            pending_groups([[d]],[[0]])

    def test_fixed_cohort_projection_is_verifiable(self):
        import json
        from scripts.replay_review_allocation import REPORT, verify
        data=json.loads(REPORT.read_text())
        verify(data)
        for change in ('time','key','price','totals','plan'):
            with self.subTest(change=change), self.assertRaises(Blocked):
                x=json.loads(REPORT.read_text())
                group=x['later']
                record=group['rows'][0]
                if change=='time':
                    record['start']=x['first']['rows'][-1]['start']
                elif change=='key':
                    record['items'][1][0]=record['items'][0][0]
                elif change=='price':
                    row=next(a for a in record['items'] if not a[4])
                    row[5]='first_priced'
                elif change=='totals':
                    group['results']['recorded']['priced']+=1
                else:
                    x['plan']['budget']='changed'
                verify(x)
