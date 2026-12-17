#!/usr/bin/env bash
# FINAL held-out run (team approval of 14 Dec 2026). On the instance, as root:
#   bash /opt/semcache/deploy/sandbox/final.sh <1|2> [--dry-run]
# Session 1: validation on the calibration split, model-free replay of the three test streams,
#            then No Cache and Fixed 0.80 on the first 50 requests of test stream 1.
# Session 2: Exact Cache and Calibrated 0.96 on the same 50 requests.
# A run folder that already exists is resumed (the runner rebuilds its cache from its log).
# Results are copied to S3 every minute. To stop: systemctl kill -s INT final
set -euo pipefail
SESSION=${1:-}
DRY=${2:-}
case $SESSION in
  1) ARMS="no_cache semantic_fixed" ;;
  2) ARMS="exact_match semantic_calibrated" ;;
  3) ARMS=${FINAL_ARMS:?session 3 needs FINAL_ARMS} ;; # only if something is left
  *) echo "first argument must be 1, 2 or 3" >&2; exit 2 ;;
esac
ARMS=${FINAL_ARMS:-$ARMS} # to resume or finish what an earlier session did not
N=50
ROOT=/opt/semcache
OUT=$ROOT/results-cloud/final
WORKLOAD=data/processed/test/workload_seed1.jsonl
PRICE=${PRICE:-0.0418}
PRICE_SOURCE=${PRICE_SOURCE:-"aws.amazon.com/ec2/instance-types/t3/ (Linux, us-east-1), read 2026-12-14"}
REGION=$(cat /etc/semcache-region 2>/dev/null || echo us-east-1)
AS_APP="setpriv --reuid=semcache --regid=semcache --init-groups env HOME=/home/semcache"

say() { echo "== $(date -u +%FT%TZ) $*"; }
command_for() { # arm: the runner's command line
  local resume=""
  [ -f "$OUT/final-n$N-$1/metadata.json" ] && resume=--resume
  echo ".venv/bin/python scripts/run_experiment.py --arm $1 --run-id final-n$N-$1" \
    "--workload $WORKLOAD --out $OUT --limit $N --final-evaluation" \
    "--infra-usd-per-hour $PRICE $resume"
}

if [ "$DRY" = --dry-run ]; then
  [ "$SESSION" = 1 ] && echo "decisions calibration --check; decisions test --final-evaluation"
  for arm in $ARMS; do command_for "$arm"; done
  exit 0
fi

exec 9>/run/semcache-experiment.lock
flock -n 9 || { echo "another experiment holds the lock" >&2; exit 1; }
if pgrep -f scripts/run_experiment.py >/dev/null; then echo "a runner is already running" >&2; exit 1; fi

cd $ROOT
BUCKET=$(cat /etc/semcache-bucket)
S3="aws s3 cp --region $REGION --only-show-errors"
say "dataset"
$S3 "s3://$BUCKET/semcache/dataset" data/processed --recursive
python3.13 - <<'EOF'
import hashlib, json, pathlib
for name, want in json.loads(pathlib.Path("docs/dataset/manifest.json").read_text())["files_sha256"].items():
    got = hashlib.sha256(pathlib.Path("data/processed", name).read_bytes()).hexdigest()
    assert got == want, f"{name} does not match the manifest"
print("8 dataset files match the manifest")
EOF
mkdir -p "$OUT/decisions"
$S3 "s3://$BUCKET/results/final" "$OUT" --recursive || true # an earlier session's folders
chown -R semcache:semcache data "$ROOT/results-cloud"

save() { $S3 "$OUT" "s3://$BUCKET/results/final" --recursive --exclude '*.db*' --sse AES256 || true; }
(while sleep 60; do save; done) 9>&- &
SYNC=$!
trap 'kill $SYNC 2>/dev/null || true; save' EXIT
set -a && . /etc/semcache/semcache.env && set +a

say "machine"
TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
meta() { curl -s -H "X-aws-ec2-metadata-token: $TOKEN" "http://169.254.169.254/latest/meta-data/$1"; }
{
  echo "session: $SESSION   started: $(date -u +%FT%TZ)"
  echo "instance: $(meta instance-type) $(meta instance-id)"
  uname -r
  lscpu
  free -m
  swapon --show
  HOME=/root ollama --version
  HOME=/root ollama list
  sha256sum /tmp/semcache.zip
  cat /etc/semcache/semcache.env
  .venv/bin/pip freeze
} > "$OUT/machine_session$SESSION.txt" 2>&1

if [ "$SESSION" = 1 ]; then
  systemctl stop ollama # the model and the embedding run would compete for memory
  say "validation on the calibration split"
  $AS_APP .venv/bin/python deploy/sandbox/decisions.py calibration --check --out "$OUT/decisions"
  say "model-free replay of the held-out streams"
  $AS_APP .venv/bin/python deploy/sandbox/decisions.py test --final-evaluation --out "$OUT/decisions"
  save
fi

for arm in $ARMS; do
  # every approach starts from a freshly loaded model
  systemctl restart ollama
  curl -s --retry 30 --retry-delay 2 --retry-connrefused http://127.0.0.1:11434/api/version >/dev/null
  curl -s -m 900 http://127.0.0.1:11434/api/generate \
    -d "{\"model\":\"$SEMCACHE_LLM_MODEL\",\"keep_alive\":-1}" >/dev/null
  say "start $arm"
  $AS_APP $(command_for "$arm") --infra-price-source "$PRICE_SOURCE"
  say "end $arm"
  save
done
say done
