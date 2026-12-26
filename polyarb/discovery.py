"""Rotating public catalog and rule-versioned, family-balanced review queue.

Retrieval groups are scheduling buckets, never proofs of event independence.
"""
from collections import Counter, defaultdict, deque
import json
import time
from .util import Blocked, digest, utc, dec
from .markets import GAMMA, rule_hash


def init(store):
    with store.connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS discovery_seen(id TEXT PRIMARY KEY, rule_hash TEXT);
        CREATE TABLE IF NOT EXISTS discovery_pool(id TEXT PRIMARY KEY, body TEXT, seen REAL);
        CREATE TABLE IF NOT EXISTS discovery_rules(hash TEXT PRIMARY KEY, body TEXT);
        CREATE TABLE IF NOT EXISTS discovery_queue(
          key TEXT PRIMARY KEY,a TEXT,b TEXT,family TEXT,kind TEXT,last_review REAL,
          status TEXT,reason TEXT,body TEXT);
        ''')


def watch_ids(store, seeds, now):
    """Refresh previously proven pairs even after the rolling pool expires."""
    from .util import epoch
    selected=set(seeds)
    groups=defaultdict(deque)
    with store.connect() as db:
        rows=db.execute("""SELECT q.a,q.b,q.family,q.body,sa.rule_hash,sb.rule_hash,
                            json_extract(ra.body,'$.endDate'),json_extract(rb.body,'$.endDate')
            FROM discovery_queue q JOIN discovery_seen sa ON sa.id=q.a
            JOIN discovery_seen sb ON sb.id=q.b JOIN discovery_rules ra ON ra.hash=sa.rule_hash
            JOIN discovery_rules rb ON rb.hash=sb.rule_hash
            LEFT JOIN objects o ON o.kind='discovery_quote' AND o.key=q.key
            WHERE q.status='proven' AND q.a!=q.b ORDER BY coalesce(o.updated,0),q.key""")
        for a,b,family,body,ha,hb,ea,eb in rows:
            c=json.loads(body)
            if (ha,hb)!=(c['rule_hash_a'],c['rule_hash_b']):continue
            try:
                if min(epoch(ea),epoch(eb))<=now:continue
            except Blocked:continue
            groups[family].append((a,b))
    # Use only spare space in the existing one-page seed request.
    while groups and len(selected)<100:
        for family in list(groups):
            pair=groups[family].popleft()
            if len(selected.union(pair))<=100:selected.update(pair)
            if not groups[family]:del groups[family]
    return sorted(selected.difference(seeds))


def catalog(client, run):
    store,cfg,http=client.store,client.cfg,client.http
    init(store)
    # Keep this experiment bounded, including cumulative evidence on disk.
    from .forward import directory_bytes
    if directory_bytes(store.directory)>=cfg.get('discovery_storage_limit_bytes',1073741824):
        raise Blocked('discovery_storage_limit')
    params={'closed':'false','limit':cfg['page_size'],'order':'liquidityNum',
            'ascending':'false','version':cfg['versions']}
    key=digest(params);state=store.get('discovery_cursor',key,{})
    cursor=state.get('cursor');start_cursor=cursor
    cycle=state.get('cycle',0);pages=[];errors=[];seen_rows=0;new_ids=0;changed=0;complete=False
    started=time.time();cursor_reset=None;fetched=[]
    def save(rows,source):
        nonlocal new_ids,changed
        at=time.time()
        with store.connect() as db:
            for raw in rows:
                mid=str(raw['id']);h=rule_hash(raw)
                previous=db.execute('SELECT rule_hash FROM discovery_seen WHERE id=?',(mid,)).fetchone()
                new_ids+=previous is None
                changed+=previous is not None and previous[0]!=h
                db.execute('INSERT OR REPLACE INTO discovery_seen VALUES(?,?)',(mid,h))
                m={**raw,'_fetched_at':utc(at),'_source':source}
                db.execute('INSERT OR REPLACE INTO discovery_pool VALUES(?,?,?)',(mid,json.dumps(m),at))
    while seen_rows<cfg['max_markets']:
        p={**params,'limit':min(cfg['page_size'],cfg['max_markets']-seen_rows)}
        if cursor:p['after_cursor']=cursor
        try:
            response=http.get(GAMMA+'/markets/keyset',p)
            rows=response['markets'];nxt=response.get('next_cursor')
            if not isinstance(rows,list):raise Blocked('invalid_catalog_envelope')
            if nxt and nxt==cursor:raise Blocked('cursor_did_not_advance')
        except (Blocked,KeyError,TypeError) as e:
            if cursor and cursor_reset is None and ('HTTP 400' in str(e) or 'HTTP 422' in str(e)):
                cursor_reset=str(e);cursor=None
                store.put('discovery_cursor',key,{'cursor':None,'cycle':cycle,'reset_reason':cursor_reset,'updated_at':utc()})
                continue
            errors.append(str(e));break
        fetched.extend(rows)
        save(rows,GAMMA+'/markets/keyset')
        seen_rows+=len(rows)
        pages.append({'cursor':cursor,'next_cursor':nxt,'count':len(rows),'at':utc()})
        complete=not nxt or not rows
        cursor=None if complete else nxt
        # Persist every successful page. A failure never skips its next cursor.
        store.put('discovery_cursor',key,{'cursor':cursor,'cycle':cycle+int(complete),'updated_at':utc()})
        store.event(run,'catalog_page',{'page':len(pages),'markets':seen_rows,'mode':'rotating_sweep','cycle':cycle})
        if complete:break
    seeds=list(cfg.get('seed_market_ids',[]))
    frontier={};additions=[];recent_count=recent_new=0;routes={};targeted=[]
    if cfg.get('background'):
        from .frontier import refresh_ids
        # Liquidity order can take hours to wrap. Sample new listings without
        # moving the sweep cursor. Duplicates still pass through the ID ledger.
        try:
            latest=http.get(GAMMA+'/markets/keyset',{**params,'order':'createdAt','limit':min(100,cfg['page_size'])})
            recent=latest.get('markets')
            if not isinstance(recent,list):
                raise Blocked('invalid_recent_listings')
            prior=new_ids
            save(recent,GAMMA+'/markets/keyset?order=createdAt&ascending=false')
            fetched.extend(recent)
            recent_count,recent_new=len(recent),new_ids-prior
        except Blocked as e:
            errors.append('latest_listings:'+str(e))
        if cfg.get('event_search'):
            from .routes import discover_events
            targeted,routes=discover_events(http,store,cfg)
            seeds.extend(mid for mid in targeted if mid not in seeds)
        additions,frontier=refresh_ids(store,cfg,fetched,min(240,2*cfg['max_book_pairs']))
    watch=watch_ids(store,seeds,time.time())
    seeds.extend(watch[:max(0,300+len(targeted)-len(seeds)-len(additions))])
    seeds+=sorted(set(additions)-set(seeds))
    watch=sorted(set(watch).intersection(seeds))
    refreshed=set()
    for offset in range(0,len(seeds),100):
        try:
            response=http.get(GAMMA+'/markets/keyset',{'id':seeds[offset:offset+100],'closed':'any','limit':100,'version':cfg['versions']})
            rows=response.get('markets',[])
            if cfg.get('background'):
                from .frontier import enroll
                enroll(store,rows,cfg)
            refreshed.update({str(m['id']) for m in rows}.intersection(watch))
            save([{**m,'_event_target':True} if str(m['id']) in targeted else m for m in rows],
                 GAMMA+'/markets/keyset?explicit_seeds')
        except Blocked as e:errors.append('seed_refresh:'+str(e))
    with store.connect() as db:
        # Retain a bounded rolling pool; the small ID ledger preserves deduplication.
        db.execute('DELETE FROM discovery_pool WHERE seen<?',(time.time()-cfg.get('discovery_pool_ttl_seconds',86400),))
        db.execute('DELETE FROM discovery_pool WHERE id NOT IN (SELECT id FROM discovery_pool ORDER BY seen DESC,id LIMIT ?)',
                   (cfg.get('discovery_pool_limit',10000),))
        cutoff=time.time()-cfg['catalog_ttl_seconds'] if cfg.get('background') else 0
        markets=[json.loads(r[0]) for r in db.execute('SELECT body FROM discovery_pool WHERE seen>=? ORDER BY id',(cutoff,))]
        unique=db.execute('SELECT count(*) FROM discovery_seen').fetchone()[0]
    if not markets:raise Blocked('catalog_unavailable:'+str(errors))
    if cfg.get('background') and cfg.get('cross_discovery'):
        from .bridge_index import archive
        routes['bridge_pool']=archive(store,markets,cfg)
    progress={'mode':'rotating_sweep','frontier':frontier,'new_market_ids':new_ids,'changed_rule_ids':changed,
              'latest_rows':recent_count,'latest_new_ids':recent_new,'event_search':routes,
              'watch_ids_requested':len(watch),'watch_ids_refreshed':len(refreshed),
              'unique_market_ids_seen':unique,'retained_markets':len(markets),'page_rows_this_scan':seen_rows,
              'pages_this_scan':len(pages),'cycle':cycle,'cycles_completed':cycle+int(complete),
              'reached_end_this_scan':complete,'started_from_saved_cursor':bool(start_cursor),
              'next_cursor_saved':bool(cursor),'pool_limit':cfg.get('discovery_pool_limit',10000),
              'cursor_reset_reason':cursor_reset,
              'note':'Rolling catalog, not a simultaneous whole-market snapshot; groups are not independent alpha samples.'}
    result={'markets':markets,'pages':pages,'errors':errors,'finished_at':utc(),'finished_at_epoch':time.time(),
            'started_at':utc(started),'scope':'persistent keyset sweep plus bounded rolling pool and explicit seeds',
            'whole_market_coverage':False,'discovery':progress}
    store.put('discovery','catalog',progress)
    return result


def family(a,b):
    ea={str(e['id']) for e in a.get('events',[]) if 'id' in e}
    eb={str(e['id']) for e in b.get('events',[]) if 'id' in e}
    return 'events:'+','.join(sorted(ea&eb or ea|eb)) if ea|eb else 'unclassified'


def check_selection(candidates, coverage):
    """Reconcile new receipt classifications. No reconstruction of lost ledgers."""
    from .reconciliation import require
    counts = Counter(c.get('review_history') for c in candidates)
    require(coverage.get('review_count_scope')=='directed_rule_key_retained_receipts_v1'
            and not set(counts)-{'not_recorded','queue','revision_or_request'}
            and all(type(coverage.get(k)) is int and coverage[k]==counts[label] for k,label in (
                ('new_semantic_pairs_selected','not_recorded'),('prior_in_queue','queue'),
                ('prior_outside_queue','revision_or_request')))
            and len({c['queue_key'] for c in candidates})==len(candidates)
            and all(c['queue_key']==digest([c['a'],c['b'],c['rule_hash_a'],c['rule_hash_b']])
                    for c in candidates), 'wrong_review_history')


def selection_history(store, semantic, known):
    """Classify selected version keys without reusing a previous verdict.

    A temporary check leaves a review_revision but has no queue row. A
    discovery_quote can also survive on older databases without that ledger.
    Evidence absence is scoped to these indices, not a lifetime first.
    """
    unchecked = {c['queue_key'] for c in semantic if not known[c['queue_key']]['last_review']}
    prior = set()
    if unchecked:
        with store.connect() as db:
            # Partial index only on receipts for which no durable row existed.
            # Avoid walking the full ledger on every scan at saturation.
            db.execute("""CREATE INDEX IF NOT EXISTS temporary_review_keys
                ON objects(json_extract(body,'$.key'))
                WHERE kind='review_revision' AND json_extract(body,'$.previous') IS NULL""")
            for key in unchecked:
                row = db.execute("""SELECT 1 FROM objects WHERE kind='discovery_quote' AND key=?
                    UNION ALL SELECT 1 FROM objects WHERE kind='review_revision'
                    AND json_extract(body,'$.previous') IS NULL
                    AND json_extract(body,'$.key')=? LIMIT 1""",(key,key)).fetchone()
                if row:
                    prior.add(key)
    for c in semantic:
        key = c['queue_key']
        c['review_history'] = ('queue' if key not in unchecked else
                               'revision_or_request' if key in prior else 'not_recorded')
    return dict(new_semantic_pairs_selected=len(unchecked-prior),
                prior_outside_queue=len(prior),
                prior_in_queue=sum(c['review_history']=='queue' for c in semantic),
                review_count_scope='directed_rule_key_retained_receipts_v1')


def select(ranked, baselines, markets, cfg, store):
    init(store);byid={str(m['id']):m for m in markets}
    limit=cfg.get('discovery_queue_limit',50000)
    # Current rules get new keys. Older verdicts cannot authorize changed rules.
    hashes={k:rule_hash(v) for k,v in byid.items()}
    all_rows=[]
    background=cfg.get('background',False)
    for c in ranked+([] if background else baselines):
        ha,hb=hashes[c['a']],hashes[c['b']]
        all_rows.append({**c,'queue_key':digest([c['a'],c['b'],ha,hb]),'family':family(byid[c['a']],byid[c['b']]),
                         'rule_hash_a':ha,'rule_hash_b':hb})
    with store.connect() as db:
        known={r['key']:dict(r) for r in db.execute('SELECT key,last_review,status FROM discovery_queue')}
        slots=max(0,limit-len(known));admitted=[]
        # Reserve capacity for hard rules. At saturation still check new
        # templates in the run, without evicting any archived queue entry.
        general=min(32,max(0,slots-2000)) if background else slots
        saved_rules={r[0] for r in db.execute('SELECT hash FROM discovery_rules')}
        # Interleave families even when admitting into a full bounded queue.
        groups=defaultdict(deque)
        def targeted(c):
            return (',' not in c['family'] and byid[c['a']].get('_event_target')
                    and byid[c['b']].get('_event_target'))
        for c in sorted(all_rows,key=lambda c:not targeted(c)):
            groups[c['family']].append(c)
        while groups:
            for f in list(groups):
                c=groups[f].popleft();k=c['queue_key']
                strict=background and c['priority']<=0
                if strict and not slots and k not in known:
                    admitted.append({**c,'transient':True})
                    known[k]={'last_review':0,'status':'unreviewed'}
                elif k in known or (slots>0 and (strict or general>0)):
                    admitted.append(c)
                    for leg in ('a','b'):
                        if c['rule_hash_'+leg] in saved_rules:
                            continue
                        saved_rules.add(c['rule_hash_'+leg])
                        db.execute('INSERT OR IGNORE INTO discovery_rules VALUES(?,?)',
                                   (c['rule_hash_'+leg],json.dumps(byid[c[leg]])))
                    if k not in known:
                        db.execute('INSERT OR IGNORE INTO discovery_queue VALUES(?,?,?,?,?,0,?,?,?)',
                                   (k,c['a'],c['b'],c['family'],c['retrieval'],'unreviewed','not_yet_selected',json.dumps(c)))
                        known[k]={'last_review':0,'status':'unreviewed'};slots-=1
                        if not strict:general-=1
                if not groups[f]:del groups[f]
    def choose(rows,n,quoted=False):
        groups=defaultdict(deque)
        group_last=defaultdict(float)
        from .rotation import identity,history,hint
        past=history(store) if quoted else {}
        times={c['queue_key']:(past.get(identity(c),0)
               if quoted else known[c['queue_key']]['last_review']) for c in rows}
        if quoted:
            with store.connect() as db:
                for key,body in db.execute("SELECT key,body FROM objects WHERE kind='discovery_quote'"):
                    if key in times:
                        times[key]=max(times[key],json.loads(body).get('at',0))
        for c in rows:
            group_last[c['family']]=max(group_last[c['family']],times[c['queue_key']])
        # Unreviewed first, then least recently reviewed. Across scans this avoids
        # repeatedly spending the finite review quota on the same top ladder.
        for c in sorted(rows,key=lambda c:(times[c['queue_key']],hint(c,byid) if quoted else c['priority'],c['a'],c['b'])):
            groups[c['family']].append(c)
        groups=sorted(groups.values(),key=lambda q:(group_last[q[0]['family']],q[0]['priority']))
        out=[]
        while groups and len(out)<n:
            remaining=[]
            for q in groups:
                if len(out)>=n:break
                out.append(q.popleft())
                if q:remaining.append(q)
            groups=remaining
        return out
    # Discovery must not starve already proven relations of fresh quotes. These
    # are re-proved below; a queue status alone never authorizes execution.
    cross=[c for c in admitted if c['a']!=c['b']]
    reserve=min(max(1,cfg['candidate_limit']//2),cfg['max_book_pairs']+cfg.get('revisit_limit',12))
    # Recheck whole templates before general prose. Do not spend this reserve
    # repeatedly rechecking the same pair when others still await first pricing.
    watch=choose([c for c in cross if known[c['queue_key']]['status']=='proven'
                  or (targeted(c) and c['retrieval']=='common_observation_threshold')
                  or c['retrieval'] in ('verified_cross_sector','validated_bridge','reviewed_scope')],reserve,quoted=True)
    watch_keys={c['queue_key'] for c in watch}
    semantic=[{**c,'watchlist_recheck':known[c['queue_key']]['status']=='proven'} for c in watch]
    confirmed=sum(c['watchlist_recheck'] for c in semantic)
    semantic+=choose([c for c in cross if c['queue_key'] not in watch_keys],cfg['candidate_limit']-len(watch))
    control=choose([c for c in admitted if c['a']==c['b']],cfg.get('baseline_review_limit',100))
    chosen=semantic+control
    return chosen,{'semantic_pairs_retrieved':len(ranked),'semantic_pairs_reviewed':len(semantic),
                   'baselines':len(control),'selection_limit':cfg['candidate_limit'],
                   **selection_history(store,semantic,known),
                   'confirmed_watchlist_rechecks':confirmed,
                   'template_priority_checks':len(watch)-confirmed,
                   'retrieval_groups_selected':len({c['family'] for c in semantic}),
                   'queue_admission_deferred':len(all_rows)-len(admitted),
                   'transient_reviews':sum(bool(c.get('transient')) for c in chosen),
                   'filter_note':'Family-balanced retrieval only; groups and similarity are not logical proofs.'}


def reviewed(store,c,review):
    if not c.get('queue_key'):return
    with store.connect() as db:
        from .ledger import append
        import uuid
        previous=db.execute('SELECT body FROM discovery_queue WHERE key=?',(c['queue_key'],)).fetchone()
        append(db,'review_revision',uuid.uuid4().hex,dict(key=c['queue_key'],at=utc(),
               previous=json.loads(previous[0]) if previous else None,review=review))
        db.execute('UPDATE discovery_queue SET last_review=?,status=?,reason=?,body=? WHERE key=?',
                   (time.time(),review['status'],review['reason'],json.dumps({**c,'review':review,'reviewed_at':utc()}),c['queue_key']))


def recheck(store):
    """Withdraw obsolete deterministic certificates, archiving every prior row."""
    from .logic import deterministic_review
    init(store);withdrawn=[]
    with store.connect() as db:
        rows=db.execute("SELECT key,body FROM discovery_queue WHERE status='proven' AND a!=b").fetchall()
    for row in rows:
        c=json.loads(row['body'])
        if c.get('review',{}).get('reason')!='identical_explicit_full_rules_and_resolution_parameters':continue
        saved=inspect(store,row['key']);a,b=[saved['frozen_markets'][leg] for leg in ('a','b')]
        checked=deterministic_review(a,b,time.time())
        if checked['status']=='proven':continue
        store.evidence('withdrawn_discovery_proof',saved)
        store.event('proof-recheck','certificate_withdrawn',{'key':row['key'],'previous':saved,'replacement':checked})
        reviewed(store,c,checked);withdrawn.append(row['key'])
    return {'checked_rows':len(rows),'withdrawn_keys':withdrawn,'model_calls':0,
            'note':'Withdrawn means no current certificate, not a proof that the direction is false. Original scan evidence is retained.'}


def report(store):
    pinned=hasattr(store,'read_connection')
    if not pinned:
        init(store)
    with store.connect() as db:
        if not pinned:
            db.execute('BEGIN')
        counts=[dict(r) for r in db.execute('SELECT status,count(*) AS count FROM discovery_queue WHERE a!=b GROUP BY status')]
        groups=db.execute('SELECT count(DISTINCT family) FROM discovery_queue WHERE a!=b').fetchone()[0]
        examples=[dict(r) for r in db.execute('SELECT a,b,family,status,reason FROM discovery_queue WHERE a!=b ORDER BY last_review DESC,key LIMIT 12')]
    return {'catalog':store.get('discovery','catalog',{}),'cross_market_queue_counts':counts,
            'retrieval_groups':groups,'recent_reviews':examples,
            'note':'Rule-versioned directed hypotheses. Prior verdicts are archived observations, not fresh execution authorization.'}


def queue(store,status=None,offset=0,limit=20):
    if offset<0 or not 1<=limit<=100:raise Blocked('invalid_queue_pagination')
    init(store)
    where='a!=b'+(' AND status=?' if status else '')
    args=(status,) if status else ()
    with store.connect() as db:
        db.execute('BEGIN')
        total=db.execute('SELECT count(*) FROM discovery_queue WHERE '+where,args).fetchone()[0]
        rows=[]
        for raw in db.execute('SELECT * FROM discovery_queue WHERE '+where+' ORDER BY last_review DESC,key LIMIT ? OFFSET ?',args+(limit,offset)):
            row={k:raw[k] for k in ('key','a','b','family','kind','status','reason')};c=json.loads(raw['body'])
            for leg in ('a','b'):
                saved=db.execute('SELECT body FROM discovery_rules WHERE hash=?',(c.get('rule_hash_'+leg,''),)).fetchone()
                row['question_'+leg]=json.loads(saved[0]).get('question',row[leg]) if saved else row[leg]
            rows.append(row)
    return {'total':total,'offset':offset,'limit':limit,'rows':rows}


def inspect(store,key):
    init(store)
    with store.connect() as db:
        db.execute('BEGIN')
        row=db.execute('SELECT * FROM discovery_queue WHERE key=?',(key,)).fetchone()
        if row is None:raise Blocked('discovery_candidate_not_found')
        c=json.loads(row['body']);rules={}
        for leg in ('a','b'):
            raw=db.execute('SELECT body FROM discovery_rules WHERE hash=?',(c['rule_hash_'+leg],)).fetchone()
            if raw is None:raise Blocked('discovery_rule_snapshot_unavailable')
            rules[leg]=json.loads(raw[0])
    return {'candidate':{**c,'status':row['status'],'reason':row['reason']},'frozen_markets':rules,
            'label':'Saved rule-versioned hypothesis; not a fresh executable quote.'}


def replay(path):
    """Reprice a public capture at its saved clock, without network/model calls."""
    from pathlib import Path
    from .logic import deterministic_review
    from .pricing import Book,size_curve
    c=json.loads(Path(path).read_text());a,b=c['a'],c['b'];when=c['observed_epoch']
    r=deterministic_review(a,b,when)
    if r['status']!='proven' or any(r['rule_hash_'+k]!=c['review']['rule_hash_'+k] for k in ('a','b')):
        raise Blocked('capture_rule_proof_mismatch')
    curve=size_curve(a,b,Book.parse(c['book_a'],a,'no'),Book.parse(c['book_b'],b,'yes'),when,c['config'])
    return {'label':'FROZEN REAL-DATA COST REPLAY; not a fresh quote or realized profit',
            'sampled_at':utc(when),'decision':curve['decision'],'best':curve['best'],
            'matches_saved':all(dec(curve['best'][k])==dec(c['saved_best'][k]) for k in ('net_floor','spend','capital','quantity'))}
