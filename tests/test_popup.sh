#!/usr/bin/env bash
# Tests for scripts/popup.sh dispatch functions (--preview, --copy, --toggle)
# Validates that job ID extraction is robust against:
#   - The [-] active marker (field $2 is always the Job ID)
#   - The [x] dismissed marker (field $2 is always the Job ID)
#   - ANSI escape codes (from dismissed job dim formatting)
#   - Shell word splitting (simulating fzf's unquoted {} placeholder)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
POPUP_SCRIPT="$SCRIPT_DIR/../scripts/popup.sh"
DB_SCRIPT="$SCRIPT_DIR/../scripts/db.py"

export XDG_DATA_HOME="$(mktemp -d)"
MOCK_BIN="$(mktemp -d)"
trap 'rm -rf "$XDG_DATA_HOME" "$MOCK_BIN"' EXIT

# Mock bjobs and bhist: echo the args they received so we can assert on them
cat > "$MOCK_BIN/bjobs" << 'EOF'
#!/usr/bin/env bash
echo "MOCK_BJOBS_CALLED_WITH:$*"
EOF
cat > "$MOCK_BIN/bhist" << 'EOF'
#!/usr/bin/env bash
echo "MOCK_BHIST_CALLED_WITH:$*"
EOF
chmod +x "$MOCK_BIN/bjobs" "$MOCK_BIN/bhist"
export PATH="$MOCK_BIN:$PATH"

PASS=0
FAIL=0

assert_eq() {
    local desc="$1" expected="$2" actual="$3"
    if [ "$expected" = "$actual" ]; then
        echo "  PASS: $desc"
        ((PASS++))
    else
        echo "  FAIL: $desc"
        echo "        expected: '$expected'"
        echo "        actual:   '$actual'"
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
        echo "        expected to contain: '$needle'"
        echo "        actual: '$haystack'"
        ((FAIL++))
    fi
}

# Seed a job so toggle has something to work with
echo '[{"JOBID":"9001","STAT":"DONE","JOB_NAME":"test_job","QUEUE":"normal","SUBMIT_TIME":"","START_TIME":"","EXEC_HOST":""}]' \
    | python3 "$DB_SCRIPT" upsert

# Active job line using the NEW [-] marker (as db.py list should produce)
ACTIVE_LINE="[-] 9001       DONE     normal          test_job"

# Dismissed job line with [x] marker and ANSI dim codes
ANSI_DIM=$'\033[2m'
ANSI_RESET=$'\033[0m'
DISMISSED_LINE="${ANSI_DIM}[x] 9001       DONE     normal          test_job${ANSI_RESET}"

echo ""
echo "=== db.py list: uses [-] marker for active jobs ==="
LIST=$(python3 "$DB_SCRIPT" list)
assert_contains "active job uses [-] marker" "[-] 9001" "$LIST"

echo ""
echo "=== popup.sh --preview: [-] active line extracts correct job ID ==="
OUT=$(bash "$POPUP_SCRIPT" --preview "$ACTIVE_LINE" 2>&1)
assert_contains "[-] active line passes correct job ID to bhist" "MOCK_BHIST_CALLED_WITH:-l 9001" "$OUT"

echo ""
echo "=== popup.sh --preview: [x] ANSI dismissed line extracts correct job ID ==="
OUT=$(bash "$POPUP_SCRIPT" --preview "$DISMISSED_LINE" 2>&1)
assert_contains "[x] ANSI dismissed line passes correct job ID to bhist" "MOCK_BHIST_CALLED_WITH:-l 9001" "$OUT"

echo ""
echo "=== popup.sh --preview: word-split safety check ==="
# Even if fzf word-splits, [-] is a single token so $2 would be 9001 — safe.
# We document this improved behaviour vs the old [ ] marker.
OUT=$(bash "$POPUP_SCRIPT" --preview "[-]" 2>&1)
assert_contains "word-split [-] alone is handled safely" "No job selected" "$OUT"

echo ""
echo "=== fzf argument quoting: unquoted args cause word-split bug ==="
# Simulates fzf calling: sh -c "popup.sh --preview [-] 9001 DONE normal test_job"
# (unquoted {}) — shell word-splits the line into separate args.
# $1=--preview $2=[-] $3=9001 ... so extract_job_id sees "[-]" as the full line
# and returns "[-]" from awk '{print $2}' which is empty/wrong.
OUT=$(bash "$POPUP_SCRIPT" --preview [-] 9001 DONE normal test_job 2>&1)
assert_contains "unquoted args: word-split causes No job selected" "No job selected" "$OUT"

echo ""
echo "=== fzf argument quoting: single quoted arg works correctly ==="
# Simulates fzf calling: sh -c "popup.sh --preview '[-] 9001 DONE normal test_job'"
# (quoted '{}') — the entire line is passed as a single argument to $2.
# extract_job_id correctly extracts field $2 = "9001".
OUT=$(bash "$POPUP_SCRIPT" --preview "[-] 9001       DONE     normal          test_job" 2>&1)
assert_contains "quoted single arg: correct job ID passed to bhist" "MOCK_BHIST_CALLED_WITH:-l 9001" "$OUT"

echo ""
echo "=== popup.sh --toggle: [-] active line toggles correct job ==="
BEFORE=$(python3 "$DB_SCRIPT" list | grep "9001")
assert_contains "job starts with [-] marker" "[-]" "$BEFORE"

bash "$POPUP_SCRIPT" --toggle "$ACTIVE_LINE"
AFTER=$(python3 "$DB_SCRIPT" list | grep "9001")
assert_contains "toggle dismisses job (shows [x])" "[x]" "$AFTER"

bash "$POPUP_SCRIPT" --toggle "$ACTIVE_LINE"
RESTORED=$(python3 "$DB_SCRIPT" list | grep "9001")
assert_contains "toggle restores job (shows [-])" "[-]" "$RESTORED"

echo ""
echo "=== popup.sh --toggle: [x] ANSI dismissed line toggles correct job ==="
bash "$POPUP_SCRIPT" --toggle "$DISMISSED_LINE"
AFTER_ANSI=$(python3 "$DB_SCRIPT" list | grep "9001")
assert_contains "ANSI [x] line toggle dismisses job correctly" "[x]" "$AFTER_ANSI"

echo ""
echo "================================"
echo "Results: $PASS passed, $FAIL failed"
echo "================================"
[ "$FAIL" -eq 0 ]
