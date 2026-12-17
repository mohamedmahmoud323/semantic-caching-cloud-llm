"""Write comparison tables and graphs for completed run folders."""

import argparse
import json
from pathlib import Path

from _bootstrap import ROOT

from semcache.experiments.compare import compare_runs


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "comparison")
    args = parser.parse_args(argv)
    print(json.dumps(compare_runs(args.runs, args.out), indent=2))


if __name__ == "__main__":
    main()
