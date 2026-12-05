"""Curate small public delivery facts; never export local credentials or bulk catalogs."""
from pathlib import Path
import json,hashlib,zipfile,sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from polyarb.store import Store
from polyarb.markets import RULE_FIELDS
from polyarb.util import ROOT,atomic_json,utc
s=Store(ROOT/'runtime');runs=sorted(s.all('run',100),key=lambda r:r['started_at'])
fields=['id','mode','started_at','finished_at','duration_seconds','catalog_count','eligible_count','excluded','coverage','scope','catalog_at','whole_market_coverage','catalog_errors','review_counts','quote_attempts','valid_quotes','positive_snapshot_quotes','quote_reasons','latest_valid_pair_at','trades_this_run','execution_errors','ai']
summary={'captured_runs':[{k:r.get(k) for k in fields} for r in runs],
         'total_scanning_seconds':round(sum(r['duration_seconds'] for r in runs),3),
         'book_pair_attempts':sum(r['quote_attempts'] for r in runs),'valid_pair_observations':sum(r['valid_quotes'] for r in runs),
         'positive_observations':sum(r['positive_snapshot_quotes'] for r in runs),
         'unique_catalog_ids':len({mid for r in runs for mid in s.get('run_markets',r['id'],{})}),
         'notice':'Short prospective sample; repeated catalogs and candidate observations are not independent opportunities.'}
atomic_json(ROOT/'data/run_summary.json',summary)
choices=[];seen=set()
for r in reversed(runs):
 for c in r['candidates']:
  pair=(c['a'],c['b'])
  if c.get('curve') and pair not in seen:
   choices.append((r,c));seen.add(pair)
choices.sort(key=lambda rc:rc[1]['a']==rc[1]['b'])
def public_market(m):
 fields=set(RULE_FIELDS)|{'active','closed','acceptingOrders','tradingEligible','orderMinSize','feesEnabled','feeSchedule','_source','_fetched_at','slug'}
 return {k:v for k,v in m.items() if k in fields}
samples=[]
for r,c in choices[:3]:
 ms=s.get('run_markets',r['id'])
 samples.append({'label':'HISTORICAL_CAPTURE_NOT_LIVE','run':r['id'],'captured_at':r['finished_at'],
                 'a':public_market(ms[c['a']]),'b':public_market(ms[c['b']]),'review':c['review'],'config':r['config'],
                 'quantity':c['curve']['best']['quantity'],'expected_net_floor':c['curve']['best']['net_floor'],
                 'book_a':s.get('book',c['book_ids'][0]),'book_b':s.get('book',c['book_ids'][1])})
bundle={'label':'SAVED_REAL_PUBLIC_DATA_NOT_CURRENT_QUOTES','samples':samples}
atomic_json(ROOT/'data/live_samples.json',bundle)
atomic_json(ROOT/'polyarb/resources/live_samples.json',bundle)
trades=s.trades()
# Keep full trace for the first real-data diagnostic pair, two independent assumptions.
selected_runs=[]
if trades:
 selected_runs.append(min((t['plan']['run'] for t in trades),key=lambda rid:s.get('run',rid)['started_at']))
 selected_runs += list(dict.fromkeys(t['plan']['run'] for t in trades if float(t['unhedged_shares'])>0))[:1]
selected=[t for t in trades if t['plan']['run'] in selected_runs]
book_ids={t[k] for t in selected for k in ('execution_snapshot_a','execution_snapshot_b') if t.get(k)}
atomic_json(ROOT/'data/paper_live_example.json',{'label':'PAPER_FILLS_ON_REAL_DATA_NOT_REAL_TRADES','runs':selected_runs,
            'trades':selected,'timelines':{rid:s.timeline(rid) for rid in selected_runs},
            'execution_books':{key:s.get('book',key) for key in book_ids},'accounts_at_export':s.accounts()})
cert=s.get('history','btc-extra-window')
if cert:
 cert={**cert,'verified_local_raw':False,'public_certificate_only':True,
       'notice':'Delivery locally verified raw chunks; this compact publication is not itself a local raw-data proof. Run history to reproduce.'}
 atomic_json(ROOT/'data/btc_history_certificate.json',cert)
provenance=[]
for name in ['Semantic_Arbitrage_Lab_v0_1.zip','Polymarket_Arbitrage_Lab_v0_4.zip','Polymarket_Arbitrage_Lab_v0_3.zip','Polymarket_Arbitrage_Lab_v0_2.zip']:
 p=Path.home()/'Downloads'/name
 if p.exists():
  provenance.append({'file':name,'archive_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'archive_bytes':p.stat().st_size,
                     'entries':len(zipfile.ZipFile(p).infolist())})
atomic_json(ROOT/'data/provenance.json',{'archives':provenance,'legacy_verified_counts':{'markets':2086,'retrieval_candidates':500,'reviews':7},
                                      'v0_7_found':False,'bulk_archives_republished':False,'checked_at':utc()})
print(json.dumps({k:v for k,v in summary.items() if k!='captured_runs'},indent=2))
print('Replay samples:',[(x['a']['id'],x['b']['id'],x['expected_net_floor']) for x in samples])
