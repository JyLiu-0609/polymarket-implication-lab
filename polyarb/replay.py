"""Recalculate small saved REAL captures with their original decision-time evidence."""
import json
from .util import ROOT,RESOURCES,Blocked,dec
from .pricing import Book,quote
from .markets import rule_hash

def replay(path=None):
    path=path or (ROOT/'data/live_samples.json' if (ROOT/'data/live_samples.json').exists() else RESOURCES/'live_samples.json')
    samples=json.loads(path.read_text())['samples']
    result=[]
    for s in samples:
        a,b=s['a'],s['b'];ra,rb=s['book_a'],s['book_b']
        if rule_hash(a)!=s['review']['rule_hash_a'] or rule_hash(b)!=s['review']['rule_hash_b'] or s['review']['status']!='proven':
            raise Blocked('saved_review_hash_mismatch')
        ba,bb=Book.parse(ra,a,'no'),Book.parse(rb,b,'yes')
        q=quote(a,b,ba,bb,dec(s['quantity']),max(ra['received_at'],rb['received_at']),s['config'])
        if q['net_floor']!=dec(s['expected_net_floor']):
            raise Blocked('saved_quote_does_not_reproduce')
        result.append({'label':'HISTORICAL_REAL_CAPTURE_NOT_CURRENT_QUOTE','a':a['id'],'b':b['id'],
                       'quantity':q['quantity'],'spend':q['spend'],'buffer':q['buffer'],'net_floor':q['net_floor'],
                       'captured_at':s['captured_at'],'reproduced':True})
    return result
