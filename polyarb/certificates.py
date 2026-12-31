"""Bind a logical verdict to exact evidence. A text verdict alone cannot price a live pair."""
from http.client import HTTPException
from subprocess import TimeoutExpired

from .markets import GAMMA, event_identity, rule_hash, token, tradable
from .util import Blocked, digest, epoch, utc

SCHEMA = 'relation/2'
URL = GAMMA + '/market-clarifications'


def checked_market(client, mid, *, fixed=False, expected=None):
    market = dict(client.refresh(mid))
    market.setdefault('_fetched_at', utc())
    if str(market.get('id')) != str(mid):
        raise Blocked('market_refresh_mismatch')
    if expected is not None and not fixed and rule_hash(market) != expected:
        raise Blocked('rules_changed_before_quote')
    if getattr(client, 'http', None) is None:
        raise Blocked('clarification_transport_unavailable')
    pages, seen, rows = [], set(), []
    for offset in range(0, 10000, 100):
        query = {'market_id': mid, 'limit': 100, 'offset': offset}
        page = client.http.get(URL, query)
        if not isinstance(page, list) or len(page) > 100:
            raise Blocked('clarification_envelope_unknown')
        for row in page:
            if not isinstance(row, dict) or str(row.get('marketId')) != str(mid):
                raise Blocked('clarification_filter_mismatch')
            key = str(row['id']) if type(row.get('id')) in (str, int) else ''
            if not key or key in seen:
                raise Blocked('clarification_pagination_not_advancing')
            seen.add(key)
        pages.append({'offset': offset, 'count': len(page), 'sha256': digest(page)})
        rows.extend(page)
        if len(page) < 100:
            break
    else:
        raise Blocked('clarification_pagination_limit')
    # Never erase inline terms. Empty results preserve existing non-cohort pins.
    if rows or (fixed and not market.get('clarifications')):
        if market.get('clarifications'):
            market['_inline_context'] = market['clarifications']
        market['clarifications'] = sorted(rows, key=lambda row: str(row['id']))
    at = utc()
    market['_clarifications_checked_at'] = at
    market['_clarification_check'] = {
        'market': str(mid), 'source': URL, 'pages': pages, 'at': at,
        'state': 'present' if market.get('clarifications') or market.get('additionalContext') else 'empty'}
    return market


def leg(m):
    return {
        'market': str(m['id']), 'rule': rule_hash(m),
        'events': event_identity(m),
        'context': {k: m.get(k) for k in ('question', 'groupItemTitle', 'gameStartTime',
                    'createdAt', 'startDate', 'endDate', 'resolutionSource', 'fallbackResolutionType',
                    'resolutionMechanism', 'negRisk', 'missingDataPolicy', 'voidPolicy', 'cancellationPolicy')},
        'clarifications': m.get('_clarification_check') or {'state': 'unchecked'},
        'inline': digest(m.get('_inline_context'))}


def bind(verdict, a, b, known_at):
    cert = {'version': SCHEMA, 'as_of': known_at, 'reviewer': verdict['reviewer'],
            'legs': [leg(a), leg(b)], 'history': verdict.get('history_id'),
            'measurement': verdict.get('measurement') or [verdict.get('event_a'), verdict.get('event_b')],
            'assumption': 'Normal binary outcome only. Unstated fallback and external updates remain unknown.',
            'verdict': verdict['status'], 'basis': verdict.get('reason')}
    return {**verdict, 'certificate': cert, 'certificate_id': digest(cert)}


def check_binding(review, a, b):
    cert = review.get('certificate', {})
    if (cert.get('version') != SCHEMA or digest(cert) != review.get('certificate_id')
            or cert.get('verdict') != 'proven' or cert.get('legs') != [leg(a), leg(b)]):
        raise Blocked('missing_or_changed_rule_certificate')


def require_checked(m, now, cfg):
    check = m.get('_clarification_check', {})
    if check.get('state') != 'empty' or m.get('clarifications') or m.get('additionalContext'):
        raise Blocked('clarification_requires_manual_reaudit')
    if check.get('source') != URL or check.get('market') != str(m['id']) or check.get('pages') != [
            {'offset': 0, 'count': 0, 'sha256': digest([])}]:
        raise Blocked('clarification_not_verified')
    for stamp in (check.get('at'), m.get('_fetched_at')):
        if not -2 <= now - epoch(stamp) <= cfg['catalog_ttl_seconds']:
            raise Blocked('stale_clarification_or_metadata')


def recertify(store, review, a, b, now, cfg, *, public=True):
    from .history import verify
    from .logic import deterministic_review
    for key, market in zip('ab', (a, b)):
        if rule_hash(market) != review.get('rule_hash_' + key):
            raise Blocked('changed_rules')
        tradable(market, now)
        if public and a['id'] != b['id']:
            require_checked(market, now, cfg)
    history = None
    if review.get('conditional_on_history'):
        history = store.get('history', 'btc-extra-window')
        if (not history or not history.get('id') or history['id'] != review.get('history_id')
                or history.get('rule_hash_b') != rule_hash(b)):
            raise Blocked('changed_history')
        history = dict(history, verified_local_raw=verify(store, history))
    current = deterministic_review(a, b, now, history)
    if current['status'] != 'proven' or review.get('status') != 'proven':
        raise Blocked('no_current_independent_proof')
    return current


def stop_reason(store, cfg, *, fixed=False):
    if store.get('control', 'emergency_stop', False):
        return 'emergency_stop'
    if fixed and store.get('control', 'forward_stop', False):
        return 'forward_stop'
    if cfg.get('background') and not store.get('control', 'watch', False):
        return 'watch_paused'
    return None


def verify_execution_market(store, client, market, plan, key, *, fixed=False):
    """Read current terms before each IOC snapshot. Preserve even a failed check."""
    import time
    cross = plan['a'] != plan['b']
    current = (checked_market(client, plan[key], fixed=fixed) if cross else client.refresh(plan[key]))
    ref = store.evidence('market', current)
    store.event(plan['run'], 'execution_metadata', {'leg': key, 'market_ref': ref, 'plan': plan['id']})
    now = time.time()
    tradable(current, now)
    if cross:
        require_checked(current, now, client.cfg)
    def terms(m):
        return ({k: v for k, v in leg(m).items() if k != 'clarifications'},
                [m.get(k) for k in ('orderMinSize','orderPriceMinTickSize','feesEnabled','feeSchedule')])
    if terms(current) != terms(market):
        raise Blocked('terms_changed_before_leg')


def capture_hedge(store, client, market, plan, cfg, read_books, *, fixed=False, demo=False):
    """A failed public read must still let the paper ledger account for leg A."""
    try:
        if not demo:
            verify_execution_market(store, client, market, plan, 'b', fixed=fixed)
        record = read_books().get(token(market, 'yes'), {})
        if not isinstance(record, dict):
            raise Blocked('invalid_book_record')
    except Blocked as exc:
        return {}, str(exc) or 'hedge_read_blocked'
    except TimeoutExpired:
        return {}, 'hedge_transport_timeout'
    except (OSError, HTTPException, ArithmeticError, LookupError, TypeError,
            AttributeError, ValueError) as exc:
        # Do not put arbitrary upstream error bodies in the trade record.
        return {}, 'hedge_read_failed:' + type(exc).__name__
    return record, stop_reason(store, cfg, fixed=fixed)
