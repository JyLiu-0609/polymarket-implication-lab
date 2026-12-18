"""Discovery from unpaired rule cards. Neither the index nor the model issues a proof."""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import zip_longest
import json
import re
import time

from .discovery import init
from .markets import RULE_FIELDS, rule_hash, tradable
from .util import dec, dumps

# Retrieval labels describe the outcome being measured, not the industry of a
# named company. Keep unknowns out of the cross-domain count.
DOMAINS = {
    'science': r'moon|nasa|mars (?:landing|mission)|on mars|meteor\w*|orbit|spaceflight|starship|rocket|theorem|conjecture|nobel|space station|asteroid|satellite\w*|fusion|earthquake',
    'credit': r'default|credit event|debt|downgrade|repayment',
    'law': r'bankrupt\w*|sentenced|guilty|convict\w*|arrested|indicted|lawsuit|court (?:rule|overturn|block)\w*|pardon\w*|prison|custody|deport\w*',
    'legislation': r'impeach\w*|veto\w*|legislation|passes? (?:the )?(?:senate|house)|signed into law|bill (?:pass|signed)|congress passes',
    'transport': r'traffic|shipping|transit|freight|airspace|passenger flights?|airlines?|ships? (?:pass|through)|blockade|tanker\w*',
    'energy': r'crude|oil|gasoline|natural gas|electricity|opec|energy prices?|brent|wti',
    'diplomacy': r'ceasefire|agreement|talks|treaty|deal|meet\w*|visit\w*|embassy|recognize\w*|negotiat\w*|summit',
    'conflict': r'invad\w*|invasion|attack\w*|missiles?|military|troops?|strikes?|force[sd]?|offensive|war|controls?|clash\w*|warships?|nuclear test',
    'trade': r'tariffs?|sanctions?|exports?|imports?|embargo|trade',
    'institutions': r'out as|resign\w*|removed|government shutdown|regime|cabinet|prime minister|step down|ousted|leave office|successor',
    'elections': r'election\w*|presidential run|nomination|nominee|ballot|electoral|vote share|approval rating',
    'business': r'ipo|acquir\w*|merg\w*|buyout|takeover|spin[- ]off|valuation|revenue|earnings|go public|publicly traded|acquisition',
    'health': r'outbreak|pandemic|cases of|virus|vaccin\w*|measles|h5n1|fda|disease|bird flu|ebola',
    'weather': r'hurricane|typhoon\w*|hottest|temperature|snowfall|rainfall|tropical storm|wildfire\w*',
    'economy': r'rates?|gdp|inflation|fed|unemployment|recession|cpi|treasury|fomc|payroll\w*',
    'culture': r'oscar\w*|box office|album|awards?|tomatometer|grammy\w*|film|movie|billboard|gta|netflix|spotify',
    'technology': r'launch\w*|(?:product|model) release|gpt|claude|agi|artificial intelligence|ai|semiconductors?|gpu\w*|chip\w*|app store',
}
LABELS = [(k, re.compile(r'\b(?:'+p+r')\b', re.I)) for k,p in DOMAINS.items()]
EXCLUDE = re.compile(r'\b(?:bitcoin|ethereum|btc|eth|crypto\w*|token\w*|solana|fdv|blockchain|coinbase|playoffs?|nfl|nba|nhl|mlb|fifa|uefa|hurricanes|league|relegated|liga|championship|tennis|soccer|touchdowns?)\b', re.I)
VARIABLE = re.compile(r'\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|jul[y]?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|q[1-4]|by|before|after|in|on|end|of|will|million|billion|trillion)\b|[\d\W_]+', re.I)


def template(text):
    return ' '.join(VARIABLE.sub(' ',text.casefold()).split())


def domain(m):
    title=m.get('question') or ''
    if not title or m.get('sportsMarketType') or EXCLUDE.search(title) or '(HIGH)' in title or '(LOW)' in title:
        return None
    return next((name for name,pattern in LABELS if pattern.search(title)),None)


def events(m):
    return sorted({str(e['id']) for e in m.get('events') or [] if e.get('id')})


def eligible(m,cfg,now):
    try:
        tradable(m,now)
        if cfg.get('topics') and not any(t.casefold() in m['question'].casefold() for t in cfg['topics']):
            return False
        return (len(events(m))==1 and dec(m.get('volume24hr') or 0)>=dec(cfg['min_volume_24h'])
                and dec(m.get('liquidityNum') or 0)>=dec(cfg['min_liquidity'])
                and domain(m) and template(m['question']))
    except (ValueError,KeyError,TypeError):
        return False


def archive(store,markets,cfg):
    """Keep discovery clues after eviction from the fast quote pool, never use as quotes."""
    fields=(*RULE_FIELDS,'active','closed','acceptingOrders','liquidityNum','volume24hr',
            'tradingEligible','_source','_fetched_at')
    now=time.time()
    # Avoid a long ladder crowding out singleton events in the archive.
    groups=defaultdict(list)
    check=eligible
    if cfg.get('comparison_events'):
        from .breadth import eligible as check
    for m in markets:
        if check(m,cfg,now):
            groups[events(m)[0]].append(m)
    rows=[]
    for eid,group in groups.items():
        for m in sorted(group,key=lambda m:-dec(m.get('liquidityNum') or 0))[:2]:
            body={k:m[k] for k in fields if k in m}
            body['events']=[{'id':eid}]
            rows.append((str(m['id']),dumps(body),now))
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS bridge_pool(id TEXT PRIMARY KEY, body TEXT, seen REAL)')
        db.executemany('INSERT OR REPLACE INTO bridge_pool VALUES(?,?,?)',rows)
        db.execute('DELETE FROM bridge_pool WHERE seen<?',(now-7*86400,))
        db.execute('DELETE FROM bridge_pool WHERE id NOT IN (SELECT id FROM bridge_pool ORDER BY seen DESC,id LIMIT 3000)')
        return db.execute('SELECT count(*) FROM bridge_pool').fetchone()[0]


def corpus(store):
    init(store)
    with store.connect() as db:
        db.execute('BEGIN')
        sources=['discovery_rules r JOIN discovery_seen s ON s.rule_hash=r.hash']
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='bridge_pool'").fetchone():
            sources.append('bridge_pool r JOIN discovery_seen s ON s.id=r.id')
        sources.append('discovery_pool r JOIN discovery_seen s ON s.id=r.id')
        found={}
        for source in sources:
            for raw,h in db.execute('SELECT r.body,s.rule_hash FROM '+source):
                m=json.loads(raw)
                if rule_hash(m)==h:
                    found[str(m['id'])]=m
        return found


# These hints co-locate markets for the reader. Neither common words nor a
# particular domain pairing are required to nominate two cards.
ENTITY = re.compile(r"\b[A-Z][A-Za-z-]{2,}\b")
STOP = set('Will Who What When How Which Has Does The Any Yes Before After Between More Less From Than For Over Under During This That End Out New Next First Last Official December January February March April May June July August September October November'.lower().split())


def entities(text):
    return {word.lower() for word in ENTITY.findall(text)}-STOP


def slate(markets,cfg,now,previous=(),pinned=()):
    """Round-robin topics. Prefer rare entities also mentioned in other domains."""
    seen=Counter(e for batch in previous for e in batch.get('events',[]))
    seen_titles=Counter(t for batch in previous for t in batch.get('templates',[]))
    rows=[]
    links=defaultdict(set)
    index=defaultdict(set)
    for mid,m in markets.items():
        t=eligible(m,cfg,now)
        if not t:
            continue
        label=domain(m)
        names=entities(m['question'])
        for word in names:
            index[word].add(label)
        # A contract on debt may define a credit event in terms of a
        # bankruptcy filing. Use mentions in the full rule to lift both
        # subjects. The output is still a collection of unpaired cards.
        for other,pattern in LABELS:
            if other!=label and pattern.search(m['description']):
                for word in names:
                    links[word,other].add(label)
        rows.append((mid,t,label,names))
    buckets=defaultdict(list)
    for mid,t,label,names in rows:
        m=markets[mid]
        eid=events(m)[0]
        hits=sum(1/len(index[w]) for w in names if len(index[w])>1)
        linked=sum(1 for w in names if links.get((w,label)) or
                   any(label in links.get((w,k),()) for k in index[w]))
        # More room for conceptually different outcomes than scalar ladders.
        price=bool(re.search(r'\b(?:above|below|higher|lower|between|exceed|hit|dip|reach|at least)\b',m['question'],re.I))
        buckets[label].append((max(seen[eid],seen_titles[t]),price,-linked,-hits,-dec(m.get('liquidityNum') or 0),mid))
    # Exhaust unseen events across ALL labels before backfilling a scarce label.
    order=list(pinned)
    for repeated in (False,True):
        groups=[[row[-1] for row in sorted(buckets[k]) if bool(row[0])==repeated]
                for k in sorted(buckets)]
        order.extend(mid for group in zip_longest(*groups) for mid in group if mid)
    chosen=[]
    ids=set()
    titles=set()
    for mid in order:
        m=markets.get(mid)
        if not m or not eligible(m,cfg,now):
            continue
        eid=events(m)[0]
        t=template(m['question'])
        if eid not in ids and t not in titles:
            ids.add(eid)
            titles.add(t)
            chosen.append(m)
        if len(chosen)>=96:
            break
    return chosen


def keywords(title):
    """Literal overlap diagnostic only. No claim of semantic independence."""
    return set(template(title).split())-STOP-{
        'a','an','and','to','or','is','be','as','it','from','more','than','above','below','any','x','for'}


SOURCE_LINE = re.compile(r"^(?:the )?(?:primary |official )?resolution (?:sources?|will be based on)\b",re.I)


def outcomes(m):
    """Avoid matching agencies that are only cited as sources for an unrelated outcome."""
    return ' '.join(line for line in m['description'].splitlines() if not SOURCE_LINE.match(line.strip()))


def follow_queries(markets,previous,cfg,now):
    """Only search already collected public text. Never execute model-supplied commands or URLs."""
    if not previous or not previous.get('queries'):
        return []
    used=set(previous['events'])
    ids=[]
    for query in previous['queries']:
        mid=query['id']
        anchor=markets.get(mid)
        if not anchor or not eligible(anchor,cfg,now) or rule_hash(anchor)!=query['hash']:
            continue
        terms={template(term) for term in query['terms']}
        anchor_title=keywords(anchor['question'])
        context=entities(outcomes(anchor))-{'states','united','market','otherwise','qualifying','official','government'}
        anchor_domain=domain(anchor)
        matches=[]
        for key,m in markets.items():
            if not events(m) or events(m)[0] in used or domain(m) in (None,anchor_domain):
                continue
            if keywords(m['question']) & anchor_title or not eligible(m,cfg,now):
                continue
            title=' '+template(m['question'])+' '
            body=outcomes(m)
            rule=' '+template(body)+' '
            hits={t for t in terms if ' '+t+' ' in title or ' '+t+' ' in rule}
            if not hits:
                continue
            linked=bool(context & entities(m['question']+' '+body))
            # A generic single term such as 'cabinet' pulls in unrelated countries.
            if len(hits)<2 and not linked and not any(' ' in t for t in hits):
                continue
            score=2*int(linked)+sum(3 if ' '+t+' ' in title else 1 for t in hits)
            matches.append((-score,-dec(m.get('liquidityNum') or 0),key))
        if matches:
            ids.append(mid)
            count=0
            for _,_,key in sorted(matches):
                eid=events(markets[key])[0]
                if eid not in used:
                    ids.append(key)
                    used.add(eid)
                    count+=1
                    if count==3:
                        break
    return list(dict.fromkeys(ids))
