#!/usr/bin/env bash
# Run the fused-stub baseline fossils overnight, then power off.
#
# Usage: ./overnight.sh            (run inside tmux, plugged in, lid open)
#        NO_POWEROFF=1 ./overnight.sh
#
# Ctrl-C aborts without powering off.
set -uo pipefail

FOSSILS=(1-1-baseline-fused-stub-octane 1-2-baseline-fused-stub-speedometer3 1-3-baseline-fused-stub-js3)
VARIANTS=(default-no-hints monomorphic-fused-stubs-no-hints)
ITERATIONS=15
LOG=${LOG:-$HOME/spidermonkey/stitchmonkey/oopsla-2027/artifacts/fossil-overnight-$(date +%F-%H%M).log}
SLEEP_TARGETS=(sleep.target suspend.target hibernate.target hybrid-sleep.target suspend-then-hibernate.target)

if [ "$(cat /sys/class/power_supply/ACAD/online)" != 1 ]; then
  echo "overnight: not on AC power; plug in first" >&2
  exit 1
fi

sudo -v || exit 1
( while true; do sudo -n true; sleep 60; done ) &
keepalive=$!

# --runtime masks live in /run, so they vanish on poweroff/reboot anyway
sudo systemctl mask --runtime "${SLEEP_TARGETS[@]}" >/dev/null

cleanup() {
  kill "$keepalive" 2>/dev/null
  sudo -n systemctl unmask --runtime "${SLEEP_TARGETS[@]}" >/dev/null 2>&1
}
trap cleanup EXIT
trap 'echo "overnight: interrupted, not powering off"; exit 130' INT TERM

run_all() {
  local failed=()
  for f in "${FOSSILS[@]}"; do
    for v in "${VARIANTS[@]}"; do
      echo "=== $(date '+%F %T') START $f $v"
      if fossil bury "$f" --project stitchmonkey --variant "$v" --iterations "$ITERATIONS"; then
        echo "=== $(date '+%F %T') OK    $f $v"
      else
        echo "=== $(date '+%F %T') FAILED $f $v"
        failed+=("$f $v")
      fi
    done
  done
  echo "=== $(date '+%F %T') DONE: $(( ${#FOSSILS[@]} * ${#VARIANTS[@]} - ${#failed[@]} )) ok, ${#failed[@]} failed"
  for x in "${failed[@]}"; do echo "    FAILED $x"; done
}

echo "overnight: logging to $LOG"
# performance profile is held only while the benchmarks run; Speedometer drives
# a real Firefox window, so keep the screen from locking or blanking
powerprofilesctl launch -p performance -r "fossil overnight" -- \
  kde-inhibit --power --screenSaver \
  bash -c "$(declare -p FOSSILS VARIANTS ITERATIONS); $(declare -f run_all); run_all" 2>&1 | tee "$LOG"
sync

if [ -z "${NO_POWEROFF:-}" ]; then
  sudo -n systemctl poweroff
fi
