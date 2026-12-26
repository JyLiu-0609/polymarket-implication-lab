"""Read-only audit of saved follow-up ticks. Never produces a quote or order."""
from collections import Counter
import math

from .health import coverage_interval, stream_live
from .util import Blocked, digest, epoch, utc

TIMING = ('stale_book', 'asynchronous_books')
PRICED = ('no_positive_size', 'positive_conditional_quote')
WINDOWS = {'early':[2,3,4,5], 'spread':[2,10,20,30]}


def quote_stage(view, run):
    """A legacy run can be visible before the summary for the same ID."""
    if not run:
        return 'unknown', None
    follow = run.get('stream_observation')
    if not follow:
        if run.get('publication')=='final':
            return 'snapshot_final', None
        if run.get('config',{}).get('discovery_stream_seconds'):
            return 'initial_only', None
        return 'snapshot', None
    summary = view.get('scout_round',run['id'])
    try:
        if (not summary or summary['id']!=run['id'] or summary['at']!=run['finished_at']
                or summary['stream']!=follow or follow['run']!=run['id']
                or epoch(follow['finished_at'])<epoch(run['finished_at'])):
            return 'unconfirmed', None
        stage = 'follow_complete' if follow['state']=='completed' else 'follow_partial'
        return stage, follow['finished_at']
    except (KeyError, TypeError, Blocked, ValueError, OverflowError):
        return 'unconfirmed', None


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def validate_stream_refs(row,candidate,clock):
    require(stream_live(clock['stream'],clock['at']) and clock['stream'].get('connection_healthy') is True
            and clock['stream'].get('connection_session'), 'missing_live_session')
    refs = row.get('refs') or []
    require(len(refs)==2 and refs[0]['tape_session'] and refs[0]['tape_session']==refs[1]['tape_session']
            and all(type(x['seq']) is int and x['seq']>0 and x['file'] for x in refs), 'invalid_stream_refs')
    sources = candidate.get('constraint_ids') or []
    require(len(sources)==2 and all(sources) and len(set(sources))==2
            and sources==row.get('constraints'), 'wrong_constraint_sources')


def validate_tick(row, candidate, clock):
    status = row['status']
    require(isinstance(status,str) and status and type(row['synchronized']) is bool, 'bad_status')
    priced = status in PRICED
    require(('best' in row)==priced, 'price_status_conflict')
    if status in TIMING or row['synchronized'] or priced:
        validate_stream_refs(row,candidate,clock)
    if status=='empty_ask_book' or status.startswith('no_feasible_size:'):
        require(row['synchronized'], 'size_without_sync')
    if status in (*TIMING,'waiting_for_depth','stale_metadata','connection_mismatch'):
        require(not row['synchronized'], 'clock_status_conflict')
    if priced:
        require(row['synchronized'] and float(row['best']['quantity'])>0
                and math.isfinite(float(row['best']['quantity'])), 'missing_price_evidence')
    return status


def _diagnose(rows,ticks):
    """Summarize retained checks. A changed tape pointer is not a new price or a clock."""
    if not rows:
        return None
    aligned=[]
    blocked=Counter()
    changes=[0,0]
    comparable=0
    previous=None
    last={}
    for k,(row,tick) in enumerate(zip(rows,ticks,strict=True),1):
        status=row['status']
        if row['synchronized']:
            aligned.append(k)
            if status not in PRICED:
                blocked[status]+=1
        # Count only validated references. Missing depth, a long gap or a new
        # connection cannot be interpreted as an update of either leg.
        current=None
        if row['synchronized'] or status in TIMING:
            refs=row['refs']
            session=tick['stream']['connection_session']
            current=(session,refs[0]['tape_session'])
            seq=[ref['seq'] for ref in refs]
            if current in last:
                old=last[current]
                require(all(n>=o for n,o in zip(seq,old)), 'backwards_depth_reference')
                if previous==current and coverage_interval(ticks[k-2],tick,2)[0]>0:
                    comparable+=1
                    for i in (0,1):
                        changes[i]+=seq[i]>old[i]
            last[current]=seq
        previous=current
        if k==5:
            early=changes.copy() if comparable else None
    return dict(stage='priced' if len(aligned)>sum(blocked.values()) else
                'synchronized_unpriced' if aligned else 'no_sync',
                synchronized_ticks=aligned,after_sync=dict(blocked),
                changes=changes if comparable else None,comparable=comparable,early=early)


def audit(summary, run, ticks):
    """Reconcile existing decisions and timed rows, without replaying raw depth."""
    unknown = dict(id=summary.get('id'), at=summary.get('at'),state='unknown',
                   requests=len(summary['checks']) if isinstance(summary.get('checks'),list) else None)
    try:
        return _audit(summary,run,ticks)
    except Blocked as e:
        return dict(unknown,reason=str(e))
    except (KeyError,ValueError,TypeError,AttributeError,IndexError,OverflowError,OSError):
        return dict(unknown,reason='incomplete_trace')


def _audit(summary, run, ticks):
    require(run, 'not_retained')
    s = summary['stream']
    require(run['mode']=='LIVE_PUBLIC_DATA_PAPER_ONLY' and run['id']==summary['id']==s['run']
            and run['finished_at']==summary['at'] and run['stream_observation']==s, 'wrong_round')
    require(s['state']=='completed' and s['observation_only'] is False, 'not_completed')
    require(s['interval_seconds']==2 and s['requested_seconds']==60 and s['ticks']==len(ticks)==30,
            'different_or_short_window')
    start,end = epoch(s['started_at']),epoch(s['finished_at'])
    require(epoch(summary['at'])<=start<end, 'invalid_times')
    candidates = [c for c in run['candidates'] if 'first_quote' in c]
    by_id = {c['id']:c for c in candidates}
    require(len(by_id)==len(candidates)==run['quote_attempts']==summary['first']+summary['repeat']
            and sum(c['first_quote'] is True for c in candidates)==summary['first']
            and [[c[k] for k in ('a','b','family','first_quote','status')] for c in candidates]==summary['checks']
            and sum(c['status'] in PRICED for c in candidates)==run['valid_quotes']==summary['valid'],
            'inconsistent_requests')
    require(not any(c.get('proof_withdrawn') for c in candidates), 'withdrawn_proof')
    series = {}
    evidence = {}
    seen = Counter()
    times = []
    synchronized = set()
    covered = 0.
    previous = None
    for tick in ticks:
        require(tick and tick['session']==run['id'], 'missing_or_wrong_tick')
        at = tick['at']
        require(math.isfinite(at) and start-1e-6<=at<=min(start+60,end)
                and (previous is None or at>previous['at']), 'invalid_times')
        covered += coverage_interval(previous,tick,2)[0]
        previous = tick
        times.append(at-start)
        ids = {r['id'] for r in tick['rows']}
        require(len(ids)==len(tick['rows'])==s['admitted'] and ids<=by_id.keys()
                and (len(times)==1 or ids==series.keys()), 'inconsistent_members')
        for row in tick['rows']:
            cid = row['id']
            status = validate_tick(row,by_id[cid],tick)
            series.setdefault(cid,[]).append(status)
            evidence.setdefault(cid,[]).append(row)
            seen[status]+=1
            if row['synchronized']:
                synchronized.add(cid)
    require(dict(seen)==s['observations'] and len(synchronized)==s['synchronized_pairs']
            and abs(covered-s['covered_seconds'])<=0.001, 'inconsistent_observations')
    require(sum(any(v in PRICED for v in q) for q in series.values())==s['valid_pairs'],
            'inconsistent_priced_count')
    entries=[]
    for c in candidates:
        initial = c.get('initial_quote',c.get('initial',c))
        why = initial.get('quote_error') or initial['status']
        statuses = series.get(c['id'])
        slots = [i+1 for i,x in enumerate(statuses or []) if x in PRICED]
        if why in TIMING:
            require(bool(slots)==(c['status'] in PRICED), 'upgrade_mismatch')
            if slots:
                k = c['stream_tick']
                require(k in slots and statuses[k-1]==c['status']
                        and utc(ticks[k-1]['at'])==c['stream_checked_at'], 'wrong_upgrade_tick')
        entries.append(dict(id=c['id'],a=c['a'],b=c['b'],group=c['family'],initial=why,final=c['status'],
                            diagnosis=_diagnose(evidence.get(c['id']),ticks) if why in TIMING else None,
                            observations=statuses,priced_ticks=slots if statuses else None))
    limits=[run.get('config',{}).get(key) for key in ('max_book_age_seconds','max_book_skew_seconds')]
    pin=digest([run['id'],limits,summary['checks'],entries,ticks])
    return dict(state='recorded',clock_pin=pin,id=run['id'],at=summary['at'],started=s['started_at'],ended=s['finished_at'],
                requests=len(candidates),elapsed=times,covered=round(covered,3),entries=entries)


def decision_markets(view, run, c, markets, at):
    """Keep versioned decision pins distinct from the pre-ledger round cache."""
    from .util import digest
    linked = any(k in c for k in ('decision_metadata', 'decision_books', 'decision_at'))
    versioned = any(k in run for k in ('code_id', 'attempt', 'publication', 'config_id'))
    if not linked and not versioned and not {'certificate','certificate_id'}.intersection(c['review']):
        return markets[c['a']], markets[c['b']], 'legacy_round'
    if versioned:
        require(run.get('config_id') == digest(run['config']), 'decision_config_mismatch')
    refs = c.get('decision_metadata')
    require(isinstance(refs,list) and len(refs)==2 and all(isinstance(k,str) and k for k in refs)
            and refs[0]!=refs[1] and c.get('decision_at')==at
            and c.get('decision_books')==c['book_ids'], 'decision_link_mismatch')
    pair = []
    for side,ref in zip('ab',refs):
        market = view.get('market',ref)
        require(market and digest(market)==ref and market['id']==c[side], 'decision_market_mismatch')
        pair.append(market)
    return pair[0], pair[1], 'decision'


def rule_receipt(review, a, b, at, cfg, source):
    """A matched spend alone never supplies a missing proof or notice."""
    from .certificates import check_binding, check_pair_scope, require_checked
    from .logic import deterministic_review
    from .util import digest
    if source=='legacy_round':
        return 'missing_or_mismatched','not_cleared'
    try:
        for market in (a,b):
            require_checked(market,at,cfg)
        check_pair_scope(a,b)
        notices='checked_empty'
    except (KeyError,TypeError,ValueError,AttributeError,ArithmeticError,OSError):
        notices='not_cleared'
    try:
        check_binding(review,a,b)
        known=review['certificate']['as_of']
        require(known<=at and not review.get('history_id'),'unverified_rule_inputs')
        for market in (a,b):
            require_checked(market,known,cfg)
        proof=deterministic_review(a,b,known)
        require(proof['status']=='proven' and digest(proof)==digest(review),'changed_verdict')
        return 'bound',notices
    except (KeyError,TypeError,ValueError,AttributeError,ArithmeticError,OSError):
        return 'missing_or_mismatched',notices


def paired_books(view,c,a,b,tick,row,cfg):
    """Recover the same two depth frames and both original REST constraints."""
    from .pricing import Book
    from .util import digest
    at=tick['at']
    require(len(c['book_ids'])==2,'missing_saved_books')
    books=[]
    for i,(market,side) in enumerate(((a,'no'),(b,'yes'))):
        ref = c['book_ids'][i]
        book = view.get('book',ref)
        require(book and digest(book)==ref and book.get('origin')=='live','missing_saved_books')
        require(book['connection_session']==tick['stream']['connection_session']
                and book['tape_ref']==row['refs'][i]
                and book['constraints_source_snapshot']==c['constraint_ids'][i], 'book_tick_mismatch')
        base = view.get('book',c['constraint_ids'][i])
        require(base and digest(base)==c['constraint_ids'][i] and base.get('origin')=='live'
                and base.get('method') in ('POST /books','GET /book'), 'missing_constraint_sources')
        rest = Book.parse(base,market,side)
        require(0<=rest.received-rest.sent<=cfg['max_request_latency_seconds']
                and 0<=at-rest.received<=cfg['catalog_ttl_seconds']
                and 0<=at-epoch(market['_fetched_at'])<=cfg['catalog_ttl_seconds'],
                'invalid_or_stale_metadata')
        require(all(base['raw'].get(k)==book['raw'].get(k)
                    for k in ('market','asset_id','min_order_size','tick_size','neg_risk')),
                'stream_constraints_differ_from_pair')
        books.append(Book.parse(book,market,side))
    return books


def cost_fields(value):
    keys=('quantity','a','b','fee_a','fee_b','spend','buffer','capital','snapshot_a','snapshot_b',
          'age_a','age_b','skew_seconds','minimum_policy')
    if 'conditions' in value:
        keys+=('conditions',)
    return {k:value[k] for k in keys}


def replay_cost(view,run,candidate,markets,ticks):
    """Check only the actually saved upgrade at its original quantity.

    A recorded outcome may lack current rule evidence. Do not replace it with
    another tick, compute a claimed profit or use these diagnostics in orders.
    """
    from .markets import rule_hash
    from .pricing import quote
    from .util import digest
    c = candidate
    out = dict(state='unknown',certificate='unknown',clarifications='unknown')
    try:
        n = c['stream_tick']
        require(type(n) is int and 1<=n<=len(ticks),'wrong_upgrade_tick')
        tick = ticks[n-1]
        at = tick['at']
        rows = [row for row in tick['rows'] if row['id']==c['id']]
        require(tick['session']==run['id'] and utc(at)==c['stream_checked_at'] and len(rows)==1,
                'wrong_upgrade_tick')
        row = rows[0]
        require(validate_tick(row,c,tick)==c['status'] and c['status'] in PRICED
                and not c.get('proof_withdrawn'), 'wrong_upgrade_status')
        a,b,source = decision_markets(view,run,c,markets,at)
        out['metadata_source']=source
        cfg = run['config']
        for key,market in zip('ab',(a,b)):
            require(c[key]==market['id'] and c['review']['rule_hash_'+key]==rule_hash(market),
                    'changed_rules')
        out['certificate'],out['clarifications']=rule_receipt(c['review'],a,b,at,cfg,source)
        books=paired_books(view,c,a,b,tick,row,cfg)
        saved = c['curve']['best']
        require(digest(saved)==digest(row['best']), 'tick_cost_mismatch')
        check = quote(a,b,*books,saved['quantity'],at,cfg)
        fields=cost_fields(saved)
        require(all(digest(check[k])==digest(x) for k,x in fields.items()),'recomputed_cost_mismatch')
        out['receipt_pin']=digest([run['id'],c['id'],n,at,c['book_ids'],c['constraint_ids'],
                                   c['review'],a,b,cfg,fields])
        return dict(out,state='cost_matched',conditions_recorded='conditions' in saved,tick=n,quantity=check['quantity'],spend=check['spend'],
                    a=check['a']['notional'],b=check['b']['notional'],fee_a=check['a']['fees'],
                    fee_b=check['b']['fees'],buffer=check['buffer'])
    except Blocked as e:
        return dict(out,reason=str(e))
    except (KeyError,AttributeError,TypeError,ValueError,ArithmeticError,IndexError,OSError):
        return dict(out,reason='incomplete_saved_cost')


def _prior_date(view, date, targets):
    """One forward pass per Taipei date. Never use later publication as feedback."""
    from datetime import datetime, timedelta
    import json
    from .survey import day, TAIPEI

    begin = datetime.fromisoformat(date).replace(tzinfo=TAIPEI) - timedelta(days=3)
    wanted = {tuple(sorted((e['a'],e['b']))) for r in targets for e in r['entries']}
    attempts, priced, today = Counter(), Counter(), Counter()
    last_price = {}
    groups = set()
    n = 0
    earliest = None
    last = None
    end = max(epoch(r['scan_start']) for r in targets)
    with view.connect() as db:
        rows = db.execute("""SELECT key,updated,body FROM objects
            WHERE kind='scout_round' AND updated>=? AND updated<? ORDER BY updated,key""",
            (begin.timestamp(),end))
        record = next(rows,None)
        for target in sorted(targets,key=lambda r:epoch(r['scan_start'])):
            cutoff = epoch(target['scan_start'])
            while record and record[1]<cutoff:
                key,published,body = record
                record = next(rows,None)
                item = json.loads(body)
                at = epoch(item['at'])
                if at<begin.timestamp():
                    continue
                survey = item['survey']
                issued = epoch(survey['started'])
                require(item['id']==key and key!=target['id'] and issued<=at
                        and at<=epoch(item.get('stream',{}).get('finished_at',at))<=published
                        and (last is None or issued>last), 'invalid_prior_time')
                require(survey['day']==day(at) and len(survey['rows'])==len(item['checks'])==
                        item['first']+item['repeat'] and item['valid']==sum(r[5] for r in survey['rows']),
                        'invalid_prior_counts')
                seen = set()
                for (a,b,_,g,first,ok,positive,_),check in zip(survey['rows'],item['checks']):
                    pair = tuple(sorted((a,b)))
                    require(pair==tuple(sorted(check[:2])) and check[2:4]==[g,first]
                            and pair not in seen and len(check)==5 and type(ok) is bool
                            and check[4] in (*PRICED,'quote_blocked')
                            and ok==(check[4] in PRICED) and positive==(check[4]==PRICED[1]),
                            'invalid_prior_pair')
                    seen.add(pair)
                    if ok and g and g!='unclassified':
                        groups.add(g)
                    if pair in wanted:
                        attempts[pair]+=1
                        if ok:
                            priced[pair]+=1
                            today[pair]+=int(survey['day']==date)
                            last_price[pair]=item['at']
                earliest = earliest or item['at']
                last = published
                n += 1
            if not n:
                continue
            target['history'] = dict(state='recorded',rounds=n,from_day=begin.date().isoformat(),
                                     day=date,earliest=earliest,through=utc(last))
            for e in target['entries']:
                pair = tuple(sorted((e['a'],e['b'])))
                g = e['group']
                e['prior'] = dict(attempts=attempts[pair],priced=priced[pair],today=today[pair],
                                  last_price=last_price.get(pair),
                                  group_priced=(g in groups) if g and g!='unclassified' else None)


def add_prior(view, rounds):
    """Summaries alone show previous recorded prices, never a lifetime first."""
    from .survey import day
    by_date = {}
    for r in rounds:
        if r['state']!='recorded':
            continue
        r['history'] = dict(state='unknown')
        for e in r['entries']:
            e.pop('prior',None)
        try:
            if epoch(r['scan_start'])<=epoch(r['at']):
                by_date.setdefault(day(r['at']),[]).append(r)
        except (KeyError,ValueError,TypeError,OverflowError,OSError):
            continue
    for date,targets in by_date.items():
        try:
            _prior_date(view,date,targets)
        except (KeyError,ValueError,TypeError,IndexError,AttributeError,OverflowError,OSError):
            # Do not turn a missing or contradictory summary into zero prior prices.
            continue


def first_clock(view, run, candidate, markets):
    """Original REST constraints, never a later decision or a replacement quote."""
    from .timing import gaps
    try:
        review = candidate['review']
        if review['status']!='proven' or not all(review['rule_hash_'+k] for k in 'ab'):
            return None
        result = gaps(view,candidate,markets,run['config'])
        if result is None:
            return None
        left,right = [view.get('book',k) for k in candidate['constraint_ids']]
        start,end = epoch(run['started_at']),epoch(run['finished_at'])
        if not all(start<=r['sent_at']<=r['received_at']<=end for r in (left,right)):
            return None
        shared = result['same_response'] and result['request_durations'] is not None
        slow = result['slow_legs']
        return dict(age=result['max_age_at_pair'],interval=[left['sent_at'],left['received_at']] if shared else None,
                    stale=bool(result['stale_before_send']),exchange=result['skew_source'] in ('exchange_only','both'),
                    arrival=result['skew_source'] in ('receipt_only','both'),slow=None if slow is None else bool(slow))
    except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError):
        return None


def follow_selection(entries):
    """Retrospective four-pair budgets. Do not sort on follow-up results."""
    clocks = [e['clock'] for e in entries if e.get('clock') is not None]
    intervals = [tuple(x['interval']) for x in clocks if x['interval'] is not None]
    timing = [i for i,e in enumerate(entries) if e['initial'] in TIMING]
    observed = [i for i in timing if entries[i]['observations'] is not None]
    def age(i):
        clock = entries[i].get('clock')
        return clock['age'] if clock else math.inf
    return dict(ordered=observed[:4],freshest=sorted(observed,key=age)[:4],
                eligible=len(observed),unobserved=len(timing)-len(observed),
                clock_missing=sum(not entries[i].get('clock') for i in observed),
                known=len(clocks),shared_pairs=len(intervals),intervals=len(set(intervals)) if intervals else None,
                stale=sum(x['stale'] for x in clocks),exchange=sum(x['exchange'] for x in clocks),
                stale_and_exchange=sum(x['stale'] and x['exchange'] for x in clocks),
                arrival=sum(x['arrival'] for x in clocks),slow=sum(x['slow'] is True for x in clocks),
                latency_unknown=len(entries)-sum(x['slow'] is not None for x in clocks))


def read_rounds(store):
    from .pipeline import latest
    with store.snapshot() as view:
        rounds=[]
        for summary in view.all('scout_round',limit=8):
            rid = summary['id']
            run = latest(view,run_id=rid)
            count = (summary.get('stream') or {}).get('ticks')
            ticks = [view.get('discovery_tick',f'{rid}/{i+1}') for i in range(30)] if run and count==30 else []
            result = audit(summary,run,ticks)
            if result['state']=='recorded':
                result['scan_start']=run.get('started_at')
                labels = {c['id']:c for c in run['candidates']}
                markets = view.get('run_markets',rid,{})
                for row in result['entries']:
                    c=labels[row['id']]
                    row['clock']=first_clock(view,run,c,markets)
                    if row['initial'] in TIMING and row['priced_ticks']:
                        row['cost']=replay_cost(view,run,c,markets,ticks)
                    row.update({k:c.get(k) for k in ('question_a','question_b')})
                result['selection']=follow_selection(result['entries'])
            rounds.append(result)
        add_prior(view,rounds)
    if not rounds:
        return dict(state='empty',rounds=[])
    return dict(state='available',rounds=rounds,windows=WINDOWS)
