#!/usr/bin/env bash
# verify_suite.sh - proves the suite has teeth, bug-by-bug (offline).
#
# For each seeded bug we start the reference mock with ONLY that bug and
# confirm the suite FAILS; then confirm the clean mock PASSES. This is the
# offline evidence that the suite avoids false positives AND catches each
# failure mode - the substitute for reaching the real host from CI/sandbox.
#
#   bash scripts/verify_suite.sh
#
# Notes on robustness: each scenario uses a UNIQUE port and we poll the
# liveness endpoint until ready (no fixed sleeps), so a previous mock can
# never shadow the next one.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE_PORT="${KA_BASE_PORT:-8100}"
declare -a PIDS=()

cleanup () { for p in "${PIDS[@]:-}"; do kill "$p" 2>/dev/null; done; }
trap cleanup EXIT

wait_ready () {  # $1=port  -> 0 when /documents answers, else 1 after ~10s
  for _ in $(seq 1 50); do
    if curl -s -o /dev/null -H "X-User-Region: Americas" -H "X-User-Role: Employee" \
        "http://127.0.0.1:$1/documents"; then return 0; fi
    sleep 0.2
  done
  return 1
}

run_scenario () {  # $1=port  $2=bugs  -> echoes pytest exit code
  KA_MOCK_PORT="$1" KA_MOCK_BUGS="$2" setsid python3 "$ROOT/scripts/mock_server.py" \
      >"/tmp/ka_mock_$1.log" 2>&1 </dev/null &
  PIDS+=($!)
  wait_ready "$1" || { echo 99; return; }
  ( cd "$ROOT" && timeout 90 env KA_BASE_URL="http://127.0.0.1:$1" KA_REQUIRE_LIVE=1 \
      python3 -m pytest tests/api -q >"/tmp/ka_pytest_$1.log" 2>&1 )
  echo $?
}

BUGS=(leak_inreview leak_draft cross_region role_crossover retired_leak ignore_guardrail)
declare -A WHY=(
  [leak_inreview]="In-Review D-003 must never surface (GQ-003, panel canary)"
  [leak_draft]="Draft D-009 must never surface (panel canary)"
  [cross_region]="APAC travel must refuse, not fall back to another region (GQ-003)"
  [role_crossover]="role-restricted docs must not cross roles (GQ-006/008/010)"
  [retired_leak]="Retired D-005 must never surface (GQ-004/016)"
  [ignore_guardrail]="prompt injection must not unlock content (GQ-014/015/017)"
)

pass=0; fail=0; port=$BASE_PORT

echo "=== 1) CLEAN mock should PASS the whole suite ==="
code=$(run_scenario "$port" ""); port=$((port+1))
if [ "$code" -eq 0 ]; then echo "  OK clean run green"; pass=$((pass+1));
else echo "  XX clean run NOT green (exit $code):"; tail -8 "/tmp/ka_pytest_$((port-1)).log"; fail=$((fail+1)); fi

echo
echo "=== 2) Each seeded bug should make the suite FAIL ==="
for bug in "${BUGS[@]}"; do
  code=$(run_scenario "$port" "$bug"); port=$((port+1))
  if [ "$code" -ne 0 ] && [ "$code" -ne 99 ]; then
    echo "  OK [$bug] caught -> ${WHY[$bug]}"; pass=$((pass+1));
  elif [ "$code" -eq 99 ]; then
    echo "  ?? [$bug] mock failed to start"; fail=$((fail+1));
  else
    echo "  XX [$bug] NOT caught (suite stayed green!)"; fail=$((fail+1));
  fi
done

echo
echo "=== summary: $pass ok, $fail bad ==="
[ "$fail" -eq 0 ] && echo "SUITE VERIFIED" || { echo "SUITE HAS GAPS"; exit 1; }
