"""Offline inspection of one Orbit cost receipt. No store, credentials or network."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from polyarb.receipt import MAX_BYTES, decode, verify
from polyarb.util import Blocked, dumps


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('receipt',type=Path)
    parser.add_argument('--shares',help='an additional quantity to test against the same two asks')
    args=parser.parse_args()
    try:
        if not args.receipt.is_file():
            raise Blocked('receipt_not_found')
        with args.receipt.open('rb') as handle:
            record=decode(handle.read(MAX_BYTES+1))
        result=verify(record,args.shares)
    except (OSError,Blocked) as exc:
        print(dumps(dict(state='unverified',reason=str(exc) if isinstance(exc,Blocked) else 'read_failed')),
              file=sys.stderr)
        return 1
    print(dumps(result,indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
