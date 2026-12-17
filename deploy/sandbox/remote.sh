#!/usr/bin/env bash
# In CloudShell, after deploy.sh:  bash deploy/sandbox/remote.sh 'command'
# Runs the command as root on the semcache instance through Systems Manager (no SSH).
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1} AWS_PAGER=""
source "$HOME/semcache.env"
C=$(aws ssm send-command --instance-ids "$ID" --document-name AWS-RunShellScript \
  --parameters "$(jq -n --arg c "$1" '{commands:[$c],executionTimeout:["3600"]}')" \
  --query Command.CommandId --output text) || exit 1
while :; do
  S=$(aws ssm get-command-invocation --command-id "$C" --instance-id "$ID" --query Status --output text 2>/dev/null)
  case $S in Pending | InProgress | Delayed | "") sleep 3 ;; *) break ;; esac
done
aws ssm get-command-invocation --command-id "$C" --instance-id "$ID" \
  --query '[StandardOutputContent,StandardErrorContent]' --output text |
  sed "s/$(aws sts get-caller-identity --query Account --output text)/ACCOUNT/g"
[ "$S" = Success ]
