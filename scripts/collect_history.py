from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from polyarb.util import load_config
from polyarb.store import Store
from polyarb.http import Http
from polyarb.markets import MarketClient
from polyarb.history import collect
s=Store();c=load_config();h=Http(c,s);m=MarketClient(h,s,c)
a,b=m.refresh('701496'),m.refresh('1345531')
s.put('history_market','701496',a);s.put('history_market','1345531',b)
r=collect(h,s,a,b)
print(json.dumps({k:v for k,v in r.items() if k not in ('parts','daily')},indent=2))
