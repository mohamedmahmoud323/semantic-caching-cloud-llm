"""Make blind review sheets for the team, or score the filled ones.

    python scripts/team_review.py make --members mohamed omar rewan yosry
    python scripts/team_review.py score

Needs the local pilot and the token-limit study. The sheets hold dataset question text, so
they stay in the ignored results/ folder. See docs/TEAM_REVIEW.md for the instructions.
"""

import argparse
import json

from _bootstrap import ROOT

from semcache.config import Settings
from semcache.experiments import team_review


def main() -> None:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("make")
    make.add_argument("--members", nargs="+", required=True)
    make.add_argument("--tag", help="pilot to sample (default: the configured output limit)")
    make.add_argument("--hits", type=int, default=30, help="cache hits per semantic approach")
    make.add_argument("--questions", type=int, default=20, help="questions of the limit study")
    make.add_argument("--seed", type=int, default=0)
    commands.add_parser("score")
    args = parser.parse_args()
    folder = settings.results_dir / "team-review"

    if args.command == "score":
        for kind in team_review.SHEETS:
            try:
                print(json.dumps(team_review.score(folder, kind), indent=2))
            except ValueError as exc:
                print(f"{kind}: {exc}")
        return

    tag = args.tag or f"t{settings.llm_max_tokens}"
    runs = [settings.results_dir / f"local-pilot-s1-{tag}-{arm}"
            for arm in ("semantic_fixed", "semantic_calibrated")]
    workload = ROOT / "data" / "processed" / "calibration" / "workload_seed1.jsonl"
    team_review.write_sheets(
        folder, "reuse", team_review.reuse_items(runs, workload, args.hits, args.seed),
        args.members, args.seed,
    )
    study = settings.results_dir / "token-limit-study" / "answers.jsonl"
    team_review.write_sheets(
        folder, "limits", team_review.limit_items(study, args.questions, args.seed),
        args.members, args.seed,
    )
    print(f"sheets written to {folder}")


if __name__ == "__main__":
    main()
