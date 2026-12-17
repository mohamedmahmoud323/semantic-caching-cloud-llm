#!/usr/bin/env bash
# The live command-line demo, on the server:   semcache-demo   (or: bash deploy/sandbox/demo.sh)
# Arguments are passed on:  semcache-demo --approach 4 --ask "Why is the sea salty?"
# Runs as the service user with the application's environment (model, offline embedding files).
exec sudo -H -u semcache bash -c \
  'set -a; . /etc/semcache/semcache.env; set +a; cd /opt/semcache; exec .venv/bin/python -m semcache.cli "$@"' _ "$@"