#!/usr/bin/env bash
# Install on Amazon Linux 2023 (x86_64), as root, after copying the project to /opt/semcache.
# Called by deploy/sandbox/instance_setup.sh. There is no web server: the application is the
# command-line demo (semcache-demo), the experiment runner and the scripts in scripts/.
set -euo pipefail

cd /opt/semcache
dnf install -y python3.13 amazon-cloudwatch-agent
id semcache >/dev/null 2>&1 || useradd --system --create-home semcache
install -d -m 755 -o semcache -g semcache /var/log/semcache
chown -R semcache:semcache /opt/semcache

sudo -u semcache python3.13 -m venv .venv
# CPU-only torch first; the default Linux wheel pulls several GB of CUDA.
sudo -u semcache .venv/bin/pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
sudo -u semcache .venv/bin/pip install -r requirements.txt
sudo -u semcache env PYTHONPATH=src .venv/bin/python scripts/download_model.py

install -d -m 750 -o root -g semcache /etc/semcache
[ -f /etc/semcache/semcache.env ] ||
  install -m 640 -o root -g semcache deploy/semcache.env.example /etc/semcache/semcache.env

# The command-line demo, runnable by any user that may use sudo (for example ssm-user).
install -m 755 deploy/sandbox/demo.sh /usr/local/bin/semcache-demo

/opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl \
  -a fetch-config -m ec2 -s -c file:/opt/semcache/deploy/cloudwatch-agent.json

echo "installed. Demo: semcache-demo   (edit /etc/semcache/semcache.env to change the model)"