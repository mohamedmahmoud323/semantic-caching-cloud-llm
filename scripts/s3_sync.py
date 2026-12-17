"""Upload or download the prepared dataset or the experiment results (S3).

    python scripts/s3_sync.py upload dataset --bucket NAME              # dry run
    python scripts/s3_sync.py upload dataset --bucket NAME --yes --confirm-terms-read
    python scripts/s3_sync.py download dataset --bucket NAME --yes
    python scripts/s3_sync.py upload results --bucket NAME --yes
    python scripts/s3_sync.py upload results --bucket NAME --layout rrp --run-id RUN --yes
        # layout rrp: processed/ for the dataset, results/runs/RUN/ for results (raw/ is not copied)

Real transfers can incur AWS charges. Nothing is sent without --yes.
"""

import argparse

from _bootstrap import ROOT

from semcache import s3_sync
from semcache.config import Settings


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("direction", choices=["upload", "download"])
    parser.add_argument("what", choices=["dataset", "results"])
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--prefix", default="semcache")
    parser.add_argument("--layout", choices=["legacy", "rrp"], default="legacy",
                        help="legacy: <prefix>/dataset|results; rrp: processed/ and results/runs/<run-id>/")
    parser.add_argument("--run-id", help="with --layout rrp and results: the run folder")
    parser.add_argument("--yes", action="store_true", help="really transfer")
    parser.add_argument(
        "--confirm-terms-read", action="store_true",
        help="I have read the dataset's terms and they permit this private cloud copy",
    )
    args = parser.parse_args(argv)
    settings = Settings()
    if args.yes and args.direction == "upload" and args.what == "dataset":
        if not args.confirm_terms_read:
            raise SystemExit("read the dataset terms first, then add --confirm-terms-read")

    client = None
    if args.yes:
        import boto3

        client = boto3.client("s3", region_name=settings.aws_region)
    if args.layout == "rrp":
        if args.what == "results" and not args.run_id:
            raise SystemExit("--layout rrp needs --run-id for results")
        prefix = "processed" if args.what == "dataset" else f"results/runs/{args.run_id}"
    else:
        prefix = f"{args.prefix}/{args.what}"
    if args.what == "dataset":
        folder = ROOT / "data" / "processed"
        files = s3_sync.dataset_files(settings.dataset_manifest_path)
    else:
        folder = settings.results_dir
        if args.direction == "upload":
            files = dict.fromkeys(s3_sync.local_results(folder))
        elif args.yes:
            files = dict.fromkeys(s3_sync.list_names(client, args.bucket, prefix))
        else:
            print(f"dry run: would list and download s3://{args.bucket}/{prefix}/")
            return
    transfer = s3_sync.upload if args.direction == "upload" else s3_sync.download
    try:
        actions = transfer(client, args.bucket, prefix, folder, files, execute=args.yes)
    except s3_sync.SyncError as exc:
        raise SystemExit(str(exc))
    for action, key in actions:
        print(f"{action}: s3://{args.bucket}/{key}")
    print(f"{len(actions)} files" + ("" if args.yes else " (dry run, add --yes to transfer)"))


if __name__ == "__main__":
    main()
