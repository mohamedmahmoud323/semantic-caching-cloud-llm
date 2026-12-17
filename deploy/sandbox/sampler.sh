#!/usr/bin/env bash
# Appends one line of memory and CPU use every 5 seconds. Runs on the instance as root.
F=/var/log/semcache-evidence/samples.csv
[ -f "$F" ] || echo utc,used_mb,avail_mb,swap_used_mb,cpu_busy_pct,iowait_pct,ollama_rss_mb,api_rss_mb > "$F"
while :; do
  read -r busy wa <<<"$(vmstat 1 2 | tail -1 | awk '{print 100-$15-$16, $16}')"
  read -r used avail <<<"$(free -m | awk '/^Mem/{print $3, $7}')"
  swap=$(free -m | awk '/^Swap/{print $3}')
  ollama=$(ps -u ollama -o rss= | awk '{s+=$1}END{print int(s/1024)}')
  api=$(ps -u semcache -o rss=,args= | grep -E 'semcache.cli|run_experiment|decisions.py' | awk '{s+=$1}END{print int(s/1024)}')
  echo "$(date -u +%FT%TZ),$used,$avail,$swap,$busy,$wa,$ollama,$api" >> "$F"
  sleep 4
done
