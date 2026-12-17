#!/usr/bin/env bash
# In CloudShell, after deploy.sh. Upload a ZIP of the eight files of data/processed (paths as in
# docs/dataset/manifest.json) first:  bash deploy/sandbox/upload_dataset.sh dataset.zip
# Copies them to s3://<private bucket>/semcache/dataset/ and checks every SHA-256, before and
# after. Read the dataset's terms first: non-commercial use, no redistribution.
set -euo pipefail
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1} AWS_PAGER=""
ZIP=$(realpath "$1")
source "$HOME/semcache.env"
unzip -oq "$HOME/semcache.zip" docs/dataset/manifest.json -d "$HOME/repo"
rm -rf "$HOME/ds" "$HOME/back"
unzip -oq "$ZIP" -d "$HOME/ds"
jq -r '.files_sha256 | to_entries[] | "\(.value)  \(.key)"' "$HOME/repo/docs/dataset/manifest.json" > "$HOME/ds.sha256"
(cd "$HOME/ds" && sha256sum --quiet -c "$HOME/ds.sha256")
while read -r sum name; do
  aws s3 cp "$HOME/ds/$name" "s3://$BUCKET/semcache/dataset/$name" --sse AES256 \
    --metadata sha256="$sum" --only-show-errors
done < "$HOME/ds.sha256"
aws s3 cp "s3://$BUCKET/semcache/dataset" "$HOME/back" --recursive --only-show-errors
(cd "$HOME/back" && sha256sum -c "$HOME/ds.sha256")
aws s3api get-public-access-block --bucket "$BUCKET" --query PublicAccessBlockConfiguration --output text
aws s3api get-bucket-policy --bucket "$BUCKET" >/dev/null 2>&1 && echo "bucket HAS a policy" || echo "no bucket policy"
aws s3 ls "s3://$BUCKET/semcache/dataset/" --recursive | awk '{n++; s+=$3} END {print n" objects, "s" bytes"}'
rm -rf "$HOME/ds" "$HOME/back" "$ZIP" "$HOME"/dataset.part*
