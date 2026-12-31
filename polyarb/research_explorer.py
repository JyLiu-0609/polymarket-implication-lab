"""Read-only explorer queries over the metadata index and preserved collector queue."""
from collections import defaultdict
import json
import time

from . import rule_boundaries
from .market_catalog import get, market_body, unpack
from .util import Blocked, digest, epoch, utc


def escape_like(value):
    return '%'+value.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'


def filters(status, category, search, page):
    if len(search)>100 or len(status)>64 or len(category)>64 or not 0<=page<=5000:
        raise Blocked('invalid_research_filters')


def component_peer(card,search):
    peers=[v['market'] for v in card['links']]
    if search and search in (m['id'] for m in peers):
        return search
    if search:
        matches=[m['id'] for m in peers if search.casefold() in m['question'].casefold()]
        if len(matches)==1:
            return matches[0]


def component_list(db,search,category,status,page,market_id,expected):
    from .components import scan
    entries,counts=scan(db)
    if market_id:
        for row,card,pin in entries:
            if row['id']==market_id:
                if expected!=pin:
                    raise Blocked('saved_market_changed')
                return dict(market_row(row),rules=market_body(unpack(row)),compound=card,version=pin,
                            selected_peer=component_peer(card,search),search=search)
        raise Blocked('market_not_retained')
    rows=[]
    for row,card,pin in entries:
        if category and category!=row['category'] or status and status!=row['status']:
            continue
        titles=[row['title'],*card['clauses'],*(v['market']['question'] for v in card['links'])]
        if search and not (search==row['id'] or search in row['ids'].split()
                           or any(search==v['market']['id'] for v in card['links'])
                           or any(search.casefold() in title.casefold() for title in titles)):
            continue
        rows.append(dict(market_row(row),version=pin,clauses=len(card['clauses']),links=card['matched']))
    return dict(total=len(rows),rows=rows[page*20:page*20+20],scope='components',counts=counts,
                size=20,page=page,categories=sorted({r['category'] for r,_,_ in entries}))


def market_list(db, *, search='', category='', status='', page=0, market_id=None, feed='retained', expected=None):
    filters(status,category,search,page)
    if feed=='components':
        return component_list(db,search,category,status,page,market_id,expected)
    if feed not in ('retained','latest'):
        raise Blocked('invalid_research_filters')
    clause='1=1'
    if feed=='latest':
        clause='id IN (SELECT id FROM latest_members)' if exists(db,'latest_members') else '0=1'
    if market_id is not None:
        row=db.execute('SELECT * FROM markets WHERE id=? AND '+clause,(market_id,)).fetchone()
        if not row:raise Blocked('market_not_retained')
        item={**market_row(row),'rules':market_body(unpack(row))}
        parsed=rule_boundaries.parse(item['rules'])
        if parsed:
            peers=db.execute('SELECT * FROM markets WHERE '+clause+' AND title LIKE ? ORDER BY id LIMIT 33',
                             (rule_boundaries.SEARCH[parsed[0]],)).fetchall()
            item['boundary']=rule_boundaries.compare(item['rules'],[market_body(unpack(r)) for r in peers[:32]])
            item['truncated']=len(peers)>32
        return item
    where=[clause]
    args=[]
    if category:
        where.append('category=?');args.append(category)
    if status=='excluded':
        where.append("status!='eligible'")
    elif status=='eligible':
        where.append("status='eligible'")
    if search:
        where.append("title LIKE ? ESCAPE '\\' OR id=? OR (' '||ids||' ') LIKE ? ESCAPE '\\'")
        args.extend((escape_like(search),search,escape_like(' '+search+' ')))
    where=' AND '.join('('+x+')' for x in where)
    total=db.execute('SELECT count(*) FROM markets WHERE '+where,args).fetchone()[0]
    ordering='CAST(id AS INTEGER) DESC' if feed=='latest' else 'seen DESC,id'
    rows=[market_row(row) for row in db.execute('SELECT * FROM markets WHERE '+where+
         ' ORDER BY '+ordering+' LIMIT 20 OFFSET ?',(*args,page*20))]
    return dict(total=total,page=page,size=20,rows=rows,scope='newest_id_sample' if feed=='latest' else 'metadata_index',
                categories=[r[0] for r in db.execute('SELECT DISTINCT category FROM markets ORDER BY category')])


def pool_list(db, *, search='', category='', status='', page=0, market_id=None, expected=None):
    """A separate rolling source. Never label a retained body as currently eligible."""
    from .coverage import events, sector
    from .markets import rule_hash
    filters(status,category,search,page)
    if category or status:
        raise Blocked('invalid_research_filters')
    if not exists(db,'discovery_pool') or not exists(db,'discovery_seen'):
        if market_id:
            raise Blocked('market_not_retained')
        return dict(total=None,scope='rolling_pool',categories=[],rows=[])

    def describe(row,detail=False):
        m=json.loads(row['body'])
        if str(m.get('id'))!=row['id']:
            raise Blocked('saved_market_changed')
        version=rule_hash(m)
        current=version==row['rule_hash']
        if detail and (not current or (expected is not None and version!=expected)):
            raise Blocked('saved_market_changed')
        item=dict(id=row['id'],title=m.get('question') or '',events=sorted(events(m)),
                  category=sector(m),origin='discovery_pool',seen=utc(row['seen']),
                  market_updated=m.get('updatedAt'),liquidity=m.get('liquidityNum',m.get('liquidity')),
                  active=m.get('active'),closed=m.get('closed'),neg_risk=m.get('negRisk'),
                  status='pool_archive' if current else 'pool_changed',version=version)
        if detail:
            item['rules']=market_body(m)
        return item

    sql="""SELECT p.id,p.body,p.seen,s.rule_hash FROM discovery_pool p
           LEFT JOIN discovery_seen s ON p.id=s.id"""
    if market_id is not None:
        row=db.execute(sql+' WHERE p.id=?',(market_id,)).fetchone()
        if not row:
            raise Blocked('market_not_retained')
        item=describe(row,True)
        parsed=rule_boundaries.parse(item['rules'])
        if parsed:
            peers=db.execute(sql+""" WHERE json_extract(p.body,'$.question') LIKE ? ORDER BY p.id LIMIT 33""",
                             (rule_boundaries.SEARCH[parsed[0]],)).fetchall()
            matched=[]
            for other in peers[:32]:
                raw=json.loads(other['body'])
                if str(raw.get('id'))==other['id'] and rule_hash(raw)==other['rule_hash']:
                    matched.append(market_body(raw))
            item['boundary']=rule_boundaries.compare(item['rules'],matched)
            item['truncated']=len(peers)>32
        return item
    # Keep the rolling source independent of the persisted index and its cursors.
    where=' WHERE 1=1'
    args=[]
    if search:
        where=""" WHERE p.id=? OR json_extract(p.body,'$.question') LIKE ? ESCAPE '\\'"""
        args=[search,escape_like(search)]
        if search.isascii() and search.isdecimal():
            where+="""
                OR EXISTS (SELECT 1 FROM json_each(p.body,'$.events') j
                    WHERE j.type='object' AND CAST(json_extract(j.value,'$.id') AS TEXT)=?)"""
            args.append(search)
    total=db.execute('SELECT count(*) FROM discovery_pool p'+where,args).fetchone()[0]
    page_rows=db.execute(sql+where+' ORDER BY p.seen DESC,p.id LIMIT 20 OFFSET ?',(*args,page*20))
    return dict(total=total,page=page,size=20,rows=[describe(r) for r in page_rows],
                scope='rolling_pool',categories=[],read_at=utc())


def link_reviews(db, item):
    """Only exact directional version keys. A missing entry says nothing about prior versions."""
    boundary=item.get('boundary')
    if not boundary or not exists(db,'discovery_queue'):
        return
    has_requests=exists(db,'objects')
    for choice in boundary['choices']:
        versions={str(item['id']):boundary['version'],str(choice['peer']['id']):choice['peer_version']}
        reviews=[]
        high,low=choice['high'],choice['low']
        for a,b in ((high,low),(low,high)):
            key=digest([a,b,versions[a],versions[b]])
            row=db.execute('SELECT status,reason FROM discovery_queue WHERE key=? AND a=? AND b=?',(key,a,b)).fetchone()
            requested=None
            if has_requests:
                requested=bool(db.execute("SELECT 1 FROM objects WHERE kind='discovery_quote' AND key=?",(key,)).fetchone())
            reviews.append(dict(status=row['status'] if row else None,reason=row['reason'] if row else None,
                                requested=requested))
        choice['reviews']=reviews


def market_row(row):
    body=unpack(row)
    return dict(id=row['id'],title=row['title'],events=row['ids'].split(),category=row['category'],
                status=row['status'],origin=row['source'],seen=utc(row['seen']),
                end=body.get('endDate'),market_updated=body.get('updatedAt'),
                liquidity=body.get('liquidityNum',body.get('liquidity')),
                active=body.get('active'),closed=body.get('closed'),neg_risk=body.get('negRisk'))


def exists(db, table):
    return bool(db.execute("SELECT 1 FROM sqlite_schema WHERE name=?",(table,)).fetchone())


# Explicitly a stored proof family, not the inferred market category. A review
# without a family must remain unknown rather than inferred from its title.
FAMILY="coalesce(nullif(json_extract(q.body,'$.review.measurement.family'),''),'unknown')"
JOIN=""" FROM discovery_queue q
 LEFT JOIN discovery_rules ra ON ra.hash=json_extract(q.body,'$.rule_hash_a')
 LEFT JOIN discovery_rules rb ON rb.hash=json_extract(q.body,'$.rule_hash_b') """


def pending_page(db, where, args, page, pending, title_a, title_b):
    """Classify the versioned backlog once in the caller's read snapshot."""
    counts = dict(recheck=0, past_end=0, changed=0, unknown=0, baseline=0)
    if pending and pending not in counts:
        raise Blocked('invalid_research_filters')
    seen = exists(db,'discovery_seen')
    groups_indexed = exists(db,'quoted_groups')
    seen_join = (""" LEFT JOIN discovery_seen sa ON sa.id=q.a
                     LEFT JOIN discovery_seen sb ON sb.id=q.b """ if seen else '')
    seen_fields = "sa.rule_hash, sb.rule_hash" if seen else "NULL,NULL"
    sql = f"""SELECT q.key, q.a, q.b, q.family, q.kind, {FAMILY}, {title_a}, {title_b},
              ra.hash, rb.hash, {seen_fields},
              json_extract(ra.body,'$.endDate'), json_extract(rb.body,'$.endDate')
              {JOIN} {seen_join} {where} ORDER BY q.last_review DESC, q.key"""
    now = time.time()
    rows, pairs, groups, ready_groups = [], set(), set(), set()
    previously_seen = ({r[0] for r in db.execute("SELECT family FROM quoted_groups")}
                       if groups_indexed else None)
    total = 0
    for key,a,b,family,kind,sector,qa,qb,ha,hb,sa,sb,ea,eb in db.execute(sql,args):
        if a == b:
            reason = 'baseline'
        else:
            pairs.add(tuple(sorted((a,b))))
            known = family and family != 'unclassified'
            if known:
                groups.add(family)
            if not all((ha,hb,sa,sb)):
                reason = 'unknown'
            elif (ha,hb) != (sa,sb):
                reason = 'changed'
            else:
                try:
                    if any(type(value) not in (int,float,str) for value in (ea,eb)):
                        raise Blocked('missing_deadline')
                    reason = 'past_end' if min(epoch(ea),epoch(eb)) <= now else 'recheck'
                except (Blocked,OverflowError):
                    reason = 'unknown'
            if known and reason == 'recheck':
                ready_groups.add(family)
        counts[reason] += 1
        if pending and reason != pending:
            continue
        if page*20 <= total < (page+1)*20:
            rows.append(dict(id=key,question_a=qa,question_b=qb,category=sector,
                             status='proven',kind=kind,pending_state=reason))
        total += 1
    backlog = dict(as_of=utc(now), counts=counts, pairs=len(pairs), groups=len(groups),
                   recheck_groups=len(ready_groups),
                   unseen_groups=len(ready_groups-previously_seen) if groups_indexed else None)
    return dict(total=total,rows=rows,page=page,size=20,scope='collector_queue',backlog=backlog)


def candidate_list(db, *, search='', category='', status='', page=0, market_id=None, key=None, pending=''):
    filters(status,category,search,page)
    if not exists(db,'discovery_queue'):
        return dict(total=None,rows=[],categories=[],page=page,size=20,scope='collector_queue_unavailable')
    title_a="coalesce(json_extract(ra.body,'$.question'),q.a)"
    title_b="coalesce(json_extract(rb.body,'$.question'),q.b)"
    if key is not None:
        row=db.execute("SELECT q.*,ra.body AS ra,rb.body AS rb"+JOIN+"WHERE q.key=?",(key,)).fetchone()
        if not row:raise Blocked('discovery_candidate_not_found')
        c=json.loads(row['body'])
        last=db.execute("SELECT body FROM objects WHERE kind='discovery_quote' AND key=?",(key,)).fetchone()
        request=json.loads(last[0]) if last else None
        if request and isinstance(request.get('at'),(int,float)):
            request['at']=utc(request['at'])
        return dict(id=key,a=json.loads(row['ra']) if row['ra'] else None,
                    b=json.loads(row['rb']) if row['rb'] else None,review=c.get('review'),
                    family=row['family'],retrieval=row['kind'],status=row['status'],reason=row['reason'],
                    last_review=utc(row['last_review']) if row['last_review'] else None,
                    last_request=request,
                    scope='collector_queue_snapshot')
    conditions=['1=1'];args=[]
    if status=='quote_pending':
        conditions.append("q.status='proven' AND NOT EXISTS (SELECT 1 FROM objects o WHERE o.kind='discovery_quote' AND o.key=q.key)")
    elif status:
        conditions.append('q.status=?');args.append(status)
    if category:
        conditions.append(FAMILY+'=?');args.append(category)
    if market_id:
        conditions.append('(q.a=? OR q.b=?)');args.extend((market_id,market_id))
    if search:
        conditions.append(f"({title_a} LIKE ? ESCAPE '\\' OR {title_b} LIKE ? ESCAPE '\\' OR q.a=? OR q.b=?)")
        args.extend((escape_like(search),escape_like(search),search,search))
    where=' WHERE '+' AND '.join(conditions)
    categories=[r[0] for r in db.execute('SELECT DISTINCT '+FAMILY+' FROM discovery_queue q ORDER BY 1')]
    if status=='quote_pending':
        return dict(pending_page(db,where,args,page,pending,title_a,title_b),categories=categories)
    source=JOIN if search else ' FROM discovery_queue q'
    total=db.execute('SELECT count(*)'+source+where,args).fetchone()[0]
    fields=f"q.key AS id,{title_a} AS question_a,{title_b} AS question_b,q.status,q.kind,{FAMILY} AS category"
    bounds=' ORDER BY q.last_review DESC,q.key LIMIT 20 OFFSET ?'
    if search:
        sql='SELECT '+fields+JOIN+where+bounds
    else:
        # For unfiltered pages, only join large frozen rule bodies for the 20 selected rows.
        sql='WITH page AS (SELECT q.*'+source+where+bounds+') SELECT '+fields+JOIN.replace(
            'discovery_queue q','page q')+' ORDER BY q.last_review DESC,q.key'
    rows=[dict(r) for r in db.execute(sql,(*args,page*20))]
    return dict(total=total,rows=rows,page=page,size=20,categories=categories,scope='collector_queue')


def nominations(db, *, search='', category='', status='', page=0, key=None, challenges=False, prerequisites=False,
                observer=None, now=None, frontier=False, expected_batch=None):
    from .nomination_tracking import batch, compare
    from .deadline_windows import archived_dates
    track=compare(observer,now)
    filters(status,category,search,page)
    scope=(" AND json_extract(body,'$.candidate.topic_source')='developer_frozen_rule_triage'"
           if challenges else "")
    if prerequisites:
        scope+=" AND json_extract(body,'$.candidate.retrieval')='prerequisite'"
    report=None
    bindings=[]
    if frontier:
        report,keys=batch(db)
        if expected_batch and expected_batch!=report['version']:
            raise Blocked('nomination_batch_changed')
        scope+=" AND key IN (SELECT value FROM json_each(?))"
        bindings.append(json.dumps(keys))
    if key is not None:
        row=db.execute('SELECT * FROM nominations WHERE key=?'+scope,(key,*bindings)).fetchone()
        if not row:raise Blocked('discovery_candidate_not_found')
        item=json.loads(row['body'])
        c=item['candidate']
        archive_sources=[]
        if exists(db,'workspace_candidate_sources'):
            archive_sources=[dict(label=label,original_key=original) for label,original in db.execute(
                'SELECT label,original_key FROM workspace_candidate_sources WHERE id=? ORDER BY label',(key,))]
        return dict(id=key,a=item['markets'][0],b=item['markets'][1],review=item['review'],
                    family=c['family'],retrieval=c['retrieval'],status=row['status'],
                    reason=item['review'].get('reason'),last_review=item['as_of'],
                    last_request=None,scope='offline_nominations',official_tags=c.get('official_tags',[]),
                    category=row['sector'],topic_source=c.get('topic_source'),challenge=c.get('challenge'),
                    portfolio_subject=c.get('portfolio_subject'),shared_phrases=c.get('shared_phrases',[]),
                    condition=c.get('condition'),comparison_arm=c.get('comparison_arm'),developer_triage=item['review'].get('developer_triage'),
                    deadline=archived_dates(item),archive_sources=archive_sources,frontier=report,tracking=track(key,item))
    where=' WHERE 1=1'+scope
    args=bindings.copy()
    if category:
        where+=' AND sector=?';args.append(category)
    if status:
        where+=' AND status=?';args.append('proven' if status=='quote_pending' else status)
    if search:
        where+=(""" AND (json_extract(body,'$.markets[0].question') LIKE ? ESCAPE '\\'
            OR json_extract(body,'$.markets[1].question') LIKE ? ESCAPE '\\'
            OR json_extract(body,'$.candidate.a')=?
            OR json_extract(body,'$.candidate.b')=?)""")
        args.extend([escape_like(search),escape_like(search),search,search])
    total=db.execute('SELECT count(*) FROM nominations'+where,args).fetchone()[0]
    rows=[]
    for row in db.execute('SELECT * FROM nominations'+where+' ORDER BY at DESC,key LIMIT 20 OFFSET ?',(*args,page*20)):
        item=json.loads(row['body'])
        rows.append(dict(id=row['key'],tracking=track(row['key'],item),deadline=archived_dates(item),
                         question_a=item['markets'][0]['question'],question_b=item['markets'][1]['question'],
                         category=row['sector'],status=row['status'],kind=item['candidate']['retrieval'],
                         challenge=item['candidate'].get('challenge')))
    return dict(total=total,rows=rows,page=page,size=20,scope='offline_nominations',
                challenges=challenges,prerequisites=prerequisites,frontier=report,
                categories=[r[0] for r in db.execute('SELECT DISTINCT sector FROM nominations WHERE 1=1'+scope+' ORDER BY sector',bindings)])


def overview(index, db, run, daily):
    counts=defaultdict(dict)
    for category,status,n in index.execute('SELECT category,status,count(*) FROM markets GROUP BY category,status'):
        counts[category][status]=n
    def checkpoint(name):
        fields=get(index,name)
        return {k:v for k,v in fields.items() if k not in ('next_cursor','cursor_trace')} if fields else None
    gamma=checkpoint('gamma')
    latest_scopes=[]
    if exists(index,'latest_members'):
        for key, in index.execute("SELECT key FROM checkpoint WHERE key='gamma_latest' OR key GLOB 'gamma_latest_tag:*' ORDER BY key"):
            state=checkpoint(key)
            state['retained_this_cycle']=index.execute(
                'SELECT count(*) FROM markets JOIN latest_members USING(id) WHERE scope=?',(key,)).fetchone()[0]
            latest_scopes.append(state)
    queue=dict(db.execute('SELECT status,count(*) FROM discovery_queue GROUP BY status')) if exists(db,'discovery_queue') else None
    def count(table):
        return db.execute('SELECT count(*) FROM '+table).fetchone()[0] if exists(db,table) else None
    ai={k:daily.get(k) for k in ('codex_calls','codex_nominated','codex_reviews','codex_verdicts')}
    return dict(at=utc(),ai=ai,workspace=get(index,'workspace_compilation'),
                decision_delay_replay=get(index,'decision_delay_replay'),
                clause_bridge_comparison=get(index,'clause_bridge_comparison'),historical_seen=count('discovery_seen'),rolling_retained=count('discovery_pool'),
                catalog_rows=index.execute('SELECT count(*) FROM markets').fetchone()[0],
                gamma=gamma,gamma_latest=latest_scopes,sync=get(index,'sync'),verified_frontier=get(index,'verified_frontier'),
                market_reasons=dict(counts),queue=queue,daily=daily,
                quote_witness=run.get('latest_valid_pair_at') if run else None,
                run={k:run.get(k) for k in ('id','finished_at','catalog_count','eligible_count','excluded','coverage',
                      'quote_attempts','valid_quotes','positive_snapshot_quotes','quote_reasons','review_counts')}
                     if run else None,
                limits={k:run.get('config',{}).get(k) for k in ('max_markets','page_size','catalog_ttl_seconds',
                  'discovery_pool_limit','discovery_pool_ttl_seconds','discovery_queue_limit','candidate_limit',
                  'max_book_pairs','revisit_limit','revisit_seconds','min_liquidity','max_book_age_seconds',
                  'max_book_skew_seconds','model_call_limit')} if run else None,
                experiment=get(index,'last_experiment'))
