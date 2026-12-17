#!/usr/bin/env bash
# B4 - four named team IAM users in one group with a least-privilege policy.
# RUN ONLY AFTER the account owner explicitly authorises creating the users.
# No access keys are created and no passwords are set here: each person signs in through the console after the
# owner sets an initial password themselves (or uses IAM Identity Center). Console login profiles are NOT created.
set -euo pipefail
export AWS_PAGER="" AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-eu-north-1}"
BUCKET="${1:?usage: iam_team_users.sh <project-bucket>}"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
GROUP=semcache-team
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
 {"Sid":"SelfServiceCredentials","Effect":"Allow","Action":["iam:ChangePassword","iam:GetUser"],"Resource":"arn:aws:iam::${ACCOUNT}:user/\${aws:username}"}
]}
JSON
aws iam create-group --group-name $GROUP >/dev/null 2>&1 || true
aws iam put-group-policy --group-name $GROUP --policy-name $POLICY --policy-document file:///tmp/team-policy.json
for u in mohamed-mahmoud omar-ayman rewan-mohamed mohamed-yosry; do
  aws iam create-user --user-name $u --tags Key=Project,Value=semcache >/dev/null 2>&1 || echo "$u exists"
  aws iam add-user-to-group --user-name $u --group-name $GROUP
done
aws iam get-group --group-name $GROUP --query 'Users[].UserName' --output text
echo "Group policy attached. No access keys and no passwords were created."
