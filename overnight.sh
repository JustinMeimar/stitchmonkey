#!/usr/bin/env bash
# Builds the release and debug shells, buries the score and anatomy fossils,
# then powers off. A failing step is logged and the rest still run.
set -uo pipefail

FIREFOX=~/spidermonkey/firefox
LOG=~/spidermonkey/stitchmonkey/overnight-$(date +%Y%m%d-%H%M%S).log
failed=()

step() {
  echo "=== $(date '+%F %T') $*" | tee -a "$LOG"
  if ! "$@" >>"$LOG" 2>&1; then
    echo "=== $(date '+%F %T') FAILED: $*" | tee -a "$LOG"
    failed+=("$*")
  fi
}

bury() {
  step direnv exec ~/spidermonkey fossil bury "$1" --project stitchmonkey \
    --variant "$2" -n "$3"
}

# Asks for the sudo password up front, before the unattended part, and keeps
# the sudo session alive for the power off at the end.
sudo -v || exit 1
while true; do sudo -n -v; sleep 60; done &
keepalive=$!
trap 'kill $keepalive 2>/dev/null' EXIT
(cd "$FIREFOX" && just bench-lock) || exit 1

cd "$FIREFOX"
step just build shell-release
step just build shell-debug

bury 1-1-baseline-fused-stub-octane default,stitchmonkey 12
bury 1-3-baseline-fused-stub-js3 default,stitchmonkey 5
bury 1-2-baseline-fused-stub-speedometer3 default,stitchmonkey 10

bury 1-5-baseline-fused-stub-octane-anatomy default-perf,stitchmonkey-perf 4
bury 1-4-baseline-fused-stub-sp3-anatomy default-perf,stitchmonkey-perf 4

echo "=== $(date '+%F %T') done, ${#failed[@]} failed" | tee -a "$LOG"
for f in "${failed[@]}"; do
  echo "  $f" | tee -a "$LOG"
done

kill $keepalive 2>/dev/null
sudo -n poweroff
