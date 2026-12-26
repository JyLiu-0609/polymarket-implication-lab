"""Reconcile retained clock failures in up to eight existing local rounds."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from polyarb.follow_clocks import replay
from polyarb.observation_window import require
from polyarb.store import Store


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data',type=Path)
    parser.add_argument('rounds',nargs='+')
    args=parser.parse_args()
    require(len(args.rounds)<=8 and len(set(args.rounds))==len(args.rounds),'duplicate_or_excess_rounds')
    db=Store.readonly(args.data)
    print(json.dumps([replay(db,rid) for rid in args.rounds],indent=2))
