#!/usr/bin/env bash
# Tests for scripts/db.py

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/../scripts/db.py"

# Use a temp DB so tests don't pollute the real one
export XDG_DATA_HOME="$(mktemp -d)"
trap 'rm -rf "$XDG_DATA_HOME"' EXIT

PASS=0
FAIL=0

assert_eq() {
    local desc="$1" expected="$2" actual="$3"
    if [ "$expected" = "$actual" ]; then
        echo "  PASS: $desc"
        ((PASS++))
    else
        echo "  FAIL: $desc"
        echo "        expected: $expected"
        echo "        actual:   $actual"
        ((FAIL++))
    fi
}

assert_contains() {
    local desc="$1" needle="$2" haystack="$3"
    if echo "$haystack" | grep -qF "$needle"; then
        echo "  PASS: $desc"
        ((PASS++))
    else
        echo "  FAIL: $desc"
        echo "        expected to contain: $needle"
        echo "        actual: $haystack"
        ((FAIL++))
    fi
}

MOCK_JOBS='[
  {"JOBID":"1001","STAT":"RUN","JOB_NAME":"run_job","QUEUE":"normal","SUBMIT_TIME":"Apr 4 10:00","START_TIME":"Apr 4 10:01","EXEC_HOST":"hpc01"},
  {"JOBID":"1002","STAT":"PEND","JOB_NAME":"pend_job","QUEUE":"long","SUBMIT_TIME":"Apr 4 10:05","START_TIME":"","EXEC_HOST":""},
  {"JOBID":"1003","STAT":"DONE","JOB_NAME":"done_job","QUEUE":"normal","SUBMIT_TIME":"Apr 4 09:00","START_TIME":"Apr 4 09:01","EXEC_HOST":"hpc02"},
  {"JOBID":"1004","STAT":"EXIT","JOB_NAME":"exit_job","QUEUE":"normal","SUBMIT_TIME":"Apr 4 08:00","START_TIME":"Apr 4 08:01","EXEC_HOST":"hpc03"}
]'

echo ""
echo "=== db.py: init ==="
python3 "$DB_SCRIPT" init
assert_eq "init exits cleanly" "0" "$?"

echo ""
echo "=== db.py: upsert ==="
echo "$MOCK_JOBS" | python3 "$DB_SCRIPT" upsert
assert_eq "upsert exits cleanly" "0" "$?"

echo ""
echo "=== db.py: summary ==="
SUMMARY=$(python3 "$DB_SCRIPT" summary)
assert_contains "summary contains RUN=1"  "RUN=1"  "$SUMMARY"
assert_contains "summary contains PEND=1" "PEND=1" "$SUMMARY"
assert_contains "summary contains DONE=1" "DONE=1" "$SUMMARY"
assert_contains "summary contains EXIT=1" "EXIT=1" "$SUMMARY"

echo ""
echo "=== db.py: list ==="
LIST=$(python3 "$DB_SCRIPT" list)
assert_contains "list shows run_job"  "run_job"  "$LIST"
assert_contains "list shows pend_job" "pend_job" "$LIST"
assert_contains "list shows done_job" "done_job" "$LIST"
assert_contains "list shows exit_job" "exit_job" "$LIST"
assert_contains "list shows [ ] marker for active job" "[ ] 1001" "$LIST"

echo ""
echo "=== db.py: toggle dismiss ==="
python3 "$DB_SCRIPT" toggle 1003
assert_eq "toggle exits cleanly" "0" "$?"

LIST_AFTER=$(python3 "$DB_SCRIPT" list)
assert_contains "dismissed job shows [x] marker" "[x]" "$LIST_AFTER"

SUMMARY_AFTER=$(python3 "$DB_SCRIPT" summary)
assert_contains "dismissed DONE job excluded from summary" "DONE=0" "$SUMMARY_AFTER"

echo ""
echo "=== db.py: toggle un-dismiss ==="
python3 "$DB_SCRIPT" toggle 1003
SUMMARY_RESTORED=$(python3 "$DB_SCRIPT" summary)
assert_contains "un-dismissed job restored in summary" "DONE=1" "$SUMMARY_RESTORED"

echo ""
echo "=== db.py: upsert handles null/empty gracefully ==="
echo "null" | python3 "$DB_SCRIPT" upsert
assert_eq "upsert null exits cleanly" "0" "$?"
echo "[]" | python3 "$DB_SCRIPT" upsert
assert_eq "upsert empty array exits cleanly" "0" "$?"

echo ""
echo "=== db.py: upsert is idempotent ==="
echo "$MOCK_JOBS" | python3 "$DB_SCRIPT" upsert
COUNT=$(python3 "$DB_SCRIPT" list | wc -l | tr -d ' ')
assert_eq "upsert twice does not duplicate rows" "4" "$COUNT"

echo ""
echo "================================"
echo "Results: $PASS passed, $FAIL failed"
echo "================================"
[ "$FAIL" -eq 0 ]
