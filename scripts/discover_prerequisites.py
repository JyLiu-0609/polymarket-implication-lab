"""Find prerequisite leads in an existing rolling collector. No network, orders or models."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.market_catalog import FILE, connection
from polyarb.pipeline import latest
from polyarb.prerequisites import collect, archive, experiment
from polyarb.store import Store
from polyarb.util import Blocked, utc


def run(source, directory=None):
    source=Path(source).resolve()
    if not (source/'lab.sqlite3').is_file():
        raise Blocked('collector_database_not_found')
    if directory is not None:
        dest=Path(directory).resolve()
        if (dest.is_relative_to(source) or source.is_relative_to(dest)
                or (dest/'lab.sqlite3').exists() or (dest/FILE).is_symlink()):
            raise Blocked('separate_research_directory_required')
        if (dest/FILE).exists():
            if (dest/FILE).stat().st_nlink!=1:
                raise Blocked('linked_catalog')
            with connection(dest/FILE,readonly=True) as prior:
                tables={r[0] for r in prior.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not {'nominations','markets','checkpoint'}<=tables or 'discovery_pool' in tables:
                    raise Blocked('not_a_research_index')
    with Store.readonly(source).snapshot() as view,view.connect() as db:
        r=latest(view)
        if not r or r['mode']!='LIVE_PUBLIC_DATA_PAPER_ONLY':
            raise Blocked('live_metadata_required')
        sample=collect(db,r['config'],time.time())
    if directory is None:
        result=experiment(sample)
        return dict(mode='preview',read_at=utc(sample['now']),eligible=len(sample['eligible']),
                    matches=result['matches'],outside_retrieval=result['extra'],
                    pending=[dict(a=r['a'],b=r['b'],kind=r['kind'],flags=r['flags'])
                             for r in result['leads'] if r['status']=='needs_review'],
                    pricing=None)
    dest.mkdir(parents=True,exist_ok=True)
    with connection(dest/FILE) as db:
        return dict(mode='archive',**archive(db,sample))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collector',type=Path,required=True,help='existing collector directory (read only)')
    parser.add_argument('--workspace',type=Path,help='append pending records to a separate local research index, omit for preview')
    args=parser.parse_args()
    try:
        print(json.dumps(run(args.collector,args.workspace),ensure_ascii=False,indent=2))
    except (Blocked,KeyError,sqlite3.Error,OSError,TypeError) as exc:
        parser.error(str(exc))
