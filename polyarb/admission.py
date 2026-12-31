"""Exhaustive *retrieved* directions on pinned, saturated rolling-pool snapshots.

This is a shadow of queue admission only. No last-review ranks, live bridges,
model opinions, prices or writes to the collector. Never issue an approval.
"""
from collections import Counter
import json
import re

from .audit import retrieve
from .clause_bridges import outcome_clause, phrases
from .coverage import events, sector
from .discovery import family
from .logic import deterministic_review
from .markets import eligibility, rule_hash
from .observation_window import require
from .research_explorer import escape_like, filters
from .util import digest, dumps, epoch, utc

FILE = 'admission.sqlite3'
HEX = re.compile('[0-9a-f]{64}')
ID = re.compile('[1-9][0-9]{0,19}')
STAGES = {'queued','transient','deferred'}


def inputs(s, pin):
    require(digest(s)==pin, 'wrong_snapshot')
    cfg, now, queue = s['config'], s['now'], s['queue']
    limit = cfg['discovery_queue_limit']
    require(cfg['background'] is True and type(limit) is int and 0 < limit <= 50000
            and isinstance(queue,list) and len(queue)==len(set(queue))==limit
            and all(HEX.fullmatch(k) for k in queue), 'not_saturated')
    require(type(now) in (int,float) and 0 < now < 1e11 and 0 < cfg['catalog_ttl_seconds'] <= 86400
            and len(s['eligible']) <= 4000, 'invalid_population')
    require(isinstance(s['past'],list) and all(isinstance(p,list) and len(p)==2
            and all(ID.fullmatch(i) for i in p) for p in s['past'])
            and isinstance(s['prior'],list) and all(isinstance(x,str) for x in s['prior']),
            'missing_admission_history')
    by = {}
    for m in s['eligible']:
        mid = m['id']
        require(ID.fullmatch(mid) and mid not in by, 'invalid_market_id')
        require(0 <= now-epoch(m['_fetched_at']) <= cfg['catalog_ttl_seconds'], 'market_outside_snapshot')
        eligibility(m,now,cfg)
        by[mid] = m
    return by


def _breadth(rows):
    return dict(directions=len(rows), distinct_pairs=len({r[0] for r in rows}),
                event_ids=len({i for _,ids,_ in rows for i in ids}),
                source_count=len({src for _,_,src in rows}))


def _insert(db,s,pin,by,used):
    at = s['now']
    prior = {i for g in s['prior'] if g.startswith('events:') for i in g[7:].split(',')}
    past = {tuple(sorted(p)) for p in s['past']}
    known = set(s['queue'])
    keys = {i:rule_hash(m) for i,m in by.items()}
    buckets = {i:sector(m) for i,m in by.items()}
    clauses = {i:set(phrases(outcome_clause(m['description']))) for i,m in by.items()}
    freq = Counter(x for group in clauses.values() for x in group)
    ranked,_ = retrieve(s['eligible'],s['config'],templates=True)
    require(len(ranked)<=50000,'oversized_admission_snapshot')
    db.executemany("INSERT INTO legs VALUES(?,?,?,?)",
                   ((pin,i,m['question'],dumps(m)) for i,m in by.items()))
    counts, reasons, topics = (Counter() for _ in range(3))
    pool, shortlist = [], []
    for r in ranked:
        i,j = r['a'],r['b']
        a,b = by[i],by[j]
        k = digest([i,j,keys[i],keys[j]])
        stage = 'queued' if k in known else 'transient' if r['priority']<=0 else 'deferred'
        result = deterministic_review(a,b,at)
        status, reason = result['status'],result['reason']
        seen = tuple(sorted((i,j))) in past
        ea,eb = events(a),events(b)
        label = buckets[i] if buckets[i]==buckets[j] else 'mixed'
        # Research reading list only. Never use a phrase to infer a logical relationship.
        shared = sorted(x for x in clauses[i]&clauses[j] if freq[x]<=12)
        source = a.get('resolutionSource')
        eligible = bool(stage=='deferred' and status=='needs_review' and not seen
                     and len(ea)==len(eb)==1 and ea!=eb and not (ea|eb)&prior
                     and shared and a['description']!=b['description']
                     and isinstance(source,str) and source.startswith('https://')
                     and source==b.get('resolutionSource'))
        focus = eligible and not (ea|eb)&used
        if eligible:
            example = (tuple(sorted((i,j))),ea|eb,source)
            pool.append(example)
            if focus:
                used.update(ea|eb)
                shortlist.append(example)
        counts[stage,status]+=1
        if stage=='deferred':
            reasons[reason]+=1
            topics[label]+=1
        record = [pin,i,j,k,at,stage,r['retrieval'],label,status,reason,int(seen),int(focus),
                  dumps(shared[:6]),result['certificate_id'],digest([a,b])]
        db.execute('INSERT INTO directions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   [digest(record),*record])
    return dict(snapshot=pin,as_of=utc(at),eligible=len(by),queue=len(known),retrieved=len(ranked),
                gates={g:{z:n for (t,z),n in counts.items() if t==g} for g in sorted(STAGES)},
                source_matched=len(pool),retrieval_order=_breadth(pool[:len(shortlist)]),
                no_repeat_members=_breadth(shortlist),deferred_reasons=dict(reasons),deferred_topics=dict(topics))


def earlier_events(paths, before):
    """Previous public study rosters, not price evidence. Never infer absence elsewhere."""
    studies = []
    for path in paths:
        src = path/'summary.json'
        meta = path/'metadata.ndjson'
        require(src.stat().st_size<=2**20 and meta.stat().st_size<=16*2**20, 'oversized_study')
        report = json.loads(src.read_text())
        versions = [json.loads(line) for line in meta.read_text().splitlines()]
        start, end = epoch(report['started']),epoch(report['ended'])
        require(report['mode']=='LIVE_PUBLIC_DATA' and start<=end<before
                and re.fullmatch('H[1-4]',path.name) and versions, 'invalid_earlier_study')
        enrolled = {mid for pair in report['pairs'] for mid in pair}
        roster = {}
        for sample in versions:
            require(start<=epoch(sample['received_at'])<=end,'metadata_outside_study')
            for mid,m in sample['markets'].items():
                if mid in enrolled:
                    group=sorted(events(m))
                    require(mid==m['id'] and group and group==roster.setdefault(mid,group),
                            'changed_study_members')
        require(set(roster)==enrolled,'missing_study_member')
        studies.append(dict(label=path.name,ended=report['ended'],pin=digest([report,versions]),
                            events=sorted({i for group in roster.values() for i in group})))
    require(len({r['label'] for r in studies})==len(studies),'duplicate_study')
    return studies


def replay(db, snapshots, *, previous=()):
    """One fresh private file. Refuse partial inputs or an existing workspace."""
    require(not db.execute('SELECT 1 FROM sqlite_master').fetchone(),'destination_not_empty')
    require(1<=len(snapshots)<=4,'invalid_snapshot_count')
    verified = [(s,pin,inputs(s,pin)) for s,pin in snapshots]
    times = [s['now'] for s,_,_ in verified]
    require(times==sorted(set(times)), 'unordered_snapshots')
    studies = earlier_events(previous,times[0])
    with db:
        db.execute('BEGIN')
        db.execute('CREATE TABLE legs(pin,id,title,body,PRIMARY KEY(pin,id))')
        db.execute('''CREATE TABLE directions(
            id TEXT PRIMARY KEY,pin,a,b,k,at,stage,kind,category,status,reason,seen,focus,shared,cert,legs,
            UNIQUE(pin,a,b))''')
        db.execute('CREATE TABLE report(body)')
        used = set()
        batches = [_insert(db,s,pin,by,used) for s,pin,by in verified]
        total,keys,deferred,blocked,fresh,hints = db.execute("""
            SELECT count(*),count(DISTINCT k),count(*) FILTER(WHERE stage='deferred'),
              count(*) FILTER(WHERE stage='deferred' AND status='proven'),
              count(*) FILTER(WHERE NOT seen AND status='proven'),count(*) FILTER(WHERE focus)
            FROM directions""").fetchone()
        cohort = {i for r in studies for i in r['events']}
        groups = [set(events(json.loads(a)) | events(json.loads(b))) for a,b in db.execute(
            """SELECT a.body,b.body FROM directions d JOIN legs a ON d.pin=a.pin AND d.a=a.id
               JOIN legs b ON d.pin=b.pin AND d.b=b.id WHERE NOT d.seen AND d.status='proven'""")]
        result = dict(previous=studies,previous_overlap=sum(bool(g&cohort) for g in groups) if studies else None,
                      batches=batches,total=total,unique_keys=keys,deferred=deferred,
                      deferred_proven=blocked,fresh_proven=fresh,reading_list=hints,
                      scope='saturated_template_retrieval_v1',pricing=None,model_calls=0,book_requests=0)
        db.execute("INSERT INTO report VALUES(?)",(dumps(result),))
    return result


# Four post-hoc readings of complete artifacts, including policies beyond rule_hash.
# Ordered pair, pinned to both original inputs. Never part of a validation path.
READINGS = {
    '948772733234625641cb8de59555e747ac53a99b74792ce1da8e152f5a305993': (
        '航运 · 周内单日与七日均值',
        'A 看 12 月 21–27 日是否有一天通行量达到 28。B 看次年 1 月 31 日图表上的七日均值是否达到 22。两者都引用 IMF PortWatch。',
        '12 月该周有一天通行量 28，1 月指定均值为 20。',
        '12 月该周每天通行量均为 20，1 月指定均值为 22。',
        '核对缺报、图表取整、数据更正和当时已公布的日值。'),
    '77d2c02995f933c664a25783a75eb894312790803a89a38f9cf317760b4a5922': (
        '立法 · 总票数与个人投票',
        'A 要求首次合格终局表决有超过 55 票赞成。B 要求指定议员投赞成票。A 还允许无逐人投票记录的口头表决等特例。',
        '两份规则截止前同一次有效记名表决有 56 票赞成，指定议员投反对票。',
        '同一条件下只有 55 票赞成，指定议员在其中。',
        '核对法案定义、首次表决、时间边界及无逐人投票记录时的例外。'),
    'ead94c550abf1e1a53d6d1aa0b3195ea101d2766f2fb5a1516c13cdbb87f6c3e': (
        '地震 · 震级、归属地与发生时间',
        'A 看 2026 年底以前的全球 8.0 级以上地震，起点为创建时刻。B 标题中的本月指 2027 年 1 月，须归属秘鲁并达到 6.0 级。时间按 UTC。',
        '12 月 28 日日本发生 8.1 级地震，次年 1 月秘鲁没有合格地震。',
        'A 的窗口内没有合格地震，1 月 10 日美国地质调查局报告秘鲁 6.5 级地震且未修订。',
        '检查报告、修订及延期规则。假设两份资料均及时公布且结算前不变。'),
    '15c48c321d943e53987a9b438bb0b9482b2ad68317dac19e8fa650a8d0f134d5': (
        '外汇 · 早期区间尚未核清',
        '同一美元兑韩元小时低价。A 要求 2026 年触及 1100 或更低，B 的 1250 门槛只承认创建后至 2027 年底的报价。',
        '若 B 创建前已有合格的 1099，此后始终高于 1250。缺该段原始数据，不能据此否定当前条件下的方向。',
        'A 始终未触及 1100，2027 年出现已确认的小时低价 1200。',
        '先确定 A 的准确起点和截止，再补查 B 创建前的完整小时低价。若排除早段触及，应重新评估 A → B。')
}


def reading(legs):
    if legs not in READINGS:
        return None
    label, finding, forward, reverse, question = READINGS[legs]
    return dict(label=label,finding=finding,open_question=question,witnesses=[
        dict(antecedent=i,consequent=j,scenario=text,paired_payout=(1-a)+b)
        for i,j,text,a,b in [('A','B',forward,1,0),('B','A',reverse,1,0)]])


def _detail(db,row):
    require(row is not None,'discovery_candidate_not_found')
    seq = list(row)
    require(digest(seq[1:])==row['id'],'admission_record_changed')
    a,b = [json.loads(db.execute('SELECT body FROM legs WHERE pin=? AND id=?',
                                 (row['pin'],row[x])).fetchone()[0]) for x in 'ab']
    require(digest([a,b])==row['legs'],'admission_record_changed')
    result = deterministic_review(a,b,row['at'])
    require(result['certificate_id']==row['cert'] and result['status']==row['status']
            and result['reason']==row['reason'],'admission_verdict_changed')
    history = json.loads(db.execute('SELECT body FROM report').fetchone()[0])['previous']
    matched = [r['label'] for r in history if (events(a)|events(b)).intersection(r['events'])]
    return dict(scope='admission',previous=matched if history else None,id=row['id'],a=a,b=b,review=result,category=row['category'],
                reason=row['reason'],status=row['status'],retrieval=row['kind'],family=family(a,b),
                last_review=utc(row['at']),snapshot=row['pin'],stage=row['stage'],prior_pair=bool(row['seen']),
                developer_triage=reading(row['legs']),focus=bool(row['focus']),shared=json.loads(row['shared']))


def search(db, *, search='', category='', status='', page=0, key=None, stage=''):
    filters(status,category,search,page)
    require(stage in STAGES|{'','focus','fresh'},'invalid_admission_filter')
    require(db.execute("SELECT 1 FROM sqlite_master WHERE name='report'").fetchone(),'missing_admission_snapshot')
    if key is not None:
        return _detail(db,db.execute('SELECT * FROM directions WHERE id=?',(key,)).fetchone())
    summary = json.loads(db.execute('SELECT body FROM report').fetchone()[0])
    base = """ FROM directions d JOIN legs a ON a.pin=d.pin AND a.id=d.a
               JOIN legs b ON b.pin=d.pin AND b.id=d.b WHERE 1=1"""
    args = []
    if stage in STAGES:
        base+=' AND d.stage=?'
        args.append(stage)
    elif stage=='focus':
        base+=' AND d.focus'
    elif stage=='fresh':
        base+=" AND NOT d.seen AND d.status='proven'"
    if status:
        base+=' AND d.status=?'
        args.append(status)
    if category:
        base+=' AND d.category=?'
        args.append(category)
    if search:
        base+=" AND (a.title LIKE ? ESCAPE '\\' OR b.title LIKE ? ESCAPE '\\' OR d.a=? OR d.b=?)"
        args.extend([escape_like(search)]*2+[search]*2)
    total = db.execute("SELECT count(*)"+base,args).fetchone()[0]
    fields = 'SELECT d.id,d.stage,d.status,d.category,d.kind,d.at,a.title question_a,b.title question_b'
    rows = db.execute(fields+base+" ORDER BY d.focus DESC,d.at DESC,d.id LIMIT 20 OFFSET ?",(*args,page*20))
    cases = [dict(id=k,label=READINGS[h][0]) for k,h in db.execute(
        f"SELECT id,legs FROM directions WHERE legs IN ({','.join('?' for _ in READINGS)}) ORDER BY at,id",tuple(READINGS))]
    return dict(cases=cases,total=total,rows=[dict(row) for row in rows],page=page,size=20,
                scope='admission',summary=summary,
                categories=[r[0] for r in db.execute('SELECT DISTINCT category FROM directions ORDER BY category')])
