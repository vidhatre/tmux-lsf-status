#!/usr/bin/env bash

# Outputs the compact status string for the tmux status bar

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/db.py"

# Get customizable icons/colors from tmux configuration
ICON_RUN=$(tmux show-option -gqv "@lsf-status-icon-run")
[ -z "$ICON_RUN" ] && ICON_RUN="▶"

COLOR_RUN=$(tmux show-option -gqv "@lsf-status-color-run")
[ -z "$COLOR_RUN" ] && COLOR_RUN="green"

ICON_PEND=$(tmux show-option -gqv "@lsf-status-icon-pend")
[ -z "$ICON_PEND" ] && ICON_PEND="⏳"

COLOR_PEND=$(tmux show-option -gqv "@lsf-status-color-pend")
[ -z "$COLOR_PEND" ] && COLOR_PEND="yellow"

ICON_ERR=$(tmux show-option -gqv "@lsf-status-icon-err")
[ -z "$ICON_ERR" ] && ICON_ERR="✖"

COLOR_ERR=$(tmux show-option -gqv "@lsf-status-color-err")
[ -z "$COLOR_ERR" ] && COLOR_ERR="red"

ICON_DONE=$(tmux show-option -gqv "@lsf-status-icon-done")
[ -z "$ICON_DONE" ] && ICON_DONE="✔"

COLOR_DONE=$(tmux show-option -gqv "@lsf-status-color-done")
[ -z "$COLOR_DONE" ] && COLOR_DONE="cyan"

# Call the DB script to get counts
SUMMARY=$("$DB_SCRIPT" summary 2>/dev/null)

if [ -z "$SUMMARY" ]; then
    echo ""
    exit 0
fi

# Parse KEY=VALUE pairs safely without eval to avoid clobbering shell vars
declare -A COUNTS
for pair in $SUMMARY; do
    key="${pair%%=*}"
    val="${pair#*=}"
    COUNTS["$key"]="$val"
done

CNT_RUN="${COUNTS[RUN]:-0}"
CNT_PEND="${COUNTS[PEND]:-0}"
CNT_DONE="${COUNTS[DONE]:-0}"
CNT_EXIT="${COUNTS[EXIT]:-0}"
CNT_SSUSP="${COUNTS[SSUSP]:-0}"
CNT_USUSP="${COUNTS[USUSP]:-0}"

OUTPUT=""

# Only append non-zero counts
if [ "$CNT_RUN" -gt 0 ]; then
    OUTPUT+="#[fg=$COLOR_RUN]$ICON_RUN $CNT_RUN "
fi

if [ "$CNT_PEND" -gt 0 ]; then
    OUTPUT+="#[fg=$COLOR_PEND]$ICON_PEND $CNT_PEND "
fi

if [ "$CNT_DONE" -gt 0 ]; then
    OUTPUT+="#[fg=$COLOR_DONE]$ICON_DONE $CNT_DONE "
fi

ERR_TOTAL=$((CNT_EXIT + CNT_SSUSP + CNT_USUSP))
if [ "$ERR_TOTAL" -gt 0 ]; then
    OUTPUT+="#[fg=$COLOR_ERR]$ICON_ERR $ERR_TOTAL "
fi

# Default color reset at the end
if [ -n "$OUTPUT" ]; then
    echo "$OUTPUT#[default]"
else
    # Show LSF with zero state if configured (optional)
    SHOW_ZERO=$(tmux show-option -gqv "@lsf-status-show-zero")
    if [ "$SHOW_ZERO" = "on" ]; then
        echo "#[fg=colour240]LSF 0#[default]"
    else
        echo ""
    fi
fi
