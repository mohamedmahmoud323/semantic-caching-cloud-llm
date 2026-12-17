"""Container entry point: replay the cache decisions with the frozen thresholds, S3 in and out.

Environment: BUCKET (required), AWS_REGION, RUN_ID (default: replay-<UTC timestamp>).
Reads processed/{calibration,test}/workload_seed{1,2,3}.jsonl with boto3, runs
deploy/sandbox/decisions.py (checksums against docs/dataset/manifest.json; the calibration split
must reproduce the known counts), and writes results/runs/<RUN_ID>/ with metadata.json last.
"""

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import boto3

BUCKET = os.environ["BUCKET"]
REGION = os.environ.get("AWS_REGION", "eu-north-1")
RUN = os.environ.get("RUN_ID") or datetime.now(timezone.utc).strftime("replay-%Y%m%dT%H%M%SZ")
ROOT = Path(__file__).resolve().parent
OUT = Path("/tmp/out")
s3 = boto3.client("s3", region_name=REGION)


def main() -> int:
    for split in ("calibration", "test"):
        for seed in (1, 2, 3):
            name = f"{split}/workload_seed{seed}.jsonl"
            target = ROOT / "data" / "processed" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(BUCKET, f"processed/{name}", str(target))  # direct S3 read
            print("downloaded", name, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    py = [sys.executable, str(ROOT / "deploy/sandbox/decisions.py")]
    runs = [py + ["calibration", "--check", "--out", str(OUT)],
            py + ["test", "--final-evaluation", "--out", str(OUT)]]
    status = [subprocess.run(cmd).returncode for cmd in runs]
    files = sorted(OUT.glob("decisions_*.json"))
    digests = {}
    for path in files:
        digests[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        s3.put_object(Bucket=BUCKET, Key=f"results/runs/{RUN}/{path.name}",  # direct S3 write
                      Body=path.read_bytes(), ServerSideEncryption="AES256",
                      Metadata={"sha256": digests[path.name]})
    meta = {"run": RUN, "finished_utc": datetime.now(timezone.utc).isoformat(),
            "exit_codes": status, "files_sha256": digests,
            "note": "model-free replay of cache decisions; frozen thresholds; no LLM"}
    s3.put_object(Bucket=BUCKET, Key=f"results/runs/{RUN}/metadata.json",
                  Body=json.dumps(meta, indent=2).encode(), ServerSideEncryption="AES256")
    print("uploaded", RUN, meta["exit_codes"], flush=True)
    return max(status)


if __name__ == "__main__":
    sys.exit(main())
