"""Local manual research on public books. No scanner or account writes."""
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
from .markets import MarketClient, token, tradable
from .pricing import Book, fresh, quote, size_curve
from .workbench_metadata import WorkbenchMetadataHttp
from .workbench_watch import replay_push, verify_saved_push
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
    return row


SAMPLES_SCHEMA = ('CREATE TABLE IF NOT EXISTS samples (seq INTEGER PRIMARY KEY, id TEXT UNIQUE, '
                  'summary TEXT, body TEXT)')
ARCHIVE_SCHEMA = ('CREATE TABLE IF NOT EXISTS workspace_history_sources '
                  '(id TEXT, label TEXT, PRIMARY KEY(id,label))')


def history_summary(row):
    return {key: row.get(key) for key in ('id', 'a', 'b', 'quantity', 'status', 'reason', 'finished_at')}


def verify_history_row(result):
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
    if result.get('rules_only') or result.get('status')=='rules_reviewed':
        verify_rules_only(result)
    return result


class History:
    def __init__(self, path):
        if path.is_symlink():
            raise Blocked('workbench_requires_separate_storage')
        self.path = path

    def save(self, row):
        raw = dumps(row)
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

    def browse(self, search='', page=0):
        if not isinstance(search,str) or len(search)>32 or type(page) is not int or not 0<=page<=200:
            raise Blocked('invalid_workbench_history_query')
        if not self.path.is_file():
            return dict(total=0,page=page,size=20,rows=[])
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True, timeout=3)) as db, db:
            db.execute('BEGIN')
            archived=db.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_history_sources'").fetchone()
            labels=("(SELECT group_concat(label) FROM workspace_history_sources AS old WHERE old.id=samples.id)"
                    if archived else 'NULL')
            where=(" WHERE id=? OR json_extract(summary,'$.a')=? OR json_extract(summary,'$.b')=?" if search else '')
            params=(search,search,search) if search else ()
            total=db.execute('SELECT count(*) FROM samples'+where,params).fetchone()[0]
            rows=db.execute(f"SELECT summary,{labels} FROM samples"+where+
                            " ORDER BY json_extract(summary,'$.finished_at') DESC,seq DESC LIMIT 20 OFFSET ?",
                            (*params,page*20))
            return dict(total=total,page=page,size=20,rows=[
                dict(json.loads(summary),archive_sources=sorted(sources.split(',')) if sources else [])
                for summary,sources in rows])

    def read(self, ident=None):
        if not self.path.is_file():
            if ident is None:
                return []
            raise Blocked('workbench_observation_not_found')
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
            if ident is None:
                return [json.loads(r[0]) for r in db.execute('SELECT summary FROM samples ORDER BY seq DESC LIMIT 20')]
            if not re.fullmatch(r'[0-9a-f]{32}', ident):
                raise Blocked('invalid_workbench_observation_id')
            row = db.execute('SELECT body FROM samples WHERE id = ?', (ident,)).fetchone()
            if not row:
                raise Blocked('workbench_observation_not_found')
            return verify_history_row(json.loads(row[0]))


def verify_rules_only(row):
    if (row.get('rules_only') is not True or row.get('source')!='live_public_market_metadata'
            or row.get('records')!=[] or row.get('timing')!=[] or row.get('result') is not None
            or row.get('requested') is not None or row.get('retake') or row.get('push_comparison_requested')):
        raise Blocked('workbench_rule_only_history_mismatch')
    if row.get('status')=='rules_reviewed':
        try:
            a,b=(row['markets'][row[key]] for key in ('a','b'))
            at=row['review']['certificate']['as_of']
            if (not epoch(row['started_at'])<=at<=epoch(row['finished_at'])
                    or row['reason']!='rule_only_no_book_request'
                    or row['review']['status']!='proven' or deterministic_review(a,b,at)!=row['review']):
                raise ValueError('saved rule-only decision mismatch')
            for market in (a,b):
                tradable(market,at)
                require_checked(market,at,row['config'])
        except (Blocked,AttributeError,KeyError,TypeError,ValueError,OverflowError) as exc:
            raise Blocked('workbench_rule_only_history_mismatch') from exc
