"""Endpoint differences between adjacent Workbench visits. Never substitute or re-time a book."""
from collections import Counter, defaultdict
from contextlib import closing
import json
import re
import sqlite3

from .pricing import Book, Fee
from .rule_comparison import fields
from .util import Blocked, dec, digest, epoch, utc
from .workbench import history_summary, verify_history_row
from .workbench_watch import WAIT_ENDS, wait_detail

LIMIT = 128
READ_LIMIT = 24 * 1024 * 1024


def _record_wait(waits, row):
    """Each verified timing refusal counts once, including a singleton or a non-comparable pair."""
    waits['timing_failures'] += 1
    status = row.get('retake', {}).get('status')
    if status not in WAIT_ENDS:
        return
    waits['timeouts' if status == 'retake_watch_timeout' else 'frame_limits'] += 1
    waits['rows'].append(dict(id=row['id'], a=row['a'], b=row['b'], at=row['decided_at'],
                              state=wait_detail(row)['state'], status=status, revision=digest(row),
                              snapshots=[r['snapshot_id'] for r in row['records']],
                              certificate=row['review']['certificate_id']))


def _visit(row, labels, waits):
    verified = verify_history_row(row, include_replay=True)
    replay = verified.get('archive_replay')
    result = dict(id=row['id'], a=row['a'], b=row['b'], labels=labels,
                  start=epoch(row['started_at']), end=epoch(row['finished_at']))
    if not replay or replay['state'] not in ('timing_failure','price'):
        return dict(result, unavailable='no_verified_book')
    if replay['state']=='timing_failure':
        _record_wait(waits, row)
    records = row['records']
    if (any(r['method']!='POST /books' for r in records) or
            any(records[0][k]!=records[1][k] for k in ('sent_at','received_at'))):
        return dict(result, unavailable='not_same_batch')
    if any(x['future'] for x in replay['legs']):
        return dict(result, unavailable='clock_skew')
    markets = [row['markets'][mid] for mid in (row['a'],row['b'])]
    books = [Book.parse(r,m,side) for r,m,side in zip(records,markets,('no','yes'),strict=True)]
    if any(not book.asks for book in books):
        return dict(result, unavailable='empty_ask_book')
    try:
        terms = [(b.tick,b.minimum_shares,b.minimum_cash,Fee.market(m)) for b,m in zip(books,markets)]
    except Blocked:
        return dict(result, unavailable='unknown_fees')
    code=row.get('code_id')
    if not code:
        return dict(result, unavailable='unknown_version')
    # An exchange time gap is measured independently of why a visit failed.
    lag=None
    if replay['exchange_block']:
        lag='a' if books[0].exchange<books[1].exchange else 'b'
    bids_known=[isinstance(r['raw'].get('bids'),list) for r in records]
    return dict(result, books=books, bids_known=bids_known, policy=(code,digest(row['config']),terms),
                rules=digest([(fields(m),m.get('_event_target')) for m in markets]),
                quantity=dec(row['quantity']), prices=dict(id=row['id'],revision=digest(row),at=row['decided_at'],
                labels=labels,priced=replay['state']=='price',gate=replay['first_gate'],lag=lag,
                skew=replay['exchange_gap'],age=[x['age'] for x in replay['legs']],
                scope=replay['metadata_scope'],requested_priced=row.get('requested') is not None,
                size_error=row.get('quantity_error'),net_floor=(row.get('requested') or {}).get('net_floor'),
                snapshots=[b.snapshot_id for b in books],certificate=row['review']['certificate_id']),
                titles=[m['question'] for m in markets],limits=[replay['age_limit'],replay['skew_limit']])


def _difference(left,right):
    if left.get('unavailable') or right.get('unavailable'):
        return left.get('unavailable') or right['unavailable']
    if left['end']>=right['start'] or left['books'][0].received>=right['books'][0].sent:
        return 'overlap'
    for key in ('rules','policy','quantity'):
        if left[key]!=right[key]:
            return key+'_changed'
    legs=[]
    for i,(p,q) in enumerate(zip(left['books'],right['books'])):
        if p.exchange>q.exchange:
            return 'exchange_regression'
        legs.append(dict(advance=q.exchange-p.exchange,
                         same_asks=p.asks==q.asks,
                         same_bids=p.bids==q.bids if left['bids_known'][i] and right['bids_known'][i] else None,
                         before_ask=p.asks[0], after_ask=q.asks[0],
                         before_exchange=utc(p.exchange), after_exchange=utc(q.exchange)))
    return dict(a=left['a'],b=left['b'],titles=left['titles'],quantity=left['quantity'],
                before=left['prices'],after=right['prices'],legs=legs,limits=left['limits'],
                interval=right['books'][0].received-left['books'][0].received)


def original(archive,ident,revision):
    """Recheck the entire archived input and decision on drill-down."""
    row=archive.read(ident,include_replay=True)
    if not row.get('archive_replay') or digest({k:v for k,v in row.items() if k!='archive_replay'})!=revision:
        raise Blocked('workbench_history_identity_mismatch')
    return row


def history(archive):
    """Bound total work. Omitted or damaged evidence cannot authorize a comparison."""
    groups=defaultdict(list)
    waits=dict(timing_failures=0, timeouts=0, frame_limits=0, rows=[])
    total=rule_only=used=0
    if archive.path.is_file():
        uri=archive.path.as_uri()+'?mode=ro'
        with closing(sqlite3.connect(uri,uri=True,timeout=3)) as db:
            db.execute('BEGIN')
            total=db.execute('SELECT count(*) FROM samples').fetchone()[0]
            sources=db.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_history_sources'").fetchone()
            # Keep the newest finish times. Sort comparable visits by actual start below.
            rows=db.execute("""SELECT id,summary,body FROM samples
                             ORDER BY json_extract(summary,'$.finished_at') DESC,seq DESC LIMIT ?""",(LIMIT,))
            for ident,summary,body in rows:
                used+=len(body.encode())
                if used>READ_LIMIT:
                    raise Blocked('repeat_book_read_limit')
                try:
                    row=json.loads(body)
                    if (not re.fullmatch('[a-f0-9]{32}',ident) or row['id']!=ident
                            or history_summary(row)!=json.loads(summary) or 'archive_replay' in row):
                        raise Blocked('workbench_history_identity_mismatch')
                    if row.get('rules_only') or row.get('source')=='live_public_market_metadata':
                        verify_history_row(row)
                        rule_only+=1
                        continue
                    labels=[r[0] for r in db.execute(
                        'SELECT label FROM workspace_history_sources WHERE id=? ORDER BY label',(ident,))] if sources else []
                    visit=_visit(row,labels,waits)
                    groups[visit['a'],visit['b']].append(visit)
                except Blocked:
                    raise
                except (TypeError,KeyError,AttributeError,ValueError,IndexError,OverflowError) as exc:
                    raise Blocked('workbench_history_identity_mismatch') from exc
    skipped=Counter()
    links=[]
    for visits in groups.values():
        visits.sort(key=lambda x:(x['start'],x['end'],x['id']))
        for left,right in zip(visits,visits[1:]):
            item=_difference(left,right)
            if isinstance(item,str):
                skipped[item]+=1
            else:
                links.append(item)
    links.sort(key=lambda r:epoch(r['after']['at']),reverse=True)
    return dict(records=total, included=min(total,LIMIT), rule_only=rule_only, groups=len(groups),
                repeated=sum(len(v)>1 for v in groups.values()),comparable=len(links),links=links,
                skipped=dict(skipped),waits=waits,read_at=utc())
