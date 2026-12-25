"""Equal-review-budget metadata experiment. Nomination never authorizes pricing."""
from collections import Counter, defaultdict
from itertools import combinations
import json
import re
import time

from .audit import retrieve
from .coverage import events, sector
from .discovery import family
from .logic import deterministic_review
from .markets import eligibility, rule_hash
from .rotation import identity, plan
from .util import Blocked, dec, digest, utc
from .market_catalog import put, unpack

# Only dates in the title are used for retrieval. No inference from a redacted rule.
DEADLINE=re.compile(r'\b(?:by|before)\s+(?:the end of\s+)?(?:'
    r'(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|'
    r'sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:,?\s+20\d{2})?'
    r'|20\d{2}-\d{2}-\d{2})\b',re.I)


def deadline_pairs(markets):
    matching=defaultdict(list)
    for mid,m in markets.items():
        title=m.get('question','').casefold()
        dates=list(DEADLINE.finditer(title))
        if len(dates)==1 and sector(m) not in ('sports','crypto','unknown'):
            matching[DEADLINE.sub(' [deadline]',title)].append(mid)
    for group in matching.values():
        for a,b in combinations(group[:16],2):
            if events(markets[a]) and events(markets[b]) and events(markets[a]).isdisjoint(events(markets[b])):
                for left,right in ((a,b),(b,a)):
                    yield dict(a=left,b=right,retrieval='cross_event_deadline',priority=3)


def choose_balanced(rows, markets, prior, quota):
    """One eligible direction per event-family bucket before revisiting it."""
    grouped=defaultdict(list)
    for c in rows:
        grouped[c['family']].append(c)
    for rows in grouped.values():
        rows.sort(key=lambda c:(identity(c) in prior,c['priority'],c['a'],c['b']))
    levels=[]
    for group in grouped.values():
        for level,c in enumerate(group):
            levels.append((level, identity(c) in prior, c['priority'],c['a'],c['b'],c))
    return [item[-1] for item in sorted(levels,key=lambda item:item[:-1])[:quota]]


def experiment(db, view, run, *, review_limit=120, now=None):
    now=time.time() if now is None else now
    cfg=run['config']
    oldest=now-cfg['catalog_ttl_seconds']
    rows=db.execute("SELECT * FROM markets WHERE seen BETWEEN ? AND ? AND status='eligible' ORDER BY seen DESC,id LIMIT 800",
                    (oldest,now))
    markets={}
    for row in rows:
        market=unpack(row)
        if not market.get('_orbit_full_source'):
            continue
        try:
            eligibility(market,now,cfg)
        except Blocked:
            continue
        markets[str(market['id'])]=market
    baseline,_=retrieve(list(markets.values()),cfg,templates=True)
    arms={'existing_retrieval':baseline,'event_first':[*baseline,*deadline_pairs(markets)]}
    for name,ranked in arms.items():
        unique={}
        for c in ranked:
            a,b=c['a'],c['b']
            unique.setdefault((a,b),dict(c,family=family(markets[a],markets[b])))
        arms[name]=list(unique.values())
    prior={}
    recorded=set()
    with view.connect() as source:
        for lo,hi,last_at in source.execute('SELECT lo,hi,last_at FROM quoted_pairs'):
            if last_at<=now:
                prior[(lo,hi)]=last_at
        recorded={(a,b) for a,b in source.execute('SELECT a,b FROM discovery_queue WHERE a!=b')}
    quota=min(review_limit,*(len(rows) for rows in arms.values()))
    # This arm reproduces ranking with a cold review queue; deployed admission
    # depends on previous revisions and is observed separately from this test.
    arms['existing_retrieval']=arms['existing_retrieval'][:quota]
    broad=choose_balanced(arms['event_first'],markets,prior,quota)
    arms['event_first']=broad
    core=arms['existing_retrieval'][:quota*3//4]
    used={(c['a'],c['b']) for c in core}
    arms['core_plus_exploration']=core+[c for c in broad if (c['a'],c['b']) not in used][:quota-len(core)]
    result={}
    keep={}
    for name,chosen in arms.items():
        verdicts=Counter()
        topics=defaultdict(Counter)
        proven=[]
        seen=Counter()
        groups=set()
        for c in chosen:
            a,b=(markets[c[key]] for key in 'ab')
            proof=deterministic_review(a,b,now)
            outcome=proof['status']
            topic_a,topic_b=sector(a),sector(b)
            topic=topic_a if topic_a==topic_b else 'cross_domain'
            topics[topic]['reviewed']+=1
            topics[topic][outcome]+=1
            verdicts[outcome]+=1
            groups.add(c['family'])
            seen[c['retrieval']]+=1
            if outcome=='proven':
                proven.append(c)
            if name!='existing_retrieval' and (c['a'],c['b']) not in recorded:
                keep[(c['a'],c['b'])]=(topic,c,a,b,proof)
        limited={**cfg,'max_book_pairs':min(12,cfg['max_book_pairs'])}
        picks=plan(proven,[],markets,limited,prior,now)
        result[name]=dict(reviewed=len(chosen),by_verdict=dict(verdicts),by_retrieval=dict(seen),
            by_topic=dict(topics),event_groups=len(groups-{'unclassified'}),quote_slots=limited['max_book_pairs'],
            planned_requests=len(picks),planned_first=sum(identity(c) not in prior for c in picks),
            planned_event_groups=len({c['family'] for c in picks if c['family']!='unclassified'}),
            valid_quotes=None,used_book_requests=0)
    already=db.execute('SELECT count(*) FROM nominations').fetchone()[0]
    appended=0
    for topic,c,a,b,proof in keep.values():
        if already+appended>=1200:
            break
        key=digest([c['a'],c['b'],rule_hash(a),rule_hash(b)])
        item=dict(candidate=c,markets=[a,b],review=proof,as_of=utc(now))
        appended+=db.execute('INSERT OR IGNORE INTO nominations VALUES(?,?,?,?,?)',
                             (key,topic,proof['status'],now,json.dumps(item,ensure_ascii=False))).rowcount
    summary=dict(at=utc(now),collector_run=run['id'],fresh_markets=len(markets),
                 equal_review_budget=quota,arms=result,new_nominations=appended,
                 novel_directions_not_in_original_queue=len(keep),model_calls=0,book_calls=0)
    put(db,'last_experiment',summary)
    return summary


CUTOFF=re.compile(r'\b(above|below|at least|at most|more than|less than)\s+'
                  r'(?P<currency>\$?)(?P<amount>(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)')


def threshold_nomination(market):
    """Retrieve exact-rule, same-title threshold variants for human review only."""
    from .expanded import signature
    title=' '.join(market.get('question','').casefold().split())
    matches=list(CUTOFF.finditer(title))
    if len(matches)!=1 or not market.get('description'):
        return None
    m=matches[0]
    value=dec(m['amount'].replace(',',''))
    rank=-value if m[1] in ('below','at most','less than') else value
    search=title[:m.start('amount')]+'[cutoff]'+title[m.end('amount'):]
    return (signature(market),search),rank


def verified_frontier(db, view, run, *, limit=12, now=None, include_retained=False):
    """Archive new representatives. Older catalog rules only nominate a refresh."""
    from .expanded import predicate
    from .research_explorer import exists

    if type(limit) is not int or not 1<=limit<=12:
        raise Blocked('invalid_frontier_limit')
    now=time.time() if now is None else now
    cfg=run['config']
    fresh_after=now-cfg['catalog_ttl_seconds']
    discovery_after=now-cfg['discovery_pool_ttl_seconds'] if include_retained else fresh_after
    with view.connect() as source:
        if not exists(source,'quoted_groups'):
            raise Blocked('frontier_quote_history_unavailable')
        quoted={row[0] for row in source.execute('SELECT family FROM quoted_groups')}
    reviewed={row[0] for row in db.execute(
        "SELECT DISTINCT json_extract(body,'$.candidate.family') FROM nominations "
        "WHERE json_extract(body,'$.candidate.retrieval') IN ('verified_event_frontier','threshold_review_frontier')")}
    candidates=defaultdict(list)
    nominations=defaultdict(list)
    excluded=Counter()
    searched=0
    for row in db.execute("SELECT * FROM markets WHERE seen BETWEEN ? AND ? "
            "AND status='eligible' AND category NOT IN ('crypto','sports','unknown') ORDER BY id",
            (discovery_after,now)):
        searched+=1
        market=unpack(row)
        if not market.get('_orbit_full_source'):
            excluded['no_full_rules']+=1
            continue
        try:
            eligibility(market,now,cfg)
            ids=events(market)
            rule=predicate(market)
        except (Blocked,TypeError,ValueError,KeyError):
            excluded['invalid_or_ineligible']+=1
            continue
        if len(ids)!=1:
            excluded['no_single_event']+=1
            continue
        key=family(market,market)
        if key in quoted or key in reviewed:
            excluded['existing_family']+=1
            continue
        if rule:
            candidates[key,rule.group].append((rule.rank,market,row['seen']))
        elif include_retained:
            lead=threshold_nomination(market)
            if lead:
                pattern,rank=lead
                nominations[key,pattern].append((rank,market,row['seen']))
            else:
                excluded['no_matching_reviewed_predicate_or_threshold']+=1
        else:
            excluded['no_reviewed_single_event_predicate']+=1

    # Nearest eligible cutoffs. Use a single successful proof per event ID,
    # even when the event contains more than one measurement or direction.
    staged={}
    by_topic=Counter()
    statuses=Counter()
    policies=Counter()
    already=db.execute('SELECT count(*) FROM nominations').fetchone()[0]
    available=min(limit,max(0,1200-already))
    review_budget=4*limit
    for (key,_),members in sorted(candidates.items()):
        if len(staged)>=available or sum(policies.values())>=review_budget:
            break
        if key in staged:
            continue
        members.sort(key=lambda member:(member[0],str(member[1]['id'])))
        ordered=sorted(((min(high[2],low[2])<fresh_after,high[0]-low[0],
                        str(high[1]['id']),str(low[1]['id']),high,low)
            for low,high in zip(members,members[1:]) if low[0]<high[0]),key=lambda item:item[:4])
        for archive_only,_,hi,lo,high,low in ordered:
            a,b=high[1],low[1]
            if sum(policies.values())>=review_budget:
                break
            result=deterministic_review(a,b,now)
            policies[result['status']]+=1
            if result['status']!='proven':
                continue
            c=dict(a=hi,b=lo,family=key,retrieval='verified_event_frontier')
            dates=[utc(high[2]),utc(low[2])]
            if archive_only:
                status='needs_evidence'
                review=dict(status=status,reason='retained_rules_require_current_refresh',
                            frozen_logic=result,catalog_observed_at=dates)
            else:
                status='proven'
                review=result
            item=dict(candidate=c,markets=[a,b],review=review,as_of=utc(now),catalog_observed_at=dates)
            topic=sector(a)
            version=digest([hi,lo,rule_hash(a),rule_hash(b)])
            if db.execute('INSERT OR IGNORE INTO nominations VALUES(?,?,?,?,?)',
                    (version,topic,status,now,json.dumps(item,ensure_ascii=False))).rowcount:
                by_topic[topic]+=1
                statuses[status]+=1
                staged[key]=dict(a=hi,b=lo,sector=topic,status=status)
            break
    for (key,_),members in sorted(nominations.items()):
        if len(staged)>=available:
            break
        if key in staged:
            continue
        sequence=sorted(members,key=lambda row:(row[0],str(row[1]['id'])))
        pairs=[(high[0]-low[0],str(high[1]['id']),str(low[1]['id']),high,low)
               for low,high in zip(sequence,sequence[1:]) if low[0]<high[0]]
        if not pairs:
            continue
        _,hi,lo,high,low=min(pairs,key=lambda item:item[:3])
        a,b=high[1],low[1]
        c=dict(a=hi,b=lo,family=key,retrieval='threshold_review_frontier')
        review=dict(status='unreviewed',reason='shared_rule_threshold_candidate')
        item=dict(candidate=c,markets=[a,b],review=review,as_of=utc(now),
                  catalog_observed_at=[utc(high[2]),utc(low[2])])
        topic=sector(a)
        version=digest([hi,lo,rule_hash(a),rule_hash(b)])
        if db.execute('INSERT OR IGNORE INTO nominations VALUES(?,?,?,?,?)',
                (version,topic,'unreviewed',now,json.dumps(item,ensure_ascii=False))).rowcount:
            by_topic[topic]+=1
            statuses['unreviewed']+=1
            staged[key]=dict(a=hi,b=lo,sector=topic,status='unreviewed')
    stats=dict(at=utc(now),source_run=run['id'],searched_markets=searched,excluded=dict(excluded),
               candidate_families=len({key for (key,_),group in (*candidates.items(),*nominations.items())
                                       if len(group)>1}),
               already_quoted_family_records=len(quoted),proof_checks=dict(policies),
               available_slots=available,review_budget=review_budget,persisted_event_families=len(staged),
               retained_event_families=len(reviewed)+len(staged),include_retained=include_retained,
               by_topic=dict(by_topic),by_status=dict(statuses),placements=staged,model_calls=0,book_calls=0)
    put(db,'verified_frontier',stats)
    return stats
