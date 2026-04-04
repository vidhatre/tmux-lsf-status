#!/usr/bin/env bash
# Tests for scripts/popup.sh dispatch functions (--preview, --copy, --toggle)
# Validates that job ID extraction is robust against:
#   - Shell word splitting (simulating fzf's unquoted {} placeholder)
#   - ANSI escape codes (from dismissed job dim formatting)
#   - Quoted full-line arguments (simulating fzf's {q} placeholder)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
POPUP_SCRIPT="$SCRIPT_DIR/../scripts/popup.sh"
DB_SCRIPT="$SCRIPT_DIR/../scripts/db.py"

export XDG_DATA_HOME="$(mktemp -d)"
# Put mock binaries on PATH so popup.sh finds them instead of real bjobs/bhist
MOCK_BIN="$(mktemp -d)"
trap 'rm -rf "$XDG_DATA_HOME" "$MOCK_BIN"' EXIT

# Mock bjobs and bhist: just echo the job ID they received so we can assert it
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

# A normal active job line (as db.py list produces)
ACTIVE_LINE="[ ] 9001       DONE     normal          test_job"

# A dismissed job line with ANSI dim codes (as db.py list produces for dismissed jobs)
ANSI_DIM=$'\033[2m'
ANSI_RESET=$'\033[0m'
DISMISSED_LINE="${ANSI_DIM}[x] 9001       DONE     normal          test_job${ANSI_RESET}"

echo ""
echo "=== popup.sh --preview: word-split (fzf {} bug) ==="
# fzf with {} word-splits the line: popup.sh --preview [ ] 9001 DONE normal test_job
# $2 = "[" — after stripping the marker, the job ID is empty.
# The fix (strip marker + {q}) means this now safely outputs "No job selected"
# rather than passing "]" to bjobs/bhist. This test documents that behaviour.
OUT=$(bash "$POPUP_SCRIPT" --preview "[ ]" 2>&1)
assert_contains "word-split arg is handled safely (no illegal job ID passed to bjobs)" "No job selected" "$OUT"

echo ""
echo "=== popup.sh --preview: quoted full-line (fzf {q} fix) ==="
# fzf with {q} passes the entire line as a single quoted arg
# So $2 = "[ ] 9001 DONE normal test_job" and awk extracts "9001"
OUT=$(bash "$POPUP_SCRIPT" --preview "$ACTIVE_LINE" 2>&1)
assert_contains "quoted full-line passes correct job ID to bhist" "MOCK_BHIST_CALLED_WITH:-l 9001" "$OUT"

echo ""
echo "=== popup.sh --preview: ANSI dismissed line (fzf {q} with dim codes) ==="
OUT=$(bash "$POPUP_SCRIPT" --preview "$DISMISSED_LINE" 2>&1)
assert_contains "ANSI dismissed line passes correct job ID to bhist" "MOCK_BHIST_CALLED_WITH:-l 9001" "$OUT"

echo ""
echo "=== popup.sh --toggle: quoted full-line toggles correct job ==="
BEFORE=$(python3 "$DB_SCRIPT" list | grep "9001")
assert_contains "job starts as not dismissed" "[ ]" "$BEFORE"

bash "$POPUP_SCRIPT" --toggle "$ACTIVE_LINE"
AFTER=$(python3 "$DB_SCRIPT" list | grep "9001")
assert_contains "toggle dismisses job correctly" "[x]" "$AFTER"

bash "$POPUP_SCRIPT" --toggle "$ACTIVE_LINE"
RESTORED=$(python3 "$DB_SCRIPT" list | grep "9001")
assert_contains "toggle restores job correctly" "[ ]" "$RESTORED"

echo ""
echo "=== popup.sh --toggle: ANSI dismissed line toggles correct job ==="
bash "$POPUP_SCRIPT" --toggle "$DISMISSED_LINE"
AFTER_ANSI=$(python3 "$DB_SCRIPT" list | grep "9001")
assert_contains "ANSI line toggle dismisses job correctly" "[x]" "$AFTER_ANSI"

echo ""
echo "================================"
echo "Results: $PASS passed, $FAIL failed"
echo "================================"
[ "$FAIL" -eq 0 ]
