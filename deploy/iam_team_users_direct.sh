#!/usr/bin/env bash
# B4 (account-compatible variant) - four named team IAM users, each with the SAME least-privilege inline policy attached DIRECTLY to the user.
# Why: this account is governed by the AWS-managed Free Tier service control policy, which explicitly denies iam:CreateGroup, iam:AttachGroupPolicy,
# iam:PutGroupPolicy and iam:AddUserToGroup (so deploy/iam_team_users.sh, which uses a group, cannot run here). User-level inline policies are not denied.
# Run only with the account owner's authorisation. No access keys and no passwords are created (login-profile actions are also denied by that SCP,
# so the users cannot sign in until the account plan allows it; this satisfies "one IAM user per member with least privilege" but not interactive sign-in).
set -euo pipefail
export AWS_PAGER="" AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-eu-north-1}"
BUCKET="${1:?usage: iam_team_users.sh <project-bucket>}"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
POLICY=semcache-team-least-privilege
cat > /tmp/team-policy.json <<JSON
{"Version":"2012-10-17","Statement":[
 {"Sid":"DescribeProjectResources","Effect":"Allow","Action":["ec2:Describe*","elasticloadbalancing:Describe*","autoscaling:Describe*","cloudwatch:Describe*","cloudwatch:Get*","cloudwatch:List*","logs:Describe*","logs:Get*","logs:FilterLogEvents","logs:StartQuery","logs:StopQuery","logs:GetQueryResults","cloudformation:Describe*","cloudformation:List*","cloudformation:GetTemplate","ssm:DescribeInstanceInformation","lambda:GetFunction","lambda:ListFunctions","ecr:DescribeRepositories","ecs:Describe*","ecs:List*"],"Resource":"*"},
 {"Sid":"StartStopProjectInstancesOnly","Effect":"Allow","Action":["ec2:StartInstances","ec2:StopInstances","ec2:RebootInstances"],"Resource":"arn:aws:ec2:*:${ACCOUNT}:instance/*","Condition":{"StringEquals":{"aws:ResourceTag/Project":"semcache"}}},
 {"Sid":"SessionToProjectInstancesOnly","Effect":"Allow","Action":"ssm:StartSession","Resource":"arn:aws:ec2:*:${ACCOUNT}:instance/*","Condition":{"StringEquals":{"aws:ResourceTag/Project":"semcache"}}},
 {"Sid":"SessionDocument","Effect":"Allow","Action":["ssm:StartSession","ssm:TerminateSession","ssm:ResumeSession"],"Resource":["arn:aws:ssm:*:*:document/SSM-SessionManagerRunShell","arn:aws:ssm:*:*:session/\${aws:username}-*"]},
 {"Sid":"ReadProjectData","Effect":"Allow","Action":["s3:ListBucket"],"Resource":"arn:aws:s3:::${BUCKET}"},
 {"Sid":"ReadProcessedAndResults","Effect":"Allow","Action":["s3:GetObject"],"Resource":["arn:aws:s3:::${BUCKET}/processed/*","arn:aws:s3:::${BUCKET}/results/*","arn:aws:s3:::${BUCKET}/summaries/*"]},
 {"Sid":"WriteResultsOnly","Effect":"Allow","Action":["s3:PutObject"],"Resource":"arn:aws:s3:::${BUCKET}/results/*"},
 {"Sid":"SelfServiceCredentials","Effect":"Allow","Action":["iam:GetUser"],"Resource":"arn:aws:iam::${ACCOUNT}:user/\${aws:username}"}
]}
JSON
for u in mohamed-mahmoud omar-ayman rewan-mohamed mohamed-yosry; do
  aws iam create-user --user-name $u --tags Key=Project,Value=semcache >/dev/null 2>&1 || echo "$u exists"
  aws iam put-user-policy --user-name $u --policy-name $POLICY --policy-document file:///tmp/team-policy.json
done
for u in mohamed-mahmoud omar-ayman rewan-mohamed mohamed-yosry; do
  echo "$u keys=$(aws iam list-access-keys --user-name $u --query 'length(AccessKeyMetadata)' --output text) console-password=$(aws iam get-login-profile --user-name $u >/dev/null 2>&1 && echo yes || echo no) groups=$(aws iam list-groups-for-user --user-name $u --query 'length(Groups)' --output text) inline-policies=$(aws iam list-user-policies --user-name $u --query 'PolicyNames' --output text) attached-managed=$(aws iam list-attached-user-policies --user-name $u --query 'length(AttachedPolicies)' --output text)"
done
echo "Inline policy statements (same for every user):"
aws iam get-user-policy --user-name mohamed-mahmoud --policy-name $POLICY --query 'PolicyDocument.Statement[].Sid' --output text
echo "No access keys and no passwords were created."
