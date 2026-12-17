# AWS Academy Sandbox: deploy and run the live command-line demo

The Sandbox deletes everything when a session ends (180 minutes), so each session and the live
demonstration start from nothing. Allow about 15 minutes before you need the demo. The server has
**no inbound port open**: the demo is a command line reached through AWS Systems Manager.

## Deploy

1. On your computer: `powershell -ExecutionPolicy Bypass -File deploy\sandbox\package.ps1`
   (writes `deploy\sandbox\out\semcache.zip`).
2. AWS Academy > Cloud Foundations > Sandbox > **Start Lab**, then **AWS**. Open CloudShell (`us-east-1`).
3. CloudShell > Actions > **Upload file**: `semcache.zip`. CloudShell does not overwrite: run
   `rm -f semcache.zip` first if an old copy is there.
4. In CloudShell: `unzip -oq semcache.zip 'deploy/sandbox/*' && bash deploy/sandbox/deploy.sh semcache.zip`
5. `deploy.sh` waits for the setup and prints `setup finished: exit=0`.

## Live demo (what the instructor sees)

Open the instance in the EC2 console: **Instances > semcache-app > Connect > Session Manager > Connect**.
In the terminal that opens:

    semcache-demo

Then type questions. Useful sequence: ask a question; ask a paraphrase; `/approach 3` and repeat
to see the fixed threshold reuse more; `/compare <question>`; `/stats`; `/results`. See the project
README for all commands. From CloudShell, if the Session Manager plugin is present:
`aws ssm start-session --target <instance-id>`; without a terminal, run one command:

    bash deploy/sandbox/remote.sh 'semcache-demo --approach 4 --ask "Why is the sea salty?" --ask "Why is the sea salty?"'

Notes: the model writes about 3 tokens per second on this server, so a miss takes 35 to 66 seconds
(512-token answers over 3 minutes); a cache hit takes well under a second. Ask a few questions
beforehand so hits show at once. The first answer after a restart is slower (model load).

## Check

Short smoke test, one real model call (about 1 to 2 minutes):

    bash deploy/sandbox/remote.sh 'semcache-demo --approach 4 --ask "Why is the sea salty?" --ask "Why is the sea salty?"'

Full check of the four approaches (about 8 minutes, several model calls):

    bash deploy/sandbox/remote.sh "sudo -H -u semcache bash -c 'set -a; . /etc/semcache/semcache.env; set +a; cd /opt/semcache; .venv/bin/python deploy/sandbox/smoke.py /var/log/semcache-evidence'"

**Before the session ends:** `bash deploy/sandbox/collect.sh`, then Actions > **Download file** `semcache-evidence.zip`.

## Dataset (only after reading its terms)

Zip the eight files of `data/processed` with the paths used in `docs/dataset/manifest.json`, upload the
ZIP with CloudShell (split it below 10 MB if the upload tool needs that), then
`bash deploy/sandbox/upload_dataset.sh dataset.zip`. `deploy.sh` must have run first. The demo itself
does not need the dataset.

## Files

| File | Runs on | Purpose |
|---|---|---|
| `package.ps1` | your computer | build the upload ZIP |
| `deploy.sh` | CloudShell | bucket, security group without inbound rules, one `t3.medium` |
| `instance_setup.sh` | the server (automatic) | swap, Ollama and model, application, demo command, sampler |
| `../setup_ec2.sh` | the server (automatic) | Python environment, embedding model, `semcache-demo`, CloudWatch agent |
| `demo.sh` | the server | installed as `semcache-demo` |
| `remote.sh` | CloudShell | run a command on the server without SSH |
| `smoke.py` | the server | four approaches, real requests (no web server) |
| `upload_dataset.sh` | CloudShell | copy the dataset to the private bucket, with checksums |
| `experiment.sh` | the server | preliminary run on the calibration split |
| `final.sh` | the server | the held-out run, as done on 14 and 15 December |
| `decisions.py` | the server | hit and incorrect-reuse rates without the model |
| `collect.sh` | CloudShell | logs, samples, configuration, CloudWatch data |

Before every session, run `package.ps1` again so that `semcache.zip` holds the current scripts.

## Final held-out run (done; do not repeat)

Completed on 14 and 15 December in three sessions; results and commands:
`docs/cloud-evidence/FINAL_VERIFICATION_REPORT.md` (in the external evidence folder `CS489_Project_Evidence/`). Each session ran
`systemd-run --unit=final bash -c "bash /opt/semcache/deploy/sandbox/final.sh <1|2|3> > /var/log/semcache-evidence/final.log 2>&1"`
(`final.sh 3` with `FINAL_ARMS=semantic_calibrated`). Those runs used the earlier web-version package,
preserved in the evidence folder under `deploy/sandbox/out/legacy_web_version_2026-12-14/`; the experiment runner and the data
scripts are the same code. `final.sh` and `experiment.sh` since lost only their lines that stopped and
restarted the web service.
## Personal AWS account (used for the final verification, 17 Dec 2026)

The scripts default to the Sandbox. For a normal account (region = CloudShell region; on the Free plan this is the
project region, here `eu-north-1`):

```
bash deploy/sandbox/iam_personal.sh          # role + instance profile: SSM, CloudWatch agent, project bucket only
INSTANCE_PROFILE=semcache-ec2-profile INSTANCE_TYPE=m7i-flex.large VOLUME_TYPE=gp3 VOLUME_GB=40 \
  bash deploy/sandbox/deploy.sh semcache.zip
bash deploy/sandbox/upload_dataset.sh dataset.zip
bash deploy/sandbox/cloudwatch_personal.sh   # dashboard SemCache + two alarms
```
Stop the instance when not demonstrating (`aws ec2 stop-instances`); start it again with `aws ec2 start-instances`,
wait for Systems Manager, then run `semcache-demo`. Only the EBS volume is billed while it is stopped.
