#!/usr/bin/env bash
# PRELIMINARY cloud run on the CALIBRATION split, on the instance, as root:
#   bash /opt/semcache/deploy/sandbox/experiment.sh <requests-per-approach>
# Runs the four approaches one after another on the same first N requests of one stream,
# with the existing runner (scripts/run_experiment.py). The runner refuses test-split files
# here because --final-evaluation is never passed. Results are copied to S3 after each run.
set -euo pipefail
N=$1
cd /opt/semcache
BUCKET=$(cat /etc/semcache-bucket)
REGION=$(cat /etc/semcache-region 2>/dev/null || echo us-east-1)
PRICE=${PRICE:-0.0418}
PRICE_SOURCE=${PRICE_SOURCE:-"aws.amazon.com/ec2/instance-types/t3/ (Linux, us-east-1), read 2026-12-14"}
WORKLOAD=data/processed/calibration/workload_seed1.jsonl
OUT=/opt/semcache/results-cloud
aws s3 cp "s3://$BUCKET/semcache/dataset" data/processed --recursive --region $REGION --only-show-errors
mkdir -p "$OUT" && chown -R semcache:semcache data "$OUT"

set -a && . /etc/semcache/semcache.env && set +a
# load the model first, so no approach pays the loading time
curl -s http://127.0.0.1:11434/api/generate -d "{\"model\":\"$SEMCACHE_LLM_MODEL\",\"keep_alive\":-1}" >/dev/null

# setpriv, not sudo: the run must stay inside the calling service, so stopping that stops it
for arm in no_cache exact_match semantic_fixed semantic_calibrated; do
  echo "== $(date -u +%T) $arm"
  setpriv --reuid=semcache --regid=semcache --init-groups env HOME=/home/semcache .venv/bin/python scripts/run_experiment.py \
    --arm "$arm" --run-id "prelim-cloud-n$N-$arm" --workload "$WORKLOAD" --out "$OUT" --limit "$N" \
    --infra-usd-per-hour "$PRICE" \
    --infra-price-source "$PRICE_SOURCE"
  aws s3 cp "$OUT" "s3://$BUCKET/results/experiments" --recursive --exclude '*.db*' \
    --sse AES256 --region $REGION --only-show-errors
done
echo "== $(date -u +%T) done"
