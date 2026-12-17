"""Lambda: summarise one finished experiment run.

Trigger: S3 ObjectCreated, prefix results/runs/, suffix metadata.json (set in the base stack).
It reads the run's decisions_*.json files (written before metadata.json), computes a comparison
table per split (hit rate and incorrect-reuse rate per approach, mean over the streams; splits are never mixed) and writes
summaries/<run-id>.json and summaries/<run-id>.md.

No recursion: the output prefix (summaries/) is not the trigger prefix, and the handler refuses any key
that is not exactly results/runs/<run-id>/metadata.json.
"""

import json
import os
import re
import urllib.parse

import boto3

s3 = boto3.client("s3")
KEY = re.compile(r"^results/runs/([A-Za-z0-9._-]{1,80})/metadata\.json$")
OUTPUT_PREFIX = "summaries/"


def summarise(rows):
    out = {}
    for row in rows:
        out.setdefault(row["arm"], []).append(row)
    table = {}
    for arm, items in out.items():
        n = len(items)
        table[arm] = {
            "streams": n,
            "hit_rate_mean": round(sum(r["hit_rate"] for r in items) / n, 4),
            "incorrect_hit_rate_mean": round(sum(r["incorrect_hit_rate"] for r in items) / n, 4),
        }
    return table


def handler(event, context):
    done = []
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        match = KEY.match(key)
        if not match or key.startswith(OUTPUT_PREFIX):
            print(json.dumps({"skipped": "not a run marker"}))
            continue
        run = match.group(1)
        folder = f"results/runs/{run}/"
        by_split = {}
        for split in ("calibration", "test"):
            name = f"{folder}decisions_{split}.json"
            try:
                body = s3.get_object(Bucket=bucket, Key=name)["Body"].read()
            except s3.exceptions.NoSuchKey:
                continue
            by_split[split] = summarise(json.loads(body))
        if not by_split:
            print(json.dumps({"run": run, "error": "no decisions files"}))
            continue
        # The splits are never averaged together: "test" is the held-out evaluation, "calibration" the tuning split.
        table = by_split.get("test") or next(iter(by_split.values()))
        meta = json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        summary = {"run": run, "source_metadata": meta, "comparison": table, "by_split": by_split}
        lines = []
        for split, tab in by_split.items():
            lines += [f"### {split} split", "", "| Approach | Hit rate | Incorrect reuse |", "|---|---|---|"] + [
                f"| {arm} | {v['hit_rate_mean']:.1%} | {v['incorrect_hit_rate_mean']:.2%} |"
                for arm, v in sorted(tab.items())] + [""]
        s3.put_object(Bucket=bucket, Key=f"{OUTPUT_PREFIX}{run}.json", ServerSideEncryption="AES256",
                      Body=json.dumps(summary, indent=2).encode(), ContentType="application/json")
        s3.put_object(Bucket=bucket, Key=f"{OUTPUT_PREFIX}{run}.md", ServerSideEncryption="AES256",
                      Body="\n".join(lines).encode(), ContentType="text/markdown")
        print(json.dumps({"run": run, "summarised_splits": sorted(by_split), "arms": sorted(table)}))
        done.append(run)
    return {"summarised": done}
