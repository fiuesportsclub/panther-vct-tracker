#!/usr/bin/env bash
# Print the live poller's log while waiting for it.
#   wait-for-poller.sh 60   succeed 60 minutes after the poller started; fail if it ended before that
#   wait-for-poller.sh      wait until the poller ends
set -euo pipefail
work=${WORK_DIR:-work}
until_minute=${1:-}

print_log() {
  local seen size
  seen=$(cat "$work/log-seen" 2>/dev/null || echo 0)
  size=$(stat -c %s "$work/live.log" 2>/dev/null || echo 0)
  if [ "$size" -gt "$seen" ]; then
    tail -c "+$((seen + 1))" "$work/live.log" | head -c "$((size - seen))"
    echo "$size" > "$work/log-seen"
  fi
}

while true; do
  print_log
  if [ -f "$work/live.exit" ]; then
    print_log
    [ -z "$until_minute" ]
    exit
  fi
  if [ -n "$until_minute" ] && [ "$(date +%s)" -ge "$(($(cat "$work/started") + until_minute * 60))" ]; then
    exit 0
  fi
  sleep 2
done
