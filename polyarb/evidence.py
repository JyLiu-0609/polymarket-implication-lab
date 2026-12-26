"""Read one SQLite snapshot. Verify content addresses before export and reprice offline."""
import json
from .ledger import code_version
from .logic import deterministic_review
from .markets import rule_hash
from .pricing import Book, quote, size_curve
from .paper import make_plan
from .reconciliation import reconcile
from .util import Blocked, digest, atomic_json, utc

FORMAT = 'implication-evidence-v2'


def fetch(store, kind, key):
    value = store.get(kind, key)
    if not value or digest(value) != key:
        raise Blocked(f'missing_or_changed_evidence:{kind}:{key}')
    return value


def collect(view, run_id=None):
    run_id = run_id or (view.get('latest','run') or {}).get('id')
    r = view.get('run',run_id)
    if not r:
        raise Blocked('no_run_to_export')
    if r.get('publication') != 'final':
        raise Blocked('legacy_or_unpublished_run_has_no_manifest')
    final = view.get('round_transition', r['attempt']+'/completed')
    if not final or final['sha256'] != digest(r):
        raise Blocked('changed_run_evidence')
    markets = view.get('run_markets',run_id)
    if digest(markets) != r.get('markets_id'):
        raise Blocked('changed_markets_evidence')
    ids, meta, histories = set(), set(), set()
    trades = view.trades()
    with view.connect() as db:
        plans = [json.loads(row[0]) for row in db.execute(
            "SELECT body FROM objects WHERE kind='plan' ORDER BY key")]
    by_id = {p['id']:p for p in plans}
    for t in trades:
        if digest(t['plan']) != digest(by_id.get(t['plan']['id'])):
            raise Blocked('missing_plan_evidence')
        ids.update(t.get(k) for k in ('execution_snapshot_a','execution_snapshot_b'))
    for c in r['candidates']:
        for field in ('book_ids','constraint_ids','decision_books'):
            ids.update(c.get(field,[]))
        meta.update(c.get('decision_metadata',[]))
        histories.add(c['review'].get('history_id'))
        initial = c.get('initial_quote', {})
        ids.update(initial.get('decision_books', []))
        meta.update(initial.get('decision_metadata', []))
    for p in plans:
        ref = view.get('plan_digest',p['id'])
        if ref != digest(p):
            raise Blocked('missing_or_changed_plan_evidence')
        ids.update([p['snapshot_a'],p['snapshot_b'],*p.get('constraint_ids',[])])
        meta.update(p.get('metadata_snapshot_'+k) for k in 'ab')
        histories.add(p['review'].get('history_id'))
    runs = {run_id, *(p['run'] for p in plans)}
    events = {rid:view.timeline(rid) for rid in sorted(runs)}
    for timeline in events.values():
        for event in timeline:
            if event['stage']=='execution_metadata':
                meta.add(event['body']['market_ref'])
    books = {}
    while ids:
        ref = ids.pop()
        if ref and ref not in books:
            books[ref] = fetch(view,'book',ref)
            ids.add(books[ref].get('constraints_source_snapshot'))
    revisions, terminals = {}, {}
    for trade in trades:
        key=(trade.get('settlement') or {}).get('revision')
        while key:
            revision=view.get('settlement_revision',key)
            if (not revision or digest({k:v for k,v in revision.items() if k!='revision'})!=key
                    or revision['trade_id']!=trade['id'] or key in revisions):
                raise Blocked('invalid_settlement_evidence')
            revisions[key]=revision
            ref=revision['evidence_id']
            terminals[ref]=fetch(view,'public_terminal',ref)
            key=revision['prior']
    bundle = dict(settlement_revisions=revisions,terminal_evidence=terminals,schema=FORMAT,run=r,markets=markets,plans=plans,trades=trades,accounts=view.accounts(),
                  books=books,timeline=events[run_id],plan_timelines=events,exported_at=utc(),
                  execution_metadata={ref:fetch(view,'market',ref) for ref in sorted(meta-{None})},
                  histories={ref:view.get('history_record',ref) for ref in sorted(histories-{None})},
                  data_notice='Local research evidence including simulated accounts. Keep private.')
    bundle['mark_inputs'] = {t['id']:view.get('mark_inputs', t['id'])
                             for t in trades if t.get('mark_input_id')}
    bundle['manifest'] = digest(bundle)
    return bundle


def verify(bundle):
    try:
        return _verify(bundle)
    except Blocked:
        raise
    except (IndexError, KeyError, TypeError, ValueError, AttributeError, ArithmeticError, OSError) as exc:
        raise Blocked('invalid_evidence_structure') from exc


def check_publication(bundle):
    """Tie the published attempt to its initial decisions and any stream upgrades."""
    from collections import Counter
    from .reconciliation import require

    run = bundle['run']
    rid = run['id']
    require(run['publication'] == 'final', 'not_final')
    events = bundle['timeline']
    require(all(a['seq'] < b['seq'] for a,b in zip(events,events[1:])), 'unordered_run_events')
    # Replaying the demo reuses its economic identity. Scope the summary to
    # this attempt, while reconcile() still replays the complete cash ledger.
    starts = [i for i,e in enumerate(events) if e['stage']=='started']
    require(bool(starts), 'missing_run_start')
    attempt = events[starts[-1]:]
    finished = [e for e in attempt if e['stage']=='finished']
    require(len(finished)==1, 'missing_or_duplicate_finish')
    end = finished[0]
    quotes = [e['body'] for e in attempt if e['stage']=='quoted']
    by_id = {q['candidate']:q for q in quotes}
    candidates = {c['id']:c for c in run['candidates']}
    require(len(candidates)==len(run['candidates']) and len(quotes)==len(by_id),
            'duplicate_candidate_or_quote')
    discovered, reviewed = ([e for e in attempt if e['stage']==kind] for kind in ('discovered','reviewed'))
    require(len(discovered)==len(reviewed)==1 and
            discovered[0]['seq'] < reviewed[0]['seq'] < end['seq'], 'missing_population')
    catalog = discovered[0]['body']
    review = reviewed[0]['body']
    require(type(catalog['candidates']) is int and catalog['candidates']==len(candidates)
            and catalog['catalog_count']==run['catalog_count'] and catalog['eligible']==run['eligible_count']
            and digest(review['counts'])==digest(run['review_counts'])
            and review['population']==digest([[c['id'],c['a'],c['b'],c['review']['status']]
                                             for c in run['candidates']]), 'wrong_review_population')
    expected_coverage = {key: value for key, value in catalog.items()
                         if key not in ('catalog_count', 'eligible', 'candidates')}
    sweep = run['mode']=='LIVE_PUBLIC_DATA_PAPER_ONLY' and run['config'].get('catalog_mode')=='sweep'
    inventory = bundle['markets']
    touched = {c[leg] for c in candidates.values() for leg in 'ab'}
    total, eligible = run['catalog_count'], run['eligible_count']
    excluded = run['excluded']
    require(all(type(n) is int for n in (total, eligible, catalog['catalog_count'], catalog['eligible']))
            and len(touched) <= eligible <= total
            and all(type(n) is int and n >= 0 for n in excluded.values())
            and eligible + sum(excluded.values()) == total
            and all(mid == str(m['id']) for mid,m in inventory.items())
            and touched <= inventory.keys()
            and (inventory.keys() == touched if sweep else len(inventory) == total),
            'wrong_catalog_population')
    if sweep:
        expected_coverage.update(
            first_quotes=sum(c.get('first_quote') is True for c in candidates.values()),
            repeat_quotes=sum(c.get('first_quote') is False for c in candidates.values()),
            first_groups=sum(bool(c.get('first_group')) for c in candidates.values()),
            quoted_groups=len({c['family'] for c in candidates.values()
                               if 'first_quote' in c and c.get('family','unclassified')!='unclassified'}),
            control_quotes=sum(candidates[cid]['a']==candidates[cid]['b'] for cid in by_id),
        )
    if ('review_count_scope' in expected_coverage or 'prior_outside_queue' in expected_coverage
            or 'prior_in_queue' in expected_coverage or any('review_history' in c for c in candidates.values())):
        from .discovery import check_selection
        check_selection([c for c in candidates.values() if c['a']!=c['b']],expected_coverage)
    semantic = sum(c['a']!=c['b'] for c in candidates.values())
    require(expected_coverage.get('semantic_pairs_reviewed')==semantic
            and expected_coverage.get('baselines')==len(candidates)-semantic
            and digest(expected_coverage)==digest(run['coverage']), 'wrong_discovery_coverage')
    upgrades = {}
    for event in attempt:
        if event['stage']=='quoted':
            require(reviewed[0]['seq'] < event['seq'] < end['seq'],'quote_outside_initial_phase')
        if event['stage']=='stream_repriced':
            require(event['seq']>end['seq'],'early_stream_event')
            entry=event['body']
            upgrades.setdefault(entry['candidate'],[]).append(entry)
    require(upgrades.keys()=={cid for cid,c in candidates.items() if 'initial_quote' in c},
            'missing_or_invented_stream_transition')
    expected_ids = set()
    for cid,c in candidates.items():
        require(cid==digest([rid,c['a'],c['b']])[:16], 'wrong_candidate_identity')
        if c['review']['status']!='proven':
            require(c['status']==c['review']['status'] and
                    not any(key in c for key in ('curve','initial_quote','decision_books','quote_error')),
                    'unproven_candidate_priced')
        if c['review']['status']=='proven' and c['status']!='deferred_by_book_budget':
            expected_ids.add(cid)
        if c['review']['status']=='proven':
            for decision in (c, c['initial_quote']) if cid in upgrades else (c,):
                status = decision['status']
                if status in ('positive_conditional_quote', 'no_positive_size'):
                    require('quote_error' not in decision, 'curve_with_blocking_reason')
                elif status == 'quote_blocked':
                    reason = decision.get('quote_error')
                    require(isinstance(reason,str) and reason.strip() and 'curve' not in decision,
                            'invalid_blocked_quote')
                else:
                    require(status == 'deferred_by_book_budget'
                            and decision.get('quote_error') == 'not_sampled_in_this_round'
                            and 'curve' not in decision and 'decision_books' not in decision,
                            'invalid_deferred_quote')
        if cid in by_id:
            initial = c.get('initial_quote',c)
            q = by_id[cid]
            require(q['status']==initial['status'] and q.get('reason')==initial.get('quote_error')
                    and digest(q.get('net_floor'))==digest(initial.get('curve',{}).get('best',{}).get('net_floor')),
                    'initial_quote_event_mismatch')
        if cid in upgrades:
            prior = c['initial_quote']
            changes = upgrades[cid]
            prev = prior['status']
            reason = prior.get('quote_error','')
            require(run.get('stream_observation') and run['mode']=='LIVE_PUBLIC_DATA_PAPER_ONLY'
                    and c.get('curve') and prior.get('decision_books')
                    and ((prev=='no_positive_size' and prior.get('curve') and len(changes)==1
                          and c['status']=='positive_conditional_quote')
                         or (prev=='quote_blocked' and not prior.get('curve')
                             and (reason in ('stale_book','asynchronous_books','empty_ask_book')
                                  or reason.startswith('no_feasible_size:')))),
                    'invalid_stream_transition')
            last = changes[-1]
            require(len(changes)<=2 and all(x['previous']==prev for x in changes)
                    and (len(changes)==1 or (changes[0]['decision']=='no_positive_size'
                         and changes[0]['tick']<last['tick'] and last['decision']=='positive_conditional_quote'))
                    and last['books']==c['decision_books'] and last['tick']==c['stream_tick']
                    and last['decision']==c['status'] and last['at']==c['stream_checked_at']==utc(c['decision_at'])
                    and prior['decision_at']<=c['decision_at'], 'stream_event_mismatch')
        else:
            require('stream_tick' not in c and 'stream_checked_at' not in c,'unbound_stream_tick')
        if c.get('curve'):
            require(cid in by_id and c['decision_books']==c['book_ids'], 'unbound_curve')
        else:
            require(c['status'] not in ('positive_conditional_quote', 'no_positive_size'),
                    'price_decision_without_curve')
    require(expected_ids==by_id.keys(), 'unmatched_quote_events')
    def count(row,key,expected):
        require(type(row[key]) is int and row[key]==expected, 'wrong_count:'+key)
    count(run,'quote_attempts',len(quotes))
    count(run,'valid_quotes',sum(bool(c.get('curve')) for c in candidates.values()))
    positive = 'positive_conditional_quote'
    count(run,'positive_snapshot_quotes',sum(c['status']==positive for c in candidates.values()))
    initial_valid = sum(q.get('net_floor') is not None for q in quotes)
    initial_positive = sum(q['status']==positive for q in quotes)
    count(end['body'],'valid_quotes',initial_valid)
    count(end['body'],'positive_quotes',initial_positive)
    if 'rest_valid_quotes' in run or 'rest_positive_quotes' in run:
        count(run,'rest_valid_quotes',initial_valid)
        count(run,'rest_positive_quotes',initial_positive)
    reviews = Counter(c['review']['status'] for c in candidates.values())
    reasons = Counter(c.get('quote_error',c['status']) for c in candidates.values())
    require(digest(run['review_counts'])==digest(dict(reviews))
            and digest(run['quote_reasons'])==digest(dict(reasons)), 'wrong_run_rollup')
    for p in bundle['plans']:
        if p['run']==rid:
            c = candidates[p['candidate_id']]
            require(c.get('curve') and (p['diagnostic'] or c['status']==positive)
                    and [c['a'],c['b']]==[p['a'],p['b']]
                    and c['decision_books']==[p['snapshot_a'],p['snapshot_b']], 'wrong_plan_candidate')
    postings = [e for e in attempt if e['stage']=='ioc_inputs']
    ids = {e['body']['trade_id'] for e in postings}
    listed = set(run['trades_this_run'])
    prior = {e['body']['trade_id'] for e in events[:starts[-1]] if e['stage']=='ioc_inputs'}
    planned = set()
    for event in attempt:
        data = event['body']
        if event['stage']=='planned':
            planned.add(data['plan_id'])
        elif event['stage']=='ioc_inputs':
            require(data['plan_id'] in planned,'posting_without_prior_plan')
        elif event['stage']=='paper_reuse':
            tid = data['trade_id']
            require(rid.startswith('demo-v1-') and tid in prior and tid not in ids
                    and data['plan_id'] in planned and event['seq'] < end['seq']
                    and tid == digest([data['plan_id'],data['scenario']]), 'invalid_paper_reuse')
            ids.add(tid)
    require(ids==listed, 'unmatched_trade_ids')
    late = sum(e['seq']>end['seq'] for e in postings)
    count(end['body'],'paper_trades',len(listed)-late)

def _verify(bundle):
    if bundle.get('schema') != FORMAT:
        raise Blocked('incompatible_evidence_schema')
    if bundle.get('manifest') != digest({k:v for k,v in bundle.items() if k!='manifest'}):
        raise Blocked('changed_evidence_manifest')
    r = bundle['run']
    if digest(bundle['markets'])!=r['markets_id']:
        raise Blocked('changed_market_evidence')
    if r['code_id'] != code_version() or digest(r['config']) != r['config_id']:
        raise Blocked('incompatible_code_or_configuration')
    books, meta = bundle['books'], bundle['execution_metadata']
    if any(digest(v)!=k for index in (books,meta) for k,v in index.items()):
        raise Blocked('changed_evidence_reference')
    def parse(ref, m, side):
        return Book.parse(dict(books[ref],snapshot_id=ref),m,side)
    def check_proof(review, a, b):
        cert = review['certificate']
        if digest(cert)!=review['certificate_id'] or [rule_hash(a),rule_hash(b)] != [
                review['rule_hash_a'],review['rule_hash_b']]:
            raise Blocked('changed_certificate_evidence')
        history = None
        if review.get('history_id'):
            history = bundle['histories'][review['history_id']]
            if not history or not history['verified_local_raw']:
                raise Blocked('missing_history_evidence')
            original = dict(history,verified_local_raw=False)
            if original.pop('id')!=digest(original):
                raise Blocked('changed_history_evidence')
        proof = deterministic_review(a,b,cert['as_of'],history)
        if proof['status']!='proven' or proof['certificate_id']!=review['certificate_id']:
            raise Blocked('proof_does_not_reproduce')
    check_publication(bundle)
    checked = blocked = 0
    decisions = [(c,False) for c in r['candidates']]
    for c in r['candidates']:
        if 'initial_quote' in c:
            decisions.append((dict(c['initial_quote'],a=c['a'],b=c['b'],review=c['review']),True))
    for c,initial in decisions:
        if not c.get('decision_books'):
            if c.get('curve') or c['status'] in ('positive_conditional_quote','no_positive_size'):
                raise Blocked('missing_decision_evidence')
            continue
        a,b = (meta[k] for k in c['decision_metadata'])
        if [c['a'],c['b']] != [str(a['id']),str(b['id'])]:
            raise Blocked('wrong_decision_markets')
        check_proof(c['review'],a,b)
        x,y = c['decision_books']
        try:
            curve = size_curve(a,b,parse(x,a,'no'),parse(y,b,'yes'),c['decision_at'],r['config'])
        except Blocked as exc:
            if c.get('curve') or str(exc)!=c.get('quote_error'):
                raise Blocked('block_does_not_reproduce') from exc
            blocked += int(not initial)
            continue
        if digest(curve)!=digest(c.get('curve')) or curve['decision']!=c['status']:
            raise Blocked('curve_does_not_reproduce')
        checked += int(not initial)
    for p in bundle['plans']:
        if p.get('code_id')!=code_version():
            raise Blocked('incompatible_plan_version')
        a,b = (meta[p['metadata_snapshot_'+k]] for k in 'ab')
        check_proof(p['review'],a,b)
        q = quote(a,b,parse(p['snapshot_a'],a,'no'),parse(p['snapshot_b'],b,'yes'),
                  p['quantity'],p['decision_at'],p['config'])
        if digest(q)!=digest(p['quote']):
            raise Blocked('plan_amount_does_not_reproduce')
        expected = make_plan(p['run'], {'id':p['candidate_id']}, p['review'], p['quantity'], a, b,
                             parse(p['snapshot_a'],a,'no'), parse(p['snapshot_b'],b,'yes'),
                             q, p['config'], p['diagnostic'])
        for key in expected:
            if key != 'created_at' and digest(expected[key]) != digest(p[key]):
                raise Blocked('plan_does_not_reproduce:'+key)
        if p['run'] == r['id'] and digest(p['config']) != r['config_id']:
            raise Blocked('plan_config_mismatch')
    return dict(run=r['id'],verified_curves=checked,replayed_blocks=blocked,
                plans=len(bundle['plans']),manifest=bundle['manifest'],**reconcile(bundle))


def export(store, path, run_id=None):
    with store.snapshot() as view:
        bundle = collect(view,run_id)
    verify(bundle)
    atomic_json(path,bundle)
    return path
