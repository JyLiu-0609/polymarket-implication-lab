"""Fixed synthetic evidence. Never a source of live profitability claims."""
import copy
import json
from .util import ROOT,RESOURCES,digest

DEMO_NOW=1796486400.0  # 2026-12-05 16:00 UTC; logical clock, never rebased

def fixtures():
    legacy=json.loads((RESOURCES/'legacy_markets.json').read_text())['markets']
    originals={str(m['id']):m for m in legacy}
    high=copy.deepcopy(originals['701491']);low=copy.deepcopy(originals['701496'])
    for m,suffix in [(high,'150'),(low,'100')]:
        m.update(id='demo-'+suffix,conditionId='demo-condition-'+suffix,
                 clobTokenIds=json.dumps(['demo-'+suffix+'-yes','demo-'+suffix+'-no']),
                 feesEnabled=True,feeSchedule={'exponent':1,'rate':'.01','takerOnly':True},
                 orderMinSize='5',orderPriceMinTickSize='.01',_source='SYNTHETIC FIXTURE; not a listed instrument')
        m['events']=[{'id':'demo-btc','title':'Synthetic threshold ladder'}]
    return legacy+[high,low]

class DemoClient:
    def __init__(self,store):
        self.store=store;self.clock=DEMO_NOW;self.calls=0
    def catalog(self,run,force=False):
        return {'markets':fixtures(),'pages':[],'errors':[],'finished_at':'2026-12-05T16:00:00+00:00',
                'scope':'11 historical metadata cases plus 2 synthetic instruments; ALL quotes synthetic',
                'whole_market_coverage':False}
    def refresh(self,mid):
        return next(m for m in fixtures() if str(m['id'])==mid)
    def books(self,tokens):
        self.calls+=1;self.clock=DEMO_NOW+self.calls*.5
        records={};errors={}
        for tid in tokens:
            if tid not in ('demo-150-no','demo-100-yes'):
                errors[tid]='fixed_demo_has_no_book_for_this_token';continue
            # Later sample changes leg 2: lenient can take 20; conservative takes
            # 10 at the original limit and leaves explicit, marked exposure.
            p='.35' if tid=='demo-150-no' else '.55'
            size='80' if tid=='demo-150-no' else ('80' if self.calls<=2 else '20')
            raw={'asset_id':tid,'market':'demo-condition-'+('150' if '150' in tid else '100'),
                 'timestamp':str(int(self.clock*1000)),'asks':[{'price':'.90','size':'100'},{'price':p,'size':size}],
                 'bids':[{'price':'.33' if '150' in tid else '.53','size':'100'}],
                 'min_order_size':'5','tick_size':'.01','neg_risk':False,'hash':digest([tid,self.calls])}
            rec={'raw':raw,'sent_at':self.clock-.05,'received_at':self.clock,'origin':'synthetic','source':'fixed_demo', 'method':'fixture replay'}
            rec['snapshot_id']=self.store.evidence('book',rec);records[tid]=rec
        return records,errors
