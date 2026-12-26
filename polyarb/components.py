"""Retrieve necessary conditions from enumerated settlement rules, never grant admission."""
from collections import defaultdict
from hashlib import sha256
import json
import re

from .coverage import events
from .market_catalog import market_body, unpack
from .markets import rule_hash
from .util import Blocked, RESOURCES, digest, utc

# Only these public documents were read. Never follow links supplied by a market.
DOCUMENTS=json.loads((RESOURCES/'component_notes.json').read_text())
MAX_SCAN=12000
MAX_LINKS=32


def stamp(m):
    context={k:m.get(k) for k in ('groupItemTitle','voidPolicy','missingDataPolicy',
             'cancellationPolicy','_inline_context','_event_target','sportsMarketType','line')}
    return digest([rule_hash(m),sorted(events(m)),context])


def clauses(text):
    """Accept exactly two logical forms. An unparsed qualification stays unresolved."""
    if not isinstance(text,str) or len(text)>65536:
        return None
    parts=text.translate(str.maketrans('“”','""')).replace('\r\n','\n').split('\n\n',2)
    if len(parts)!=3:
        return None
    opener,body,tail=parts
    match=re.fullmatch(r'This market will resolve to "(Yes|No)" if (all|any) of the following conditions are met [^\n:]{1,200}(?::[^\n]{1,40})?:',opener)
    if not match:
        return None
    op={('Yes','all'):'all',('No','any'):'veto'}.get(match.groups())
    opposite='No' if op=='all' else 'Yes'
    if not op or tail.split('\n',1)[0]!=f'Otherwise, this market will resolve to "{opposite}".':
        return None
    lines=body.split('\n')
    if not 2<=len(lines)<=24 or not all(re.fullmatch(r'- \S.{1,159}',s) for s in lines):
        return None
    items=[line[2:].strip() for line in lines]
    if len(set(s.casefold() for s in items))!=len(items):
        return None
    return op,items


def payoff_rows(op):
    """All four binary worlds in 00, 01, 10, 11 order, including failure."""
    if op not in ('all','veto'):
        raise Blocked('unknown_component_form')
    return [1-a+(b if op=='all' else 1-b) for a in (0,1) for b in (0,1)]


def _key(text):
    # Bound lookup to a full subject after removing a trailing deadline.
    # It is a retrieval key, never a claim that the date or wording matches.
    if not isinstance(text,str) or not 2<=len(text)<=240:
        return None
    value=re.sub(r'^will ','',text.lower().strip().rstrip('?'))
    value=re.sub(r' (?:by|before|in) (?:end of )?(?:[a-z]+ [0-9]{1,2},? )?20[0-9]{2}$','',value)
    words=re.findall(r'[a-z0-9]+(?:\.[0-9]+)?',value)
    aliases={'invades':'invade','acquires':'acquire','launches':'launch','signs':'sign','agrees':'agree'}
    words=tuple(aliases.get(w,w) for w in words)
    return words if len(words)>=2 else None


def _document(root):
    doc=DOCUMENTS.get(root['id'])
    if (doc and re.fullmatch(r'https://polymarket-upload\.s3\.us-east-2\.amazonaws\.com/[A-Za-z0-9+/._-]+\.pdf',doc['url'])
            and '..' not in doc['url'] and stamp(root)==doc['pin']
            and root['description'].rstrip().endswith(doc['url'])):
        return doc


def verify_file(mid,path):
    """Compare a manually supplied local attachment against the recorded revision."""
    doc=DOCUMENTS.get(mid)
    if not doc or not path.is_file():
        raise Blocked('component_document_unknown')
    with path.open('rb') as handle:
        data=handle.read(doc['bytes']+1)
    if len(data)!=doc['bytes'] or sha256(data).hexdigest()!=doc['sha256']:
        raise Blocked('component_document_changed')
    return doc['sha256']


def inspect(root,parsed,lookup):
    op,items=parsed
    doc=_document(root)
    links=[]
    total=0
    for index,item in enumerate(items):
        for m in lookup.get(_key(item),()):
            if (root['id']==m['id'] or not root.get('conditionId') or not m.get('conditionId')
                    or root['conditionId']==m['conditionId'] or not events(root) or not events(m)
                    or events(root)&events(m)):
                continue
            total+=1
            if len(links)>=MAX_LINKS:
                continue
            note=doc['notes'].get(m['id']) if doc else None
            matched=bool(note and note['index']==index and note['pin']==stamp(m))
            links.append(dict(index=index,market=market_body(m),pin=stamp(m),
                              state=note['state'] if matched else 'unchecked',
                              note=note if matched else None))
    source={k:v for k,v in doc.items() if k!='notes'} if doc else None
    return dict(operator=op,clauses=items,links=links,matched=total,document=source,pin=stamp(root),
                legs=['no','yes' if op=='all' else 'no'],payouts=payoff_rows(op),admission=False)


def scan(db):
    """Bounded read of supplied catalog only. No historical as-of or forecast claims."""
    count=db.execute("SELECT count(*) FROM markets WHERE status='eligible'").fetchone()[0]
    if count>MAX_SCAN:
        raise Blocked('component_scan_limit')
    groups=[]
    ids=defaultdict(list)
    invalid=0
    # Index compact title keys first. Retain full rule bodies only for
    # parents and their possible peers, never the full market population.
    for row in db.execute("SELECT * FROM markets WHERE status='eligible' ORDER BY id"):
        m=unpack(row)
        if (not isinstance(m,dict) or m.get('id')!=row['id'] or m.get('question')!=row['title']
                or m.get('negRisk') is not False or not isinstance(m.get('description'),str)
                or not m['description'].strip() or not isinstance(m.get('events'),list)
                or not m['events'] or any(not isinstance(e,dict) or not e.get('id') for e in m['events'])):
            invalid+=1
            continue
        content=clauses(m['description'])
        if content:
            groups.append((row,m,content))
        key=_key(row['title'])
        if key:
            ids[key].append(row['id'])
    if len(groups)>100:
        raise Blocked('component_scan_limit')
    keys={_key(s) for _,_,(_,items) in groups for s in items}
    if sum(len(ids.get(k,())) for k in keys)>500:
        raise Blocked('component_scan_limit')
    lookup={k:[unpack(db.execute('SELECT body FROM markets WHERE id=?',(mid,)).fetchone())
               for mid in ids.get(k,())] for k in keys}
    found=[]
    for row,m,content in groups:
        card=inspect(m,content,lookup)
        found.append((row,card,digest([card,m.get('_fetched_at'),row['seen']])))
    return found,dict(scanned=count,invalid=invalid,parents=len(groups),
                      matched=sum(card['matched'] for _,card,_ in found),read_at=utc())


def archived_pair(db,a,b):
    """Rebuild a pinned A => B lead for version comparison only."""
    doc=DOCUMENTS.get(a)
    if not doc or doc['notes'].get(b,{}).get('state')!='screened':
        return None
    rows=db.execute("SELECT id,body FROM markets WHERE id IN (?,?) AND status='eligible'",(a,b))
    markets={row['id']:unpack(row) for row in rows}
    if any(markets.get(mid,{}).get('id')!=mid for mid in (a,b)):
        return None
    root,peer=markets[a],markets[b]
    parsed=clauses(root.get('description'))
    if not parsed or parsed[0]!='all':
        return None
    key=_key(peer.get('question'))
    if not key:
        return None
    card=inspect(root,parsed,{key:[peer]})
    matches=[hit for hit in card['links'] if hit['state']=='screened']
    if len(matches)!=1:
        return None
    return [root,peer],dict(sha256=doc['sha256'],index=matches[0]['index'],
                           received_file_mtime=doc['received_file_mtime'])
