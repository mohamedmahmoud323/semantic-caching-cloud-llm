# AWS deployment and restoration

Everything below runs in **your own AWS account** (bring your own credentials through the AWS CLI / CloudShell; nothing in this
repository contains credentials, account ids or keys). Our deployment used region `eu-north-1`. The final architecture diagram is in
`docs/architecture/` (`AWS_Architecture.drawio` plus SVG, PNG and PDF exports); the CloudFormation templates remain the authoritative description.
Cost: the base stack is nearly free; the serving stack costs about **0.2 USD/hour** (2 x m7i-flex.large, NAT gateway, ALB). Delete it when done.

## Components (what implements which requirement)

| Requirement | Where |
|---|---|
| EC2 compute | `deploy/setup_ec2.sh`, `deploy/semcache-http.service`, Launch Template in `deploy/cfn/semcache-serving.yaml` |
| S3 + EBS | Versioned, private, SSE-S3 bucket (`raw/ processed/ results/ summaries/`, Block Public Access on; `raw/` holds the unmodified original dataset, private, see `docs/dataset/README.md`) in `semcache-base.yaml`; 40 GB encrypted gp3 volume in the Launch Template; `scripts/s3_sync.py` |
| IAM | Instance role/profile, Lambda, task and execution roles, least privilege, no access keys (`semcache-base.yaml`, `deploy/iam-policy.json`); token in SSM SecureString. Per-member IAM users: `deploy/iam_team_users.sh` (group; **denied by the Free Tier service control policy in our account**) or `deploy/iam_team_users_direct.sh` (policy attached to each user; used in our account) |
| VPC | 2 public + 2 private subnets in 2 AZs, IGW, NAT, S3 gateway endpoint, security groups (instances accept 8080 only from the ALB; no SSH) |
| Auto Scaling + ELB | `semcache-serving.yaml`: ALB over two AZs, target group `/health`, ASG min 1 / desired 2 / max 3, CPU target tracking at 30 % (`TargetCpu`), per-instance admission limit `MaxInflight` (default 2) with `RetryAfterSeconds` (default 30), ALB idle timeout parameter `AlbIdleTimeout` (default 600 s; 120 s and 300 s both gave HTTP 504 in our load tests; keep it above `MaxInflight` x the slowest answer) |
| CloudWatch | Dashboard, alarms (CPU, unhealthy hosts, target 5xx `semcache-alb-target-5xx`, load-balancer 5xx `semcache-alb-elb-5xx`), agent config `deploy/cloudwatch-agent.json`, application log group `/semcache/app` |
| C1 Containers | `deploy/container/` (Dockerfile + job), ECR repository, ECS cluster and Fargate task definition in `semcache-base.yaml` |
| C2 Lambda | `deploy/lambda/summarise_results.py`: S3-triggered, writes `summaries/<run>.json/.md` |
| C3 CloudFormation | `deploy/cfn/semcache-base.yaml`, `semcache-serving.yaml` |

The HTTP service (`src/semcache/http_api.py`): `GET /health`, `GET /status` and `POST /ask` (body `{"question": "..."}`) with header `X-Api-Token`.

**Overload behaviour.** An instance accepts at most `SEMCACHE_MAX_INFLIGHT` `/ask` requests at once (running + waiting; default 2). The next one is refused at once
with `HTTP 503`, header `Retry-After: <seconds>` and body `{"error": "overloaded", ...}`, without calling the model. Bad or unauthorised requests never use a slot, and `/health`
stays 200 while busy (the instance is healthy, just full). **The ALB does not retry or re-route a 503**: it passes the 503 to the client, so clients must wait for
`Retry-After` and try again (`scripts/load_test.py --retries N` does this). Rejected requests are failures, not answers, and are reported separately from 200 and 504.
A 503 from an instance counts in the target-5xx alarm; a 504 produced by the load balancer counts in the load-balancer-5xx alarm.

**Scaling review.** The CPU policy reacts to average group CPU. One instance with a busy model peaks near 50 % group CPU (about one of two vCPUs), so the old target of 40 %
was reached late (about 3.5 min after load started in our test) and a new instance needs about 5 min more to load the model. The default target is now 30 %, which starts a few
minutes earlier; it cannot remove the boot delay, which is why admission control (fail fast) matters. A warm pool or a larger minimum would respond faster but costs money and was not added.

## Deploy

Requires the AWS CLI (v2), Python 3.13 and an account that allows IAM roles and CloudFormation. Replace the `<...>` placeholders.

```bash
# 0. token (never printed) and a bucket for the Lambda code
aws ssm put-parameter --name /semcache/api-token --type SecureString --value "$(openssl rand -hex 24)"
aws s3 mb s3://<code-bucket>
(cd deploy/lambda && zip -j /tmp/summarise_results.zip summarise_results.py)
aws s3 cp /tmp/summarise_results.zip s3://<code-bucket>/code/lambda/summarise_results.zip

# 1. base stack: network, bucket, roles, Lambda, ECR/ECS. AllowedCidr is MANDATORY: your own public IPv4 address as a /32
MYIP=<your-public-ipv4-address>
aws cloudformation deploy --stack-name semcache-base --template-file deploy/cfn/semcache-base.yaml \
  --capabilities CAPABILITY_NAMED_IAM --parameter-overrides BucketName=<unique-project-bucket> CodeBucket=<code-bucket> AllowedCidr=${MYIP}/32
# verify: exactly one port-80 rule, and it is your /32 (not 0.0.0.0/0)
aws ec2 describe-security-groups --filters Name=group-name,Values='*AlbSg*' --query 'SecurityGroups[].IpPermissions[].IpRanges[].CidrIp'
```

**Golden AMI.** The serving stack launches a prebuilt image with the code, Python environment, Granite files and the Ollama model already installed
(so scale-out takes minutes, not an hour). Build it once: launch an Amazon Linux 2023 x86_64 instance with the instance profile from the base stack, copy
this repository to `/opt/semcache`, run `sudo bash deploy/setup_ec2.sh` (installs Python 3.13, the packages, the CloudWatch agent, Ollama
and the model; see the script and `deploy/sandbox/instance_setup.sh`), install `deploy/semcache-http.service`, stop the instance and create an AMI from it.
Our AMI id is account-specific and not published.

```bash
# 2. serving stack from your AMI
aws cloudformation deploy --stack-name semcache-serving --template-file deploy/cfn/semcache-serving.yaml \
  --parameter-overrides AmiId=<your-ami-id>
# 3. endpoint, then ask (only the account owner can read the token); allow ~6 minutes for two healthy targets
ALB=$(aws cloudformation describe-stacks --stack-name semcache-serving --query "Stacks[0].Outputs[?OutputKey=='AlbDns'].OutputValue" --output text)
TOKEN=$(aws ssm get-parameter --name /semcache/api-token --with-decryption --query Parameter.Value --output text)
curl -s -X POST http://$ALB/ask -H "X-Api-Token: $TOKEN" -d '{"question":"What is semantic caching?"}'
# 4. when finished: removes NAT, load balancer, instances (the base stack and bucket stay)
aws cloudformation delete-stack --stack-name semcache-serving
```

Expected: the first ask is a MISS (tens of seconds to 2 minutes on CPU), the identical second ask is a HIT in milliseconds; a wrong token returns 401.
**Authorized client address (required).** `AllowedCidr` (base stack) decides who can reach the load balancer on port 80. The template's default is `0.0.0.0/0` (open to the whole internet), so it must always be set explicitly to your own address as a `/32` before deploying, as shown above; the API additionally needs the token. The reference deployment used a single `/32`. If your address changes (for example when demonstrating from another network), update the base stack with the new `AllowedCidr` and restore it afterwards. The listener is plain HTTP on port 80 with an API token, which is the academic demonstration configuration and not production-grade; a production system would use HTTPS (TLS).

## Fargate replay + Lambda summary

```bash
docker build -f deploy/container/Dockerfile -t semcache-replay .        # needs models/hf (python scripts/download_model.py) and docker
# push to the ECR repository created by the base stack, then:
aws ecs run-task --cluster semcache --task-definition semcache-replay --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[<private-subnet>],securityGroups=[<task-sg>],assignPublicIp=DISABLED}" \
  --overrides '{"containerOverrides":[{"name":"replay","environment":[{"name":"BUCKET","value":"<unique-project-bucket>"}]}]}'
```

The job needs the processed dataset in `s3://<bucket>/processed/` (produced by `scripts/prepare_dataset.py`; not distributed). It writes
`results/runs/<run>/`, which triggers the Lambda to write `summaries/<run>.md`. For the exact subnet and security-group outputs use
`aws cloudformation describe-stacks --stack-name semcache-base`.

## What was verified in our account

Base stack and serving stack created and re-created (about 6 min to two healthy targets); load test scaled the group 2 -> 3 across two AZs and back; Fargate replay exit 0;
Lambda summary matched the original results table; serving stack deleted afterwards (no NAT, ALB or instances left). Screenshots and logs are kept in
our private evidence folder, not here. The first load test also showed 504s (see limitations). Final rehearsal (17 Dec 2026): release `52770cf` deployed from the public
repository to the instance, 213 tests passed with the real LLM and embedding model, the golden AMI was rebuilt from that release, and the serving stack was deployed with the
300 s idle timeout and the ALB restricted to one /32. Short-answer load test: 72/72 HTTP 200, all correct. Heavy long-answer phase: 34 of 36 returned 504 at 300 s because of
queueing (see limitations). Note for scripts: when a token file is created on Windows it ends in CRLF; strip `\r` before storing it in SSM (a stored `\r` makes every request return 401).
