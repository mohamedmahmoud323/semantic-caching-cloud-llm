#!/usr/bin/env bash
# CloudShell, personal AWS account, once, BEFORE deploy.sh:  bash deploy/sandbox/iam_personal.sh
# Creates the instance role the application needs (the AWS Academy Sandbox supplies LabInstanceProfile instead):
#   - Systems Manager (Session Manager and Run Command, no SSH)   AmazonSSMManagedInstanceCore
#   - CloudWatch agent (metrics and logs)                         CloudWatchAgentServerPolicy
#   - read/write on the project's private bucket only             inline policy
# Idempotent. Touches nothing else.
set -euo pipefail
export AWS_PAGER=""
ROLE=semcache-ec2-role
PROFILE=semcache-ec2-profile
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="semcache-$(printf %s "$ACCOUNT" | sha256sum | cut -c1-12)"   # same rule as deploy.sh
TAG='Key=Project,Value=semcache'

if ! aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  aws iam create-role --role-name "$ROLE" --tags "$TAG" \
    --description "SemCache EC2 instance role (SSM, CloudWatch agent, project bucket)" \
    --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
fi
for P in AmazonSSMManagedInstanceCore CloudWatchAgentServerPolicy; do
  aws iam attach-role-policy --role-name "$ROLE" --policy-arn "arn:aws:iam::aws:policy/$P"
done
aws iam put-role-policy --role-name "$ROLE" --policy-name semcache-project-bucket --policy-document "{
  \"Version\":\"2012-10-17\",\"Statement\":[
   {\"Sid\":\"ListProjectBucket\",\"Effect\":\"Allow\",\"Action\":\"s3:ListBucket\",\"Resource\":\"arn:aws:s3:::$BUCKET\"},
   {\"Sid\":\"ReadWriteProjectObjects\",\"Effect\":\"Allow\",\"Action\":[\"s3:GetObject\",\"s3:PutObject\"],\"Resource\":\"arn:aws:s3:::$BUCKET/*\"}]}"
if ! aws iam get-instance-profile --instance-profile-name "$PROFILE" >/dev/null 2>&1; then
  aws iam create-instance-profile --instance-profile-name "$PROFILE" --tags "$TAG" >/dev/null
  aws iam add-role-to-instance-profile --instance-profile-name "$PROFILE" --role-name "$ROLE"
  sleep 10   # IAM is eventually consistent
fi
echo "role $ROLE and instance profile $PROFILE ready (bucket policy scope: $BUCKET)"
echo "next:  INSTANCE_PROFILE=$PROFILE INSTANCE_TYPE=m7i-flex.large VOLUME_TYPE=gp3 bash deploy/sandbox/deploy.sh semcache.zip"
