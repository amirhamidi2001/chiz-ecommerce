#!/usr/bin/env bash
# Request each URL every 100 ms until Ctrl-C, then report. Run it while deploying.
#   scripts/poll-during-deploy.sh https://api.staging.chiz.com/api/health/ready/ https://staging.chiz.com/
(($#)) || { echo "usage: $0 URL..." >&2; exit 2; }
total=0 failed=0
trap 'echo; echo "requests: $total  failed: $failed"; exit $((failed > 0))' INT TERM
while true; do
  for url in "$@"; do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url")
    total=$((total + 1))
    if [[ $code != 200 ]]; then
      failed=$((failed + 1))
      echo "$(date +%T.%3N) $code $url"
    fi
  done
  sleep 0.1
done
