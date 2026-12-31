"""Freeze four existing consecutive Orbit follow rounds. Replay without a database."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.follow_archive import project, reproduce, RUN
from polyarb.observation_window import require
from polyarb.store import Store
from polyarb.util import Blocked, digest, dumps, epoch, utc
from scripts.replay_between_ticks import cohort

SCHEMA = 'orbit-private-follow-v1'
MAX_FILE = 16 * 1024**2
MAX_JSON = 48 * 1024**2
INVALID = (KeyError,IndexError,TypeError,ValueError,AttributeError,ArithmeticError,
           OSError,EOFError,zlib.error,RecursionError)


def _id(row):
    return dict(at=row['at'],id=row['id'])


def _private_write(path, payload):
    require(len(payload)<=MAX_FILE,'archive_too_large')
    # Link only an already flushed owner-only file. Never replace any existing entry.
    with NamedTemporaryFile(dir=path.parent) as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
        os.link(f.name,path)


def _replay(body, details=None):
    require(body['schema']==SCHEMA and len(body['rounds'])==4,'invalid_archive')
    selected = [r['slot'] for r in body['rounds']]
    require(cohort([body['prior'],*selected],body['after'])==selected
            and len({r['id'] for r in selected})==4,'wrong_cohort_order')
    results = []
    for slot in body['rounds']:
        ref = slot['slot']
        require(re.fullmatch(RUN,ref['id']), 'invalid_round')
        if slot['state']=='unknown':
            require(set(slot)=={'state','slot','reason'} and slot['reason'], 'invalid_unknown')
            results.append(dict(at=ref['at'],state='unknown',reason=slot['reason']))
            continue
        require(slot['state']=='captured' and _id(slot['source']['summary'])==ref
                and digest(slot['source'])==slot['source_pin'],'wrong_slot_or_source')
        results.append(reproduce(slot['source'], details))
    n = sum(r['state']=='replayed' for r in results)
    return dict(state='complete' if n==4 else 'partial',replayed=n,unknown=4-n,
                scope='follow_after_initial_age_or_skew_only',execution_ready=False,rounds=results)


def reopen(path, expected, html=None):
    """Pin supplied separately by the operator, never taken from the file being checked."""
    require(path.is_file() and not path.is_symlink(),'missing_archive')
    with path.open('rb') as f:
        raw = f.read(MAX_FILE+1)
    require(len(raw)<=MAX_FILE and hashlib.sha256(raw).hexdigest()==expected,'wrong_archive_or_limit')
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
            data=f.read(MAX_JSON+1)
        require(len(data)<=MAX_JSON,'archive_expansion_limit')
        details = [] if html is not None else None
        result = dict(_replay(json.loads(data),details),sha256=expected)
    except INVALID as exc:
        raise Blocked('invalid_archive_evidence') from exc
    if html is not None:
        from polyarb.follow_reader import render
        require(re.fullmatch(r'orbit-follow-[a-zA-Z0-9_-]+\.html',html.name),'private_path_required')
        _private_write(html, render(result,details).encode())
    return result


def freeze(directory, after, path):
    require(not path.resolve().is_relative_to(directory.resolve())
            and re.fullmatch(r'orbit-follow-[a-zA-Z0-9_-]+\.json\.gz',path.name),'private_path_required')
    require(not path.exists() and not path.is_symlink(),'archive_already_exists')
    store = Store.readonly(directory)
    with store.snapshot() as view:
        rows = view.all('scout_round',limit=32)
        selected = cohort(rows,after)
        prior = max((r for r in rows if epoch(r['at'])<=epoch(after)),key=lambda r:epoch(r['at']))
        body = dict(schema=SCHEMA,after=after,prior=_id(prior),captured_at=utc(),rounds=[])
        for r in selected:
            ref = _id(r)
            try:
                source = project(view,r,directory)
                reproduce(source)
                slot = dict(state='captured',slot=ref,source=source,source_pin=digest(source))
            except INVALID as exc:
                reason = str(exc) if isinstance(exc,Blocked) and re.fullmatch('[a-z_]{1,64}',str(exc)) else 'source_unavailable'
                slot = dict(state='unknown',slot=ref,reason=reason)
            body['rounds'].append(slot)
    data = dumps(body,separators=(',',':'),allow_nan=False).encode()
    require(len(data)<=MAX_JSON,'archive_expansion_limit')
    # Validate the exact serialized inputs even if the working tree is later removed.
    result = _replay(json.loads(data))
    payload = gzip.compress(data,compresslevel=3,mtime=0)
    _private_write(path,payload)
    return dict(result,sha256=hashlib.sha256(payload).hexdigest())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_subparsers(dest='action',required=True)
    capture=actions.add_parser('freeze')
    capture.add_argument('--collector',type=Path,required=True)
    capture.add_argument('--after',required=True,help='UTC timestamp of the preceding publication')
    capture.add_argument('file',type=Path)
    read=actions.add_parser('replay')
    read.add_argument('file',type=Path)
    read.add_argument('--sha256',required=True)
    read.add_argument('--html',type=Path,help='write a new private orbit-follow-NAME.html report')
    args=parser.parse_args()
    try:
        out=(freeze(args.collector,args.after,args.file) if args.action=='freeze'
             else reopen(args.file,args.sha256,args.html))
    except INVALID as exc:
        print(dumps(dict(state='unverified',reason=str(exc) if isinstance(exc,Blocked)
                         else 'archive_io_or_format_error')),file=sys.stderr)
        return 1
    print(dumps(out,indent=2))
    return 0 if out['state']=='complete' else 2


if __name__=='__main__':
    raise SystemExit(main())
