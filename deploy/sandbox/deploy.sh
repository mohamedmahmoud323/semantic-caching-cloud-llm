#!/usr/bin/env bash
# Run in AWS CloudShell (region = the CloudShell region; us-east-1 if unset):
#   unzip -o semcache.zip 'deploy/sandbox/*' && bash deploy/sandbox/deploy.sh semcache.zip
# Creates, if missing: one private S3 bucket, one security group with NO inbound rule (the demo is
# a command line reached through Systems Manager, so no port is opened) and one instance that
# installs the application by itself. Touches nothing else.
# Settings, all optional (defaults reproduce the AWS Academy Sandbox deployment):
#   INSTANCE_TYPE=t3.medium  INSTANCE_PROFILE=LabInstanceProfile  VOLUME_TYPE=gp2  VOLUME_GB=30
# For a personal account run  bash deploy/sandbox/iam_personal.sh  first and pass
#   INSTANCE_PROFILE=semcache-ec2-profile
set -euo pipefail
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1} AWS_PAGER=""
INSTANCE_TYPE=${INSTANCE_TYPE:-t3.medium}
INSTANCE_PROFILE=${INSTANCE_PROFILE:-LabInstanceProfile}
VOLUME_TYPE=${VOLUME_TYPE:-gp2}
VOLUME_GB=${VOLUME_GB:-30}
# CPU credits exist only on burstable (t2/t3/t4g) types
CREDITS=(); case $INSTANCE_TYPE in t2.*|t3.*|t3a.*) CREDITS=(--credit-specification CpuCredits=unlimited) ;; esac
ZIP=${1:?usage: deploy.sh semcache.zip}

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="semcache-$(printf %s "$ACCOUNT" | sha256sum | cut -c1-12)"
TAGS='{Key=Project,Value=semcache}'

if ! aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  # outside us-east-1 S3 requires the region as a location constraint
  if [ "$AWS_DEFAULT_REGION" = us-east-1 ]; then aws s3api create-bucket --bucket "$BUCKET" >/dev/null
  else aws s3api create-bucket --bucket "$BUCKET" --create-bucket-configuration LocationConstraint="$AWS_DEFAULT_REGION" >/dev/null; fi
fi
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-bucket-tagging --bucket "$BUCKET" --tagging "TagSet=[$TAGS]"
aws s3 cp "$ZIP" "s3://$BUCKET/code/semcache.zip" --sse AES256 --only-show-errors

VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
SG=$(aws ec2 describe-security-groups --filters Name=group-name,Values=semcache-web Name=vpc-id,Values="$VPC" \
  --query 'SecurityGroups[0].GroupId' --output text)
if [ "$SG" = None ]; then
  SG=$(aws ec2 create-security-group --group-name semcache-web --description "SemCache demo, no inbound rules" \
    --vpc-id "$VPC" --tag-specifications "ResourceType=security-group,Tags=[$TAGS]" --query GroupId --output text)
fi

ID=$(aws ec2 describe-instances --filters Name=tag:Project,Values=semcache \
  Name=instance-state-name,Values=pending,running --query 'Reservations[].Instances[].InstanceId' --output text)
if [ -z "$ID" ]; then
  AMI=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
    --query Parameter.Value --output text)
  cat > /tmp/userdata.sh <<EOF
#!/bin/bash
export HOME=/root
mkdir -p /opt/semcache && cd /opt/semcache
echo "$AWS_DEFAULT_REGION" > /etc/semcache-region
aws s3 cp s3://$BUCKET/code/semcache.zip /tmp/semcache.zip --region $AWS_DEFAULT_REGION
command -v unzip >/dev/null || dnf install -y unzip
unzip -oq /tmp/semcache.zip -d /opt/semcache
echo "$BUCKET" > /etc/semcache-bucket
bash /opt/semcache/deploy/sandbox/instance_setup.sh > /var/log/semcache-setup.log 2>&1
echo "exit=\$?" >> /var/log/semcache-setup.log
EOF
  ID=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$INSTANCE_TYPE" --count 1 \
    --security-group-ids "$SG" --iam-instance-profile Name="$INSTANCE_PROFILE" \
    --block-device-mappings "DeviceName=/dev/xvda,Ebs={VolumeSize=$VOLUME_GB,VolumeType=$VOLUME_TYPE,DeleteOnTermination=true,Encrypted=true}" \
    --metadata-options HttpTokens=required,HttpEndpoint=enabled \
    "${CREDITS[@]}" \
    --user-data file:///tmp/userdata.sh \
    --tag-specifications "ResourceType=instance,Tags=[$TAGS,{Key=Name,Value=semcache-app}]" \
      "ResourceType=volume,Tags=[$TAGS]" \
    --query 'Instances[0].InstanceId' --output text)
fi
aws ec2 wait instance-running --instance-ids "$ID"
IP=$(aws ec2 describe-instances --instance-ids "$ID" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
printf 'BUCKET=%s\nID=%s\nIP=%s\nSG=%s\n' "$BUCKET" "$ID" "$IP" "$SG" > "$HOME/semcache.env"
echo "instance $ID running (public IP $IP, no inbound port open). Waiting for setup (about 5 minutes)..."
for _ in $(seq 60); do
  sleep 20
  # fails until Systems Manager knows the instance and the setup has written its last line
  if LINE=$(bash "$(dirname "$0")/remote.sh" 'grep ^exit= /var/log/semcache-setup.log' 2>/dev/null); then
    echo "setup finished: $LINE"
    if [[ $LINE == exit=0* ]]; then
      echo "Live demo: EC2 console > Instances > semcache-app > Connect > Session Manager, then run: semcache-demo"
      echo "Or from CloudShell: aws ssm start-session --target $ID   (needs the Session Manager plugin)"
      exit 0
    fi
    break
  fi
done
echo "setup failed or timed out; see: bash deploy/sandbox/remote.sh 'tail -40 /var/log/semcache-setup.log'" >&2
exit 1
