"""Local manual research on public books. No scanner or account writes."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import re
import sqlite3
import time
import uuid

from .certificates import checked_market, checked_pair_clarifications, require_checked
from .ledger import code_version
from . import benchmark_rules, fed_rate_rules, manual_deadlines, treasury_rules
from .logic import deterministic_review
from .markets import CLOB, MarketClient, token, tradable
from .pricing import Book, fresh, quote, size_curve
from .workbench_metadata import WorkbenchMetadataHttp
from .workbench_watch import WAIT_ENDS, replay_push, retain_wait, verify_saved_push, verify_wait, wait_detail
from .rule_documents import DOCUMENT_REVIEWERS, fetch_document, verify_saved_document
from .trial_rule_approval import assess
from .util import Blocked, dec, digest, dumps, epoch, utc


PRICING_CONFIG = ('catalog_ttl_seconds', 'max_book_age_seconds', 'max_book_skew_seconds',
    'max_request_latency_seconds', 'quantity_step', 'max_shares', 'budget_per_trade',
    'fixed_cost', 'buffer_per_pair', 'min_net_profit', 'max_unhedged_shares')


def inputs(body, cfg):
    ids = tuple(body.get(leg) for leg in ('a', 'b'))
    if any(not isinstance(mid, str) or not re.fullmatch(r'[1-9][0-9]{0,15}', mid) for mid in ids):
        raise Blocked('invalid_workbench_market_id')
    quantity = body.get('quantity')
    if not isinstance(quantity, str) or not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,8})?', quantity):
        raise Blocked('invalid_workbench_quantity')
    q = dec(quantity)
    if not 0 < q <= dec(cfg['max_shares']) or q % dec(cfg['quantity_step']):
        raise Blocked('invalid_workbench_quantity')
    return *ids, q


class QuoteEvidence:
    """Return the existing snapshot key without mutating any collector state."""
    def evidence(self, kind, value):
        return digest(value)

    def put(self, kind, key, value):
        pass


def public_client(cfg, *, stopped=lambda:False):
    bounded = {**cfg, 'request_timeout_seconds': 4, 'retries': 0, 'book_transport': 'rest'}
    return MarketClient(WorkbenchMetadataHttp(bounded,stopped=stopped), QuoteEvidence(), bounded)


def book_pair(row, sides, tokens, books, errors, now):
    row.update(decided_at=utc(now),decision_epoch=now,book_errors=errors,
               records=[books.get(t) for t in tokens],timing=[])
    parsed=[]
    for (market,side),record in zip(sides,row['records']):
        if record is None:
            row['timing'].append(None)
            continue
        if (record.get('origin')!='live' or record['raw'].get('market')!=market['conditionId']
                or record['raw'].get('neg_risk') is not False):
            raise Blocked('unverified_workbench_book_identity')
        book=Book.parse(record,market,side)
        parsed.append(book)
        row['timing'].append(dict(exchange=utc(book.exchange),sent=utc(book.sent),received=utc(book.received),
            age_seconds=now-book.exchange,latency_seconds=book.received-book.sent,method=record['method'],
            ask_levels=len(book.asks),top_ask=book.asks[0] if book.asks else None,snapshot=book.snapshot_id))
    if len(parsed)!=2:
        raise Blocked('book_unavailable')
    row['exchange_skew_seconds']=abs(parsed[0].exchange-parsed[1].exchange)
    row['receipt_skew_seconds']=abs(parsed[0].received-parsed[1].received)
    return parsed


def read_market_rules(client, market_ids, *, batch=True, batch_clarifications=True):
    ids=tuple(dict.fromkeys(market_ids))
    current={}
    if batch and hasattr(client,'refresh_markets'):
        try:
            current=client.refresh_markets(ids)
            if len(ids)==2 and batch_clarifications:
                return checked_pair_clarifications(client,current),{}
        except Blocked as error:
            return {},{mid:str(error) for mid in ids}
    markets,errors={},{}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={mid:pool.submit(checked_market,client,mid,current=current.get(mid)) for mid in ids}
        for mid,future in futures.items():
            try:
                markets[mid]=future.result()
            except Blocked as error:
                errors[mid]=str(error)
    return markets,errors


def sample(a_id, b_id, quantity, cfg, client, clock=time.time, *, watch=None, stopped=lambda:False, compare_push=False, rules_only=False):
    row = dict(id=uuid.uuid4().hex, a=a_id, b=b_id, quantity=quantity, started_at=utc(clock()),
               source='live_public_market_metadata_and_books', code_id=code_version(),
               config={key:cfg[key] for key in PRICING_CONFIG},
               markets={}, metadata_errors={}, records=[], timing=[], result=None, requested=None)
    if rules_only:
        row['rules_only']=True
        row['source']='live_public_market_metadata'
    if compare_push:
        row['push_comparison_requested']=True
    row['markets'],row['metadata_errors']=read_market_rules(client,(a_id,b_id))
    if hasattr(client.http,'metadata_reads'):
        row['metadata_reads']=list(client.http.metadata_reads)
    row['status'] = 'blocked'
    try:
        if row['metadata_errors']:
            raise Blocked('market_metadata_unavailable')
        a, b = (row['markets'][mid] for mid in (a_id, b_id))
        reviewed_at = clock()
        row['review'] = deterministic_review(a, b, reviewed_at)
        for market in (a, b):
            tradable(market, reviewed_at)
            require_checked(market, reviewed_at, cfg)
        base=row['review']
        review,document=assess(a,b,reviewed_at,cfg,base,clock=clock,
                               load_document=fetch_document,stopped=stopped)
        if review is not base:
            row['review']=review
            if document:
                row['rule_document']=document
            raise Blocked(review['reason'])
        if row['review']['status'] != 'proven':
            raise Blocked('no_current_independent_proof')
        if rules_only:
            row.update(status='rules_reviewed',reason='rule_only_no_book_request',finished_at=utc(clock()))
            return row
        sides = ((a, 'no'), (b, 'yes'))
        tokens = [token(market, side) for market, side in sides]
        if len(set(tokens)) != 2:
            raise Blocked('workbench_tokens_not_distinct')
        if stopped():
            raise Blocked('emergency_stop')
        books, errors = client.books(tokens)
        now = clock()
        parsed=book_pair(row,sides,tokens,books,errors,now)
        for market in (a,b):
            require_checked(market,now,cfg)
        if watch is not None:
            try:
                fresh(parsed,now,cfg)
                row['retake']={'status':'initial_books_passed'}
            except Blocked as failure:
                if str(failure) not in ('stale_book','asynchronous_books'):
                    raise
                if any(not 0<=book.received-book.sent<=cfg['max_request_latency_seconds']
                       or book.exchange-book.received>2 for book in parsed):
                    raise
                row['initial_quote']={k:row[k] for k in ('decided_at','decision_epoch','records','timing',
                                                         'exchange_skew_seconds','receipt_skew_seconds','book_errors')}
                row['initial_quote']['reason']=str(failure)
                row['retake']=watch(sides,books,cfg,stopped=stopped)
                if row['retake']['status']!='synchronized_signal':
                    raise
                if stopped():
                    raise Blocked('emergency_stop') from failure
                trace=row['retake'].pop('push_trace',None)
                if trace is not None:
                    row['push_study']=replay_push(sides,books,row['retake'],trace,cfg,quantity)
                refreshed,errors=client.books(tokens,fallback=False)
                now=clock()
                for key in ('exchange_skew_seconds','receipt_skew_seconds'):
                    row.pop(key,None)
                parsed=book_pair(row,sides,tokens,refreshed,errors,now)
                for market in (a,b):
                    require_checked(market,now,cfg)
        row['result'] = size_curve(a, b, *parsed, now, cfg)
        row['status'] = row['result']['decision']
        try:
            row['requested'] = quote(a, b, *parsed, quantity, now, cfg)
        except Blocked as e:
            row['quantity_error'] = str(e)
    except Blocked as e:
        row['reason'] = str(e)
    row['finished_at'] = utc(clock())
    trace = row.get('retake', {}).pop('wait_trace', None)
    if compare_push and trace is not None:
        retain_wait(row, trace)
    return row


SAMPLES_SCHEMA = ('CREATE TABLE IF NOT EXISTS samples (seq INTEGER PRIMARY KEY, id TEXT UNIQUE, '
                  'summary TEXT, body TEXT)')
ARCHIVE_SCHEMA = ('CREATE TABLE IF NOT EXISTS workspace_history_sources '
                  '(id TEXT, label TEXT, PRIMARY KEY(id,label))')


def history_summary(row):
    values={key: row.get(key) for key in ('id', 'a', 'b', 'quantity', 'status', 'reason', 'finished_at')}
    if 'deadline_context' in row:
        values['deadline_pin']=row['deadline_context']['pin']
    if 'wait_evidence' in row:
        values['wait_pin'] = digest(row['wait_evidence'])
    return values


def _saved_books(row, a, b, reviewed_at):
    """Rebuild the two archived REST legs and their displayed clocks."""
    sides = ((a, 'no'), (b, 'yes'))
    tokens = [token(market, side) for market, side in sides]
    records = row['records']
    if len(set(tokens)) != 2 or len(records) != 2:
        raise ValueError('missing distinct legs')
    for record in records:
        body = {k:v for k,v in record.items() if k != 'snapshot_id'}
        if (digest(body) != record['snapshot_id'] or record['source'] != CLOB
                or record['method'] not in ('GET /book','POST /books')
                or record.get('request_latency_measured', True) is not True
                or record['sent_at'] < reviewed_at):
            raise ValueError('invalid REST evidence')
    witness = {}
    parsed = book_pair(witness, sides, tokens, dict(zip(tokens,records)),
                       row['book_errors'], row['decision_epoch'])
    if any(digest(row[key]) != digest(witness[key]) for key in
           ('decided_at','timing','exchange_skew_seconds','receipt_skew_seconds')):
        raise ValueError('inconsistent archived timing')
    return parsed


TIMING_FAILURES = {'stale_book','asynchronous_books','request_latency_exceeded',
                   'future_book_timestamp_or_clock_skew'}


def _saved_scope(row,a,b):
    """Bind empty clarification responses to the actual markets used for books."""
    ids=frozenset((a['id'],b['id']))
    separate=[frozenset([mid]) for mid in ids]
    from .certificates import check_pair_scope
    batched=check_pair_scope(a,b)
    if 'metadata_reads' not in row:
        return 'unrecorded'
    # Older versions queried markets or clarifications individually.
    # The per-leg order of parallel reads is immaterial. A retry is not a success.
    scopes={'market_rules':[], 'clarifications':[]}
    for read in row['metadata_reads']:
        members=read['market_ids']
        if (not isinstance(members,list) or not members or len(set(members))!=len(members)
                or not set(members)<=ids or read['stage'] not in scopes):
            raise ValueError('unexpected metadata source')
        if read['state']=='ok':
            scopes[read['stage']].append(frozenset(members))
    if (Counter(scopes['market_rules']) not in (Counter([ids]),Counter(separate))
            or Counter(scopes['clarifications'])!=Counter([ids] if batched else separate)):
        raise ValueError('incomplete metadata coverage')
    return 'batch' if batched else 'per_market'


def _initial_gate(row,a,b,at,books,cfg,blocked):
    """A failed watch keeps the initial books. Only a signal can replace them."""
    status=row.get('retake',{}).get('status')
    if 'initial_quote' not in row:
        if status is not None and status!='initial_books_passed':
            raise ValueError('missing initial books')
        if blocked and status=='initial_books_passed':
            raise ValueError('contradictory initial state')
        return
    initial=row['initial_quote']
    first=_saved_books(initial,a,b,at)
    if status=='synchronized_signal':
        if initial['decision_epoch']>min(book.sent for book in books):
            raise ValueError('retake precedes initial decision')
    elif (not blocked or not status or status=='initial_books_passed'
            or any(digest(row[k])!=digest(v) for k,v in initial.items())):
        raise ValueError('unconfirmed retake cannot replace initial books')
    try:
        fresh(first,initial['decision_epoch'],cfg)
    except Blocked as failure:
        if (str(failure)!=initial['reason'] or str(failure) not in ('stale_book','asynchronous_books')
                or any(book.received>initial['decision_epoch'] or book.exchange-book.received>2
                       or book.received-book.sent>cfg['max_request_latency_seconds'] for book in first)):
            raise
    else:
        raise ValueError('first pair was not blocked')


def _clock_report(books,now,cfg,scope,failure):
    """All applicable clocks, independent of the first gate's short circuit."""
    age=cfg['max_book_age_seconds']
    latency=cfg['max_request_latency_seconds']
    skew=cfg['max_book_skew_seconds']
    legs=[]
    for b in books:
        legs.append(dict(before_send=b.sent-b.exchange,age=now-min(b.sent,b.received,b.exchange),
                         latency=b.received-b.sent,old_at_send=b.sent-b.exchange>age,
                         old=now-min(b.sent,b.received,b.exchange)>age,slow=b.received-b.sent>latency,
                         future=b.exchange-b.received>2))
    exchange=abs(books[0].exchange-books[1].exchange)
    receipt=abs(books[0].received-books[1].received)
    return dict(state='timing_failure' if failure else 'price',first_gate=failure,
                metadata_scope=scope,legs=legs,age_limit=age,latency_limit=latency,skew_limit=skew,
                exchange_gap=exchange,receipt_gap=receipt,exchange_block=exchange>skew,receipt_block=receipt>skew)


def verify_saved_price(row, *, timing_failure=False):
    """Check internal consistency under the captured policy, never today's quote."""
    try:
        cfg = row['config']
        mid_a,mid_b,quantity = inputs(row, cfg)
        a,b = (row['markets'][mid] for mid in (mid_a,mid_b))
        at = row['review']['certificate']['as_of']
        now = row['decision_epoch']
        if (row['source'] != 'live_public_market_metadata_and_books'
                or (not timing_failure and row.get('reason')) or row['metadata_errors'] or row.get('rules_only')
                or set(row['markets'])!={mid_a,mid_b}
                or (a['id'],b['id']) != (mid_a,mid_b)
                or not epoch(row['started_at']) <= epoch(utc(at)) <= epoch(utc(now)) <= epoch(row['finished_at'])
                or at > now):
            raise ValueError('invalid price context')
        for market in a,b:
            tradable(market,at)
            require_checked(market,at,cfg)
            require_checked(market,now,cfg)
        scope=_saved_scope(row,a,b)
        proof = deterministic_review(a,b,at)
        if proof['status'] != 'proven' or digest(proof) != digest(row['review']):
            raise ValueError('proof does not reproduce')
        # A document or manual-review case cannot be promoted by changing its status.
        assessed,_ = assess(a,b,at,cfg,proof,clock=lambda:at,
                            load_document=None,stopped=lambda:True)
        if assessed is not proof:
            raise ValueError('manual admission required')
        books = _saved_books(row,a,b,at)
        _initial_gate(row,a,b,at,books,cfg,timing_failure)
        if timing_failure:
            if (row['status']!='blocked' or row['result'] is not None or row['requested'] is not None
                    or 'quantity_error' in row or any(b.received>now for b in books)):
                raise ValueError('invalid timing rejection')
            try:
                fresh(books,now,cfg)
            except Blocked as exc:
                if str(exc)!=row['reason'] or row['reason'] not in TIMING_FAILURES:
                    raise
                return _clock_report(books,now,cfg,scope,str(exc))
            raise ValueError('original clocks did not block pricing')
        curve = size_curve(a,b,*books,now,cfg)
        if row['status'] != curve['decision'] or digest(curve) != digest(row['result']):
            raise ValueError('curve does not reproduce')
        expected = error = None
        try:
            expected = quote(a,b,*books,quantity,now,cfg)
        except Blocked as failure:
            error = str(failure)
        if digest(expected) != digest(row['requested']) or error != row.get('quantity_error'):
            raise ValueError('requested size does not reproduce')
        return _clock_report(books,now,cfg,scope,None)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError,OSError) as exc:
        raise Blocked('workbench_clock_history_mismatch' if timing_failure else 'workbench_price_history_mismatch') from exc


def verify_history_row(result, *, include_replay=False):
    replay=None
    if 'wait_detail' in result:
        raise Blocked('workbench_wait_history_mismatch')
    if 'wait_evidence' in result:
        verify_wait(result)
    if 'deadline_context' in result:
        from .deadline_windows import saved_reference
        saved_reference(result)
    if 'rule_document' in result:
        verify_saved_document(result)
    elif (result.get('review') or {}).get('reviewer') in DOCUMENT_REVIEWERS:
        raise Blocked('rule_document_history_mismatch')
    if 'push_study' in result:
        verify_saved_push(result)
    if (result.get('review') or {}).get('reviewer')==manual_deadlines.REVIEWER:
        manual_deadlines.verify_saved(result)
    elif (result.get('review') or {}).get('reviewer')==fed_rate_rules.REVIEWER:
        fed_rate_rules.verify_saved(result)
    elif (result.get('review') or {}).get('reviewer')==benchmark_rules.REVIEWER:
        benchmark_rules.verify_saved(result)
    elif (result.get('review') or {}).get('reviewer')==treasury_rules.REVIEWER:
        treasury_rules.verify_saved(result)
    # Historical blocked summaries have no rules or review. Preserve them as
    # summaries only. They cannot enter a price or a rule comparison.
    if (result.get('source')=='live_public_market_metadata' and result.get('status')=='blocked'
            and set(result)==set(history_summary(result))|{'source'}):
        return result
    if (result.get('rules_only') or result.get('status')=='rules_reviewed'
            or result.get('source')=='live_public_market_metadata'):
        verify_rules_only(result)
    elif (result.get('result') is not None or result.get('requested') is not None
          or result.get('status') in ('positive_conditional_quote','no_positive_size')
          or 'quantity_error' in result):
        replay=verify_saved_price(result)
    elif isinstance(result.get('reason'),str) and result['reason'] in TIMING_FAILURES:
        replay=verify_saved_price(result,timing_failure=True)
    return dict(result,archive_replay=replay) if include_replay else result


def _barriers(books,quantity,step,gate):
    """Explain both legs on an already-checked grid. Partial depth never yields a price."""
    if gate not in ('below_minimum_cash','below_minimum_shares','insufficient_ask_depth'):
        return []
    failures=[]
    for leg,book in zip(('A','B'),books,strict=True):
        if quantity<book.minimum_shares:
            reason,value,minimum='below_minimum_shares',quantity,book.minimum_shares
        else:
            remaining,cost=quantity,dec(0)
            for price,available in book.asks:
                take=min(remaining,(available//step)*step)
                cost+=take*price
                remaining-=take
                if not remaining:
                    break
            if remaining:
                reason,value,minimum='insufficient_ask_depth',quantity-remaining,quantity
            elif cost<book.minimum_cash:
                # The minimum uses notional alone. Fees and reserves do not satisfy it.
                reason,value,minimum='below_minimum_cash',cost,book.minimum_cash
            else:
                continue
        failures.append(dict(leg=leg,reason=reason,measured=str(value),
                             minimum=str(minimum),gap=str(minimum-value)))
    if not failures or failures[0]['reason']!=gate:
        raise Blocked('workbench_price_history_mismatch')
    return failures


def study_view(row):
    """Only for a new result or a verified read. Derived fields never enter the archive."""
    if isinstance(row,dict) and row.get('retake',{}).get('status') in WAIT_ENDS:
        detail = wait_detail(row)
        return dict({k:v for k,v in row.items() if k!='wait_evidence'}, wait_detail=detail)
    if not isinstance(row,dict) or not row.get('result'):
        return row
    raw={k:v for k,v in row.items() if k!='archive_replay'}
    gate=row.get('quantity_error')
    books=[Book.parse(record,row['markets'][row[key]],side)
           for record,key,side in zip(row['records'],('a','b'),('no','yes'),strict=True)]
    detail=dict(quantity=str(row['quantity']),revision=digest(raw),
                barriers=_barriers(books,dec(row['quantity']),dec(row['config']['quantity_step']),gate))
    return dict(row,size_detail=detail)


def _listed_size(item,ident,row):
    # Recheck only price claims on this page. A damaged receipt stays visible but unverified.
    if item.get('status') not in ('positive_conditional_quote','no_positive_size'):
        return None,None
    try:
        if row['id']!=ident or history_summary(row)!=item:
            return 'unverified',None
        verify_history_row(row)
    except (KeyError,TypeError,AttributeError,ValueError,ArithmeticError,IndexError,OSError):
        return 'unverified',None
    if row['requested'] is not None:
        return 'requested',None
    return 'other_only',row['quantity_error']


class History:
    def __init__(self, path):
        if path.is_symlink():
            raise Blocked('workbench_requires_separate_storage')
        self.path = path

    def save(self, row):
        raw = dumps(row)
        if len(raw.encode())>512*1024 and 'wait_evidence' in row:
            row.pop('wait_evidence')
            row['retake']['push_study_gate']='push_study_trace_limit'
            raw=dumps(row)
        if len(raw.encode())>512*1024 and 'push_study' in row:
            row.pop('push_study')
            row['retake']['push_study_gate']='push_study_trace_limit'
            raw=dumps(row)
        if len(raw.encode())>512*1024:
            raise Blocked('workbench_evidence_too_large')
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.execute(SAMPLES_SCHEMA)
            db.execute(ARCHIVE_SCHEMA)
            db.execute('INSERT INTO samples (id, summary, body) VALUES (?, ?, ?)',
                       (row['id'], dumps(history_summary(row)), raw))
            db.execute('''DELETE FROM samples WHERE seq IN (
                SELECT seq FROM samples WHERE NOT EXISTS (
                    SELECT 1 FROM workspace_history_sources AS old WHERE old.id=samples.id)
                ORDER BY seq DESC LIMIT -1 OFFSET 100)''')

    def browse(self, search='', page=0, *, priced_only=False):
        if not isinstance(search,str) or len(search)>32 or type(page) is not int or not 0<=page<=200:
            raise Blocked('invalid_workbench_history_query')
        if not self.path.is_file():
            return dict(total=0,page=page,size=20,rows=[])
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True, timeout=3)) as db, db:
            db.execute('BEGIN')
            archived=db.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_history_sources'").fetchone()
            labels=("(SELECT group_concat(label) FROM workspace_history_sources AS old WHERE old.id=samples.id)"
                    if archived else 'NULL')
            clauses = []
            if search:
                clauses.append("(id=? OR json_extract(summary,'$.a')=? OR json_extract(summary,'$.b')=?)")
            if priced_only:
                clauses.append("json_extract(summary,'$.status') IN ('no_positive_size','positive_conditional_quote')")
            where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
            params=(search,search,search) if search else ()
            total=db.execute('SELECT count(*) FROM samples'+where,params).fetchone()[0]
            rows=db.execute(f"SELECT summary,{labels},body,id FROM samples"+where+
                            " ORDER BY json_extract(summary,'$.finished_at') DESC,seq DESC LIMIT 20 OFFSET ?",
                            (*params,page*20))
            listed = []
            for summary,sources,body,ident in rows:
                item = json.loads(summary)
                raw=json.loads(body)
                item['size_state'],item['size_gate']=_listed_size(item,ident,raw)
                markets=raw.get('markets',{})
                for side in ('a','b'):
                    item['title_'+side] = markets.get(item.get(side),{}).get('question')
                listed.append(dict(item,archive_sources=sorted(sources.split(',')) if sources else []))
            return dict(total=total,page=page,size=20,rows=listed)

    def read(self, ident=None, *, include_replay=False):
        if not self.path.is_file():
            if ident is None:
                return []
            raise Blocked('workbench_observation_not_found')
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
            if ident is None:
                return [json.loads(r[0]) for r in db.execute('SELECT summary FROM samples ORDER BY seq DESC LIMIT 20')]
            if not re.fullmatch(r'[0-9a-f]{32}', ident):
                raise Blocked('invalid_workbench_observation_id')
            row = db.execute('SELECT body,summary FROM samples WHERE id = ?', (ident,)).fetchone()
            if not row:
                raise Blocked('workbench_observation_not_found')
            saved = json.loads(row[0])
            if saved.get('id') != ident or history_summary(saved) != json.loads(row[1]):
                raise Blocked('workbench_history_identity_mismatch')
            return verify_history_row(saved,include_replay=include_replay)

    def reprice(self, ident, quantity):
        """Read-only quantity study. No client, resampling or history write."""
        if not ident:
            raise Blocked('invalid_workbench_observation_id')
        row = self.read(ident)
        if not row.get('result'):
            raise Blocked('no_archived_price')
        cfg = row['config']
        aid,bid,q = inputs(dict(a=row['a'],b=row['b'],quantity=quantity),cfg)
        a,b = row['markets'][aid],row['markets'][bid]
        ba,bb = (Book.parse(record,market,side) for record,market,side in
                 zip(row['records'],(a,b),('no','yes')))
        response = dict(id=ident,basis='archived_sell_books',decided_at=row['decided_at'],
                        quantity=quantity,quote=None,reason=None,revision=digest(row),barriers=[])
        try:
            response['quote'] = json.loads(dumps(quote(a,b,ba,bb,q,row['decision_epoch'],cfg)))
        except Blocked as exc:
            response['reason'] = str(exc)
            response['barriers']=_barriers((ba,bb),q,dec(cfg['quantity_step']),str(exc))
        return response



def verify_rules_only(row):
    """Replay a metadata-only decision, including a failed proof. No network."""
    try:
        if (row.get('rules_only') is not True or row.get('source')!='live_public_market_metadata'
                or row['records']!=[] or row['timing']!=[] or row['result'] is not None
                or row['requested'] is not None or row.get('retake') or row.get('push_comparison_requested')
                or any(k in row for k in ('push_study','quantity_error','book_errors','initial_quote','decision_epoch'))):
            raise ValueError('unexpected price evidence')
        markets,errors = row['markets'],row['metadata_errors']
        ids = (row['a'],row['b'])
        start,end = epoch(row['started_at']),epoch(row['finished_at'])
        if (start>end or set(markets) & set(errors) or set(markets) | set(errors) != set(ids)
                or any(m['id']!=key for key,m in markets.items())):
            raise ValueError('inconsistent rule inputs')
        if errors:
            # Transport errors cannot be reconstructed from a stored error string.
            if ('review' in row or row['status']!='blocked' or row['reason']!='market_metadata_unavailable'
                    or not all(isinstance(e,str) and e for e in errors.values())):
                raise ValueError('missing inputs cannot have a verdict')
            return
        a,b = (markets[mid] for mid in ids)
        review = row['review']
        at = review['certificate']['as_of']
        if not start <= epoch(utc(at)) <= end:
            raise ValueError('decision outside metadata read')
        if '_clarification_batch' in a or '_clarification_batch' in b:
            batch = a['_clarification_batch']
            if batch!=b['_clarification_batch'] or sorted(batch['market_ids'])!=sorted(ids):
                raise ValueError('wrong clarification pair')
        # Dedicated document, deadline and threshold verifiers above already
        # rebuild their own archived measurements and block all price actions.
        if review['reviewer'] in DOCUMENT_REVIEWERS or review['reviewer'] in (
                manual_deadlines.REVIEWER, fed_rate_rules.REVIEWER,
                benchmark_rules.REVIEWER, treasury_rules.REVIEWER):
            if row['status']!='blocked' or row['reason']!=review['reason']:
                raise ValueError('specialized rule result changed')
            return
        base = deterministic_review(a,b,at)
        if digest(base)!=digest(review):
            raise ValueError('rule verdict does not reproduce')
        expected = ('rules_reviewed','rule_only_no_book_request')
        try:
            for market in (a,b):
                tradable(market,at)
                require_checked(market,at,row['config'])
            def no_remote_document():
                # Unsuccessful external file reads leave no bytes for replay.
                if row['reason'] in ('rule_document_unavailable','rule_document_changed',
                                     'rule_document_format','emergency_stop'):
                    raise Blocked(row['reason'])
                raise ValueError('missing external document decision')
            checked,_ = assess(a,b,at,row['config'],base,clock=lambda:at,
                               load_document=no_remote_document,stopped=lambda:False)
            if checked is not base:
                raise ValueError('specialized decision was discarded')
            if base['status']!='proven':
                expected = ('blocked','no_current_independent_proof')
        except Blocked as failure:
            expected = ('blocked',str(failure))
        if (row['status'],row['reason'])!=expected:
            raise ValueError('wrong rule gate')
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,OSError,IndexError) as exc:
        raise Blocked('workbench_rule_only_history_mismatch') from exc
