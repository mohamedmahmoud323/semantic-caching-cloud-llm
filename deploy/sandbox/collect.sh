#!/usr/bin/env bash
# Run in CloudShell after deploy.sh, before the session ends:  bash deploy/sandbox/collect.sh
# Writes ~/semcache-evidence.zip (account number removed). Download it with Actions > Download file.
set -euo pipefail
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1} AWS_PAGER=""
source "$HOME/semcache.env"
OUT=$HOME/evidence
rm -rf "$OUT" "$HOME/semcache-evidence.zip"
mkdir -p "$OUT/instance"

remote() { # run a command on the instance and wait for it
  local id status
  id=$(aws ssm send-command --instance-ids "$ID" --document-name AWS-RunShellScript \
    --parameters "$(jq -n --arg c "$1" '{commands:[$c]}')" --query Command.CommandId --output text)
  while :; do
    status=$(aws ssm get-command-invocation --command-id "$id" --instance-id "$ID" --query Status --output text 2>/dev/null || true)
    case $status in Pending | InProgress | Delayed | "") sleep 3 ;; *) break ;; esac
  done
  [ "$status" = Success ] || { echo "remote command failed: $status" >&2; return 1; }
}

remote "set -e; E=/var/log/semcache-evidence; mkdir -p \$E
cp /var/log/semcache-setup.log /var/log/semcache/app.log \$E/
journalctl -u ollama --no-pager > \$E/services.log
dmesg | grep -iE 'out of memory|oom-kill' > \$E/kernel_oom.txt || true
{ uname -r; lscpu; free -m; swapon --show; df -h /; HOME=/root ollama list; HOME=/root ollama ps; } > \$E/system.txt
/opt/semcache/.venv/bin/pip freeze > \$E/pip_freeze.txt
if [ -d /opt/semcache/results-cloud ]; then tar -C /opt/semcache --exclude='*.db*' -cf - results-cloud | tar -C \$E -xf -; fi
systemctl is-active ollama amazon-cloudwatch-agent > \$E/service_states.txt || true
tar -czf /tmp/evidence.tgz -C \$E .
aws s3 cp /tmp/evidence.tgz s3://$BUCKET/results/evidence.tgz --sse AES256 --region $AWS_DEFAULT_REGION --only-show-errors"
aws s3 cp "s3://$BUCKET/results/evidence.tgz" "$OUT/evidence.tgz" --only-show-errors
tar -xzf "$OUT/evidence.tgz" -C "$OUT/instance" && rm "$OUT/evidence.tgz"

aws s3 cp "s3://$BUCKET/results/final" "$OUT/final" --recursive --only-show-errors || true
aws ec2 describe-instances --instance-ids "$ID" > "$OUT/ec2_instance.json"
aws ec2 describe-instance-credit-specifications --instance-ids "$ID" > "$OUT/ec2_credits.json"
aws ec2 describe-volumes --filters Name=attachment.instance-id,Values="$ID" > "$OUT/ec2_volumes.json"
aws ec2 describe-security-groups --group-ids "$SG" > "$OUT/security_group.json"
aws s3api get-public-access-block --bucket "$BUCKET" > "$OUT/s3_public_access.json"
aws s3api get-bucket-encryption --bucket "$BUCKET" > "$OUT/s3_encryption.json"
aws s3 ls "s3://$BUCKET" --recursive > "$OUT/s3_objects.txt"
aws logs describe-log-streams --log-group-name /semcache/app > "$OUT/cloudwatch_log_streams.json" || true
aws cloudwatch list-metrics --namespace SemCache > "$OUT/cloudwatch_metric_list.json"

END=$(date -u +%FT%TZ)
START=$(date -u -d '3 hours ago' +%FT%TZ)
metric() { # namespace metric file
  aws cloudwatch get-metric-statistics --namespace "$1" --metric-name "$2" \
    --dimensions Name=InstanceId,Value="$ID" --start-time "$START" --end-time "$END" \
    --period 300 --statistics Average Maximum > "$OUT/cloudwatch_$3.json"
}
metric AWS/EC2 CPUUtilization cpu
metric AWS/EC2 CPUCreditBalance credit_balance
metric AWS/EC2 CPUSurplusCreditBalance surplus_credits
metric SemCache mem_used_percent memory

# remove the account number (and names containing it) everywhere
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
grep -rlI "$ACCOUNT" "$OUT" | xargs -r sed -i "s/$ACCOUNT/ACCOUNT/g"
(cd "$OUT" && zip -qr "$HOME/semcache-evidence.zip" .)
ls -l "$HOME/semcache-evidence.zip"
