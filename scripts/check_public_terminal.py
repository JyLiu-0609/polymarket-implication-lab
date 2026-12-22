"""Read only the disclosed, closed sample from Gamma and CLOB. Never post a simulated credit."""
import json
import sys
from pathlib import Path

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from polyarb.http import Http
from polyarb.markets import MarketClient
from polyarb.settlement import observe
from polyarb.util import load_config, Blocked, digest

sample=json.loads((root/'docs/acceptance/M3-public.json').read_text())
cfg=dict(load_config(),retries=1)
client=MarketClient(Http(cfg),None,cfg)
m=client.refresh(sample['id'])
if m['conditionId']!=sample['condition']:
    raise Blocked('different_condition')
record=observe(client,m)
if record['issue'] or record['yes']!=1:
    raise Blocked(record['issue'] or 'changed_terminal_outcome')
print('PASS',sample['id'],'Gamma resolved + CLOB Yes + empty clarification page')
print('CLOB response unchanged:',digest(record['clob'])==sample['clob_sha256'])
