#!/usr/bin/env bash
# Starts the interactive command-line demo. Extra arguments are passed on, e.g.  bash run_demo.sh --approach 4 --ask "Why is the sea salty?"
cd "$(dirname "$0")"
PYTHONPATH=src exec .venv/bin/python -m semcache.cli "$@"
