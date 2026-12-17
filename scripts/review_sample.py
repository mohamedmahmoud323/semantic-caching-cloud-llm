"""Export cache hits for manual answer-reuse review, or summarise a filled file."""

import argparse
import json
from pathlib import Path

from _bootstrap import ROOT  # noqa: F401

from semcache.experiments.review import export_review, summarise_review


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("run_dir", type=Path)
    export.add_argument("workload", type=Path)
    export.add_argument("--size", type=int, default=100)
    summary = commands.add_parser("summarise")
    summary.add_argument("review_csv", type=Path)
    args = parser.parse_args(argv)
    if args.command == "export":
        print(export_review(args.run_dir, args.workload, args.size))
    else:
        print(json.dumps(summarise_review(args.review_csv), indent=2))


if __name__ == "__main__":
    main()
