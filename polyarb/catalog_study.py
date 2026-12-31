"""Equal-review-budget metadata experiment. Nomination never authorizes pricing."""
from collections import Counter, defaultdict, deque
from itertools import combinations, zip_longest
import json
import re
import time

from .audit import retrieve
from .coverage import events, sector
from .discovery import family
from .logic import deterministic_review
from .markets import eligibility, rule_hash
from .rotation import identity, plan
from .util import Blocked, dec, digest, epoch, utc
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


NUMBER=r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?'
CUTOFF=re.compile(r'\b(above|below|at least|at most|more than|less than)\s+'
                  rf'(?P<currency>\$?)(?P<amount>{NUMBER})')
SUFFIX_CUTOFF=re.compile(rf'\b(?P<amount>{NUMBER})%?\s+or\s+(?P<direction>higher|lower)\b')
RANK_CUTOFF=re.compile(r'\btop\s+(?P<amount>[1-9][0-9]*)\b')
TREASURY_YIELD=re.compile(rf'will the [0-9]+-year treasury yield (hit|dip below) (?P<amount>{NUMBER})% in 20[0-9]{{2}}\?')
FED_RATE=re.compile(r"will the fed's upper bound reach ([0-9.]+)% or (higher|lower) in 20[0-9]{2}\?")


def threshold_nomination(market, *, expanded=False):
    """Retrieve title threshold variants with matching rule structure for human review only."""
    from .expanded import signature
    title=' '.join(market.get('question','').casefold().split())
    treasury=TREASURY_YIELD.fullmatch(title) if expanded else None
    matches=([(treasury,treasury[1]=='dip below')] if treasury else
             [(part,part[1] in ('below','at most','less than')) for part in CUTOFF.finditer(title)])
    if expanded:
        matches.extend((part,part['direction']=='lower') for part in SUFFIX_CUTOFF.finditer(title))
        matches.extend((part,True) for part in RANK_CUTOFF.finditer(title))
    if len(matches)!=1 or not market.get('description'):
        return None
    match,lower=matches[0]
    value=dec(match['amount'].replace(',',''))
    search=title[:match.start('amount')]+'[cutoff]'+title[match.end('amount'):]
    terms=market
    fed=FED_RATE.fullmatch(title) if expanded else None
    if fed:
        # Only the two comparator clauses vary within this retained rule family.
        side='below' if lower else 'above'
        description,count=re.subn(rf'\bat or {side} {re.escape(match["amount"])}%',f'at or {side} [cutoff]%',
                                   market['description'])
        if count!=2:
            return None
        terms={**market,'description':description}
    if treasury:
        open_clause,close_clause=('less than','is lower than') if lower else ('greater than or equal to','reaches or exceeds')
        description=market['description']
        for clause in (open_clause,close_clause):
            target=f'{clause} {match["amount"]}%'
            if description.count(target)!=1:
                return None
            description=description.replace(target,f'{clause} [cutoff]%',1)
        terms={**market,'description':description}
    if expanded:
        context=[market.get(k) for k in ('resolutionMechanism','missingDataPolicy','voidPolicy',
                 'cancellationPolicy','clarifications','additionalContext')]
        key=digest([signature(terms),context])
    else:
        key=signature(terms)
    return (key,search),-value if lower else value


def deadline_nomination(market):
    """Exact outcome retrieval. A title deadline cannot establish implication."""
    title=market['question'].casefold()
    matches=list(DEADLINE.finditer(title))
    if len(matches)!=1:
        return None
    match=matches[0]
    bound,date=match[0].split(maxsplit=1)
    if date.startswith('the end of '):
        bound+=' the end of'
        date=date.removeprefix('the end of ')
    body=market['description']
    # Date-specific texts qualify only when the one occurrence labels the
    # explicit decision deadline. Other dated exceptions remain significant.
    term=re.compile(r'(?<![\w])'+re.escape(date)+r'(?![\w])',re.I)
    found=list(term.finditer(body))
    if len(found)==1 and re.match(r',? 11:59 PM ET\b',body[found[0].end():],re.I):
        body=term.sub('[deadline]',body,count=1)
    title=' '.join((title[:match.start()]+bound+' [deadline]'+title[match.end():]).split())
    conditions=[market.get(k) for k in ('resolutionSource','version','resolutionMechanism',
                'fallbackResolutionType','missingDataPolicy','voidPolicy','cancellationPolicy',
                'clarifications','additionalContext')]
    return digest([title,body,conditions]),epoch(market['endDate'])


def frontier_pairs(groups):
    """Yield one nearest distinct cutoff pair per reviewed retrieval group."""
    for (family_key,pattern),members in sorted(groups.items()):
        sequence=sorted(members,key=lambda row:(row[0],str(row[1]['id'])))
        pairs=[(upper[0]-lower[0],str(upper[1]['id']),str(lower[1]['id']),upper,lower)
               for lower,upper in zip(sequence,sequence[1:]) if lower[0]<upper[0]]
        if pairs:
            yield family_key,pattern,min(pairs,key=lambda item:item[:3])[3:]


def cross_event_deadlines(groups):
    by_anchor=defaultdict(list)
    for (key,anchor),members in groups.items():
        by_anchor[anchor].extend((key,member) for member in members)
    for anchor,members in sorted(by_anchor.items()):
        ordered=sorted(members,key=lambda item:(item[1][0],str(item[1][1]['id'])))[:16]
        choices=[(date[0]-early[0],str(early[1]['id']),str(date[1]['id']),date,early)
                 for (left,early),(right,date) in combinations(ordered,2)
                 if left!=right and early[0]<date[0]]
        if choices:
            later,earlier=min(choices,key=lambda item:item[:3])[3:]
            yield family(earlier[1],later[1]),anchor,(later,earlier)


def group_events(key):
    return set(key[7:].split(',')) if key.startswith('events:') else set()


PORTFOLIO_TAGS = {
    'business': 'business', 'economy': 'economy', 'geopolitics': 'geopolitics',
    'politics': 'politics', 'science': 'science', 'tech': 'technology',
}


def portfolio_topic(a, b, tags_by_market):
    left, right = sector(a), sector(b)
    if left == right and left != 'unknown':
        return left, 'title_bucket'
    confirmed = tags_by_market.get(str(a['id']), set()) & tags_by_market.get(str(b['id']), set())

    def tags(market):
        return {(str(tag.get('id')), tag['slug']) for tag in market.get('tags') or []
                if isinstance(tag, dict) and isinstance(tag.get('slug'), str)}

    confirmed_ids = {str(value) for value in confirmed}
    labels = {PORTFOLIO_TAGS[slug] for tag_id, slug in tags(a) & tags(b)
              if slug in PORTFOLIO_TAGS and tag_id in confirmed_ids}
    if len(labels) == 1:
        return labels.pop(), 'confirmed_topic_tag'
    return 'unknown', 'unclassified'


def treasury_curve_subject(market):
    title = market.get('question', '').casefold().strip()
    if not TREASURY_YIELD.fullmatch(title):
        return None
    tenor, year = title.split()[2], title[-5:-1]
    source = ('https://home.treasury.gov/resource-center/data-chart-center/interest-rates/'
              f'TextView?type=daily_treasury_yield_curve&field_tdr_date_value={year}')
    rule = (market.get('description') or '').casefold()
    if market.get('resolutionSource') == source and f'daily {tenor} treasury par yield curve rate' in rule:
        return f'us_treasury_daily_curve:{year}'
    return None


def shared_curve_subject(a, b):
    subject = treasury_curve_subject(a)
    return subject if subject and subject == treasury_curve_subject(b) else None


def portfolio_order(leads, counts):
    """Interleave by already admitted volume. Rejected placements consume no slot."""
    queues = defaultdict(deque)
    for topic, placement in leads:
        queues[topic].append(placement)
    while queues:
        topic = min(queues, key=lambda name: (name == 'unknown', counts[name]))
        placement = queues[topic].popleft()
        if not queues[topic]:
            del queues[topic]
        yield topic, placement


def verified_frontier(db, view, run, *, limit=12, now=None, include_retained=False,
                      expand_retrieval=False, tagged_sample=False, balance_portfolio=False):
    """Archive new representatives. Older catalog rules only nominate a refresh."""
    from .expanded import predicate
    from .research_explorer import exists

    if type(limit) is not int or not 1<=limit<=12:
        raise Blocked('invalid_frontier_limit')
    if tagged_sample and (not include_retained or not expand_retrieval):
        raise Blocked('tagged_sample_requires_expanded_retained_frontier')
    if balance_portfolio and not tagged_sample:
        raise Blocked('balanced_portfolio_requires_tagged_sample')
    now=time.time() if now is None else now
    cfg=run['config']
    fresh_after=now-cfg['catalog_ttl_seconds']
    discovery_after=now-cfg['discovery_pool_ttl_seconds'] if include_retained else fresh_after
    with view.connect() as source:
        if not exists(source,'quoted_groups'):
            raise Blocked('frontier_quote_history_unavailable')
        quoted={row[0] for row in source.execute('SELECT family FROM quoted_groups')}
    archive=db.execute("SELECT json_extract(body,'$.candidate.family'), "
                       "json_extract(body,'$.candidate.deadline_anchor'), "
                       "json_extract(body,'$.candidate.portfolio_subject'), sector FROM nominations "
                       "WHERE json_extract(body,'$.candidate.retrieval') IN "
                       "('verified_event_frontier','threshold_review_frontier','deadline_review_frontier','cross_event_deadline_review_frontier')").fetchall()
    reviewed={row[0] for row in archive}
    known_anchors={row[1] for row in archive if row[1]}
    known_subjects={row[2] for row in archive if row[2]}
    portfolio_counts=Counter(row[3] for row in archive)
    quoted_events={event for key in quoted for event in group_events(key)}
    reviewed_events={event for key in reviewed for event in group_events(key)}
    candidates=defaultdict(list)
    nominations=defaultdict(list)
    deadlines=defaultdict(list)
    excluded=Counter()
    tags_by_market=defaultdict(set)
    if tagged_sample:
        for mid,tag_id in db.execute('SELECT id,confirmed_tag FROM latest_members WHERE confirmed_tag IS NOT NULL'):
            tags_by_market[mid].add(tag_id)
        category_filter="category NOT IN ('crypto','sports') AND id IN (SELECT id FROM latest_members WHERE confirmed_tag IS NOT NULL)"
    else:
        category_filter="category NOT IN ('crypto','sports','unknown')"
    searched=0
    for row in db.execute("SELECT * FROM markets WHERE seen BETWEEN ? AND ? "
            "AND status='eligible' AND "+category_filter+" ORDER BY id",
            (discovery_after,now)):
        searched+=1
        market=unpack(row)
        if not market.get('_orbit_full_source'):
            excluded['no_full_rules']+=1
            continue
        ids=events(market)
        subject=treasury_curve_subject(market) if balance_portfolio else None
        if subject and ids & (quoted_events|reviewed_events):
            known_subjects.add(subject)
        try:
            eligibility(market,now,cfg)
            rule=predicate(market) if row['category']!='unknown' else None
        except (Blocked,TypeError,ValueError,KeyError):
            excluded['invalid_or_ineligible']+=1
            continue
        if len(ids)!=1:
            excluded['no_single_event']+=1
            continue
        key=family(market,market)
        deadline=deadline_nomination(market) if include_retained else None
        if deadline:
            anchor,close=deadline
            if ids & quoted_events:
                known_anchors.add(anchor)
            elif key not in reviewed and (not expand_retrieval or not ids&reviewed_events):
                deadlines[key,anchor].append((close,market,row['seen']))
        if key in quoted or key in reviewed or expand_retrieval and ids&(quoted_events|reviewed_events):
            excluded['existing_family']+=1
            continue
        if rule:
            candidates[key,rule.group].append((rule.rank,market,row['seen']))
        elif include_retained:
            lead=threshold_nomination(market,expanded=expand_retrieval)
            if lead:
                pattern,rank=lead
                nominations[key,pattern].append((rank,market,row['seen']))
            elif not deadline:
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
            subject=shared_curve_subject(a,b) if balance_portfolio else None
            if subject and subject in known_subjects:
                excluded['existing_portfolio_subject']+=1
                continue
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
            if balance_portfolio:
                topic,c['topic_source']=portfolio_topic(a,b,tags_by_market)
                if subject:
                    c['portfolio_subject']=subject
            else:
                topic=sector(a)
            item=dict(candidate=c,markets=[a,b],review=review,as_of=utc(now),catalog_observed_at=dates)
            version=digest([hi,lo,rule_hash(a),rule_hash(b)])
            if db.execute('INSERT OR IGNORE INTO nominations VALUES(?,?,?,?,?)',
                    (version,topic,status,now,json.dumps(item,ensure_ascii=False))).rowcount:
                by_topic[topic]+=1
                statuses[status]+=1
                staged[key]=dict(a=hi,b=lo,sector=topic,status=status)
                portfolio_counts[topic]+=1
                if subject:
                    known_subjects.add(subject)
            break
    deadline_pairs_ready=list(frontier_pairs(deadlines))
    extra=list(cross_event_deadlines(deadlines)) if expand_retrieval else []
    lead_sequences=zip_longest(frontier_pairs(nominations),deadline_pairs_ready,extra)

    def labelled_leads():
        for leads in lead_sequences:
            for kind,placement in zip(('threshold','deadline','cross_event_deadline'),leads):
                if not placement:
                    continue
                _,_,(higher,lower)=placement
                first,second=(higher,lower) if kind=='threshold' else (lower,higher)
                a,b=first[1],second[1]
                topic,source=(portfolio_topic(a,b,tags_by_market) if balance_portfolio
                              else (sector(a),None))
                yield topic,(kind,placement,first,second,source)

    # Rule-proved representatives go first. The experimental budget is only
    # spent when a new nomination is written to the shared archive.
    ordered_leads=labelled_leads()
    if balance_portfolio:
        ordered_leads=portfolio_order(ordered_leads,portfolio_counts)
    for topic,(kind,placement,first,second,source) in ordered_leads:
        if len(staged)>=available:
            break
        key,anchor,_=placement
        is_deadline=kind in ('deadline','cross_event_deadline')
        staged_events={e for k in staged for e in group_events(k)} if expand_retrieval else set()
        if key in staged or group_events(key)&staged_events or is_deadline and anchor in known_anchors:
            continue
        a,b=first[1],second[1]
        subject=shared_curve_subject(a,b) if balance_portfolio else None
        if subject and subject in known_subjects:
            excluded['existing_portfolio_subject']+=1
            continue
        left,right=str(a['id']),str(b['id'])
        c=dict(a=left,b=right,family=key,retrieval=kind+'_review_frontier')
        if is_deadline:
            c['deadline_anchor']=anchor
        if tagged_sample:
            c['official_tags']=sorted(tags_by_market[left]&tags_by_market[right])
        if source:
            c['topic_source']=source
        if subject:
            c['portfolio_subject']=subject
        review=dict(status='unreviewed',reason='shared_rule_'+kind+'_candidate')
        if is_deadline:
            from .deadline_windows import nomination_dates
            if nomination_dates(a,b)['state']=='order_conflict':
                review['reason']='deadline_order_conflict'
        item=dict(candidate=c,markets=[a,b],review=review,as_of=utc(now),
                  catalog_observed_at=[utc(first[2]),utc(second[2])])
        version=digest([left,right,rule_hash(a),rule_hash(b)])
        if db.execute('INSERT OR IGNORE INTO nominations VALUES(?,?,?,?,?)',
                (version,topic,'unreviewed',now,json.dumps(item,ensure_ascii=False))).rowcount:
            by_topic[topic]+=1
            statuses['unreviewed']+=1
            staged[key]=dict(a=left,b=right,sector=topic,status='unreviewed')
            portfolio_counts[topic]+=1
            if expand_retrieval:
                staged[key]['retrieval']=c['retrieval']
            if is_deadline:
                known_anchors.add(anchor)
            if subject:
                known_subjects.add(subject)
    stats=dict(at=utc(now),source_run=run['id'],searched_markets=searched,excluded=dict(excluded),
               candidate_families=len({key for (key,_),group in (*candidates.items(),*nominations.items(),*deadlines.items())
                                       if len(group)>1}),
               already_quoted_family_records=len(quoted),proof_checks=dict(policies),
               available_slots=available,review_budget=review_budget,persisted_event_families=len(staged),
               retained_event_families=len(reviewed)+len(staged),include_retained=include_retained,
               deadline_markets=sum(len(group) for group in deadlines.values()),
               deadline_anchors=len({anchor for _,anchor,_ in deadline_pairs_ready}),
               by_topic=dict(by_topic),by_status=dict(statuses),placements=staged,model_calls=0,book_calls=0)
    if expand_retrieval:
        stats.update(expanded_retrieval=True,cross_event_deadline_anchors=len(extra))
    if tagged_sample:
        stats['tagged_sample']=True
    if balance_portfolio:
        stats['balanced_portfolio']=True
    put(db,'verified_frontier',stats)
    return stats
