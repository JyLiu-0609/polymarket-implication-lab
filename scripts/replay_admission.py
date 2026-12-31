"""Replay one to four complete, pinned pool snapshots into a NEW local index."""
import argparse
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.admission import replay


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--snapshot', nargs=2, action='append', required=True, metavar=('FILE','DIGEST'))
    p.add_argument('--previous', type=Path, action='append', default=[], help='optional earlier H1–H4 roster directory')
    p.add_argument('--output', type=Path, help='new private admission.sqlite3, otherwise in memory')
    args = p.parse_args()
    if len(args.snapshot)>4 or any(Path(name).stat().st_size>32*1024**2 for name,_ in args.snapshot):
        p.error('limit: four snapshots of at most 32 MiB each')
    samples = [(json.loads(Path(name).read_text(encoding='utf-8')),pin) for name,pin in args.snapshot]
    with closing(sqlite3.connect(':memory:')) as db:
        result = replay(db,samples,previous=args.previous)
        if args.output:
            args.output.touch(mode=0o600,exist_ok=False)
            with closing(sqlite3.connect(args.output)) as output:
                db.backup(output)
    print(json.dumps(result,indent=2,sort_keys=True))


if __name__=='__main__':
    main()
