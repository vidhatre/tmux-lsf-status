#!/usr/bin/env bash
# Tests for scripts/widget.sh
# Runs widget.sh with a pre-seeded temp DB and mocked tmux option reads.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/../scripts/db.py"
WIDGET_SCRIPT="$SCRIPT_DIR/../scripts/widget.sh"

export XDG_DATA_HOME="$(mktemp -d)"
trap 'rm -rf "$XDG_DATA_HOME"' EXIT

PASS=0
FAIL=0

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

assert_empty() {
    local desc="$1" actual="$2"
    if [ -z "$actual" ]; then
        echo "  PASS: $desc"
        ((PASS++))
    else
        echo "  FAIL: $desc"
        echo "        expected empty, got: $actual"
        ((FAIL++))
    fi
}

# Mock tmux so widget.sh can run outside a real tmux session
tmux() {
    case "$*" in
        "show-option -gqv @lsf-status-icon-run")   echo "▶" ;;
        "show-option -gqv @lsf-status-color-run")  echo "green" ;;
        "show-option -gqv @lsf-status-icon-pend")  echo "⏳" ;;
        "show-option -gqv @lsf-status-color-pend") echo "yellow" ;;
        "show-option -gqv @lsf-status-icon-done")  echo "✔" ;;
        "show-option -gqv @lsf-status-color-done") echo "cyan" ;;
        "show-option -gqv @lsf-status-icon-err")   echo "✖" ;;
        "show-option -gqv @lsf-status-color-err")  echo "red" ;;
        "show-option -gqv @lsf-status-show-zero")  echo "off" ;;
        *) echo "" ;;
    esac
}
export -f tmux

seed_jobs() {
    echo "$1" | python3 "$DB_SCRIPT" upsert
}

echo ""
echo "=== widget.sh: empty DB outputs nothing ==="
OUT=$(bash "$WIDGET_SCRIPT")
assert_empty "empty DB produces no output" "$OUT"

echo ""
echo "=== widget.sh: RUN jobs appear ==="
seed_jobs '[{"JOBID":"2001","STAT":"RUN","JOB_NAME":"j","QUEUE":"q","SUBMIT_TIME":"","START_TIME":"","EXEC_HOST":""}]'
OUT=$(bash "$WIDGET_SCRIPT")
assert_contains "RUN count shown" "▶ 1" "$OUT"

echo ""
echo "=== widget.sh: PEND jobs appear ==="
seed_jobs '[{"JOBID":"2002","STAT":"PEND","JOB_NAME":"j","QUEUE":"q","SUBMIT_TIME":"","START_TIME":"","EXEC_HOST":""}]'
OUT=$(bash "$WIDGET_SCRIPT")
assert_contains "PEND count shown" "⏳ 1" "$OUT"

echo ""
echo "=== widget.sh: DONE jobs appear ==="
seed_jobs '[{"JOBID":"2003","STAT":"DONE","JOB_NAME":"j","QUEUE":"q","SUBMIT_TIME":"","START_TIME":"","EXEC_HOST":""}]'
OUT=$(bash "$WIDGET_SCRIPT")
assert_contains "DONE count shown" "✔ 1" "$OUT"

echo ""
echo "=== widget.sh: EXIT jobs appear in error count ==="
seed_jobs '[{"JOBID":"2004","STAT":"EXIT","JOB_NAME":"j","QUEUE":"q","SUBMIT_TIME":"","START_TIME":"","EXEC_HOST":""}]'
OUT=$(bash "$WIDGET_SCRIPT")
assert_contains "EXIT count shown" "✖ 1" "$OUT"

echo ""
echo "=== widget.sh: dismissed DONE job excluded ==="
python3 "$DB_SCRIPT" toggle 2003
OUT=$(bash "$WIDGET_SCRIPT")
# DONE count should now be 0 — icon should not appear
if echo "$OUT" | grep -qF "✔"; then
    echo "  FAIL: dismissed DONE job still shown in widget"
    ((FAIL++))
else
    echo "  PASS: dismissed DONE job excluded from widget"
    ((PASS++))
fi

echo ""
echo "================================"
echo "Results: $PASS passed, $FAIL failed"
echo "================================"
[ "$FAIL" -eq 0 ]
