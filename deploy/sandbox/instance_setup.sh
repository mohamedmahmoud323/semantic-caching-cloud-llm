#!/usr/bin/env bash
# Runs once on the instance, as root (from user data). Installs Ollama and the model, then
# the application (command-line demo, no web server) with deploy/setup_ec2.sh.
set -euo pipefail
export HOME=/root
MODEL=${SEMCACHE_SANDBOX_MODEL:-qwen3:4b-instruct}
OLLAMA_VERSION=v0.40.22
step() { echo "== $(date -u +%H:%M:%S) $*"; }

step "packages"
dnf install -y -q python3.13 amazon-cloudwatch-agent zstd unzip tar

# Measured 14 Dec 2026: without swap the kernel OOM-kills qwen3:4b-instruct on a t3.medium
# (llama-server reaches about 3 GB while the application and Granite hold about 0.8 GB of 3.8 GB).
step "swap"
if [ ! -f /swapfile ]; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile
  swapon /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

step "Ollama $OLLAMA_VERSION (checksum verified)"
mkdir -p /tmp/ollama && cd /tmp/ollama
base=https://github.com/ollama/ollama/releases/download/$OLLAMA_VERSION
curl -fsSL -o sha256sum.txt "$base/sha256sum.txt"
asset=$(grep -oE 'ollama-linux-amd64\.(tar\.zst|tgz)' sha256sum.txt | head -1)
curl -fsSL -o "$asset" "$base/$asset"
grep -E "[ /]$asset\$" sha256sum.txt | sha256sum -c -
if [[ $asset == *.zst ]]; then tar --zstd -xf "$asset" -C /usr/local; else tar -xzf "$asset" -C /usr/local; fi
rm -f "$asset"
rm -rf /usr/local/lib/ollama/cuda* /usr/local/lib/ollama/mlx_cuda* # no GPU here
id ollama >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/ollama ollama
cat > /etc/systemd/system/ollama.service <<'EOF'
[Unit]
Description=Ollama (localhost only)
After=network-online.target
[Service]
User=ollama
Environment=OLLAMA_HOST=127.0.0.1:11434
Environment=OLLAMA_KEEP_ALIVE=-1
ExecStart=/usr/local/bin/ollama serve
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now ollama
step "model $MODEL"
curl -s --retry 30 --retry-delay 2 --retry-connrefused http://127.0.0.1:11434/api/version
ollama pull "$MODEL" 2>&1 | tail -3
ollama list

step "application settings"
id semcache >/dev/null 2>&1 || useradd --system --create-home semcache
install -d -m 750 -o root -g semcache /etc/semcache
cat > /etc/semcache/semcache.env <<EOF
PYTHONPATH=/opt/semcache/src
SEMCACHE_LOG_FILE=/var/log/semcache/app.log
HF_HUB_OFFLINE=1
SEMCACHE_LLM_PROVIDER=openai_compatible
SEMCACHE_LLM_MODEL=$MODEL
SEMCACHE_LLM_BASE_URL=http://127.0.0.1:11434/v1
SEMCACHE_LLM_TEMPERATURE=0
SEMCACHE_LLM_MAX_TOKENS=512
SEMCACHE_LLM_TIMEOUT_SECONDS=900
EOF
chown root:semcache /etc/semcache/semcache.env && chmod 640 /etc/semcache/semcache.env

step "application (deploy/setup_ec2.sh)"
cd /opt/semcache
bash deploy/setup_ec2.sh

step "resource sampler (one line every 5 s)"
mkdir -p /var/log/semcache-evidence
install -m 755 deploy/sandbox/sampler.sh /usr/local/bin/sampler.sh
systemd-run --unit=semcache-sampler bash /usr/local/bin/sampler.sh

step "done"
ollama list
echo "demo: semcache-demo   (see deploy/sandbox/README.md)"
