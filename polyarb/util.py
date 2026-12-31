from __future__ import annotations
import hashlib
import json
import math
import os
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESOURCES = Path(__file__).resolve().parent / 'resources'

class Blocked(ValueError):
    """A check failed. Never replace unavailable evidence with invented data."""

def dec(x):
    try:
        d = Decimal(str(x))
    except Exception as e:
        raise Blocked('invalid_number') from e
    if not d.is_finite():
        raise Blocked('non_finite_number')
    return d

def dumps(x, **kw):
    return json.dumps(x, ensure_ascii=False, default=lambda v: str(v) if isinstance(v, Decimal) else _unsupported(v), **kw)

def _unsupported(v):
    raise TypeError(type(v).__name__)

def digest(x):
    return hashlib.sha256(dumps(x, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def utc(ts=None):
    return datetime.fromtimestamp(time.time() if ts is None else ts, timezone.utc).isoformat()

def epoch(s):
    if isinstance(s, (float, int)):
        try:
            s = float(s)
        except OverflowError as exc:
            raise Blocked('invalid_timestamp') from exc
        if not math.isfinite(s):
            raise Blocked('non_finite_timestamp')
        return s / 1000 if s > 1e11 else float(s)
    try:
        return epoch(float(s))
    except (ValueError, TypeError):
        try:
            d = datetime.fromisoformat(s.replace('Z', '+00:00'))
            if d.tzinfo is None:
                raise Blocked('timezone_missing')
            return d.timestamp()
        except (ValueError, TypeError, AttributeError) as e:
            raise Blocked('invalid_timestamp') from e

def atomic_json(p, x):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + '.tmp')
    tmp.write_text(dumps(x, indent=2) + '\n')
    tmp.replace(p)

def load_config(path=None):
    source = ROOT / 'config.json'
    base = json.loads((source if source.exists() else RESOURCES / 'default_config.json').read_text())
    if path:
        base.update(json.loads(Path(path).read_text()))
    if base.get('catalog_mode','ranked') not in ('ranked','sweep'):
        raise Blocked('invalid_catalog_mode')
    for key in ('revisit_limit','revisit_seconds','control_quote_limit'):
        if type(base.get(key)) is not int or base[key]<0:
            raise Blocked('invalid_config:'+key)
    count=base.get('comparison_events',1200)
    if type(count) is not int or (count!=0 and not 2<=count<=3000):
        raise Blocked('invalid_config:comparison_events')
    seconds=base.get('discovery_stream_seconds',0)
    if type(seconds) is not int or not 0<=seconds<=180:
        raise Blocked('invalid_config:discovery_stream_seconds')
    for k in ('discovery_pool_limit','discovery_queue_limit','discovery_pool_ttl_seconds','discovery_storage_limit_bytes','baseline_review_limit','model_max_input_chars','codex_timeout_seconds'):
        if k in base and (not isinstance(base[k],int) or isinstance(base[k],bool) or base[k]<1):
            raise Blocked('invalid_config:'+k)
    for k in ['max_markets', 'page_size', 'max_book_pairs', 'workers', 'candidate_limit']:
        if not isinstance(base[k], int) or base[k] < 1:
            raise Blocked('invalid_config:' + k)
    for k in ['quantity_step','budget_per_trade','paper_capital','max_shares']:
        if dec(base[k]) <= 0:
            raise Blocked('invalid_config:' + k)
    if not 0 < dec(base['conservative_depth_fraction']) <= 1:
        raise Blocked('invalid_depth_fraction')
    for k in ['buffer_per_pair','fixed_cost','min_net_profit','execution_delay_seconds','max_unhedged_shares']:
        if dec(base[k]) < 0:
            raise Blocked('invalid_config:' + k)
    return base

def load_env(path=None):
    # A project-local .env only. Never scrape desktop credentials or auth tokens.
    p = Path(path or ROOT / '.env')
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip().strip('\"').strip("'"))
