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

# Call the DB script to get counts
SUMMARY=$("$DB_SCRIPT" summary 2>/dev/null)

if [ -z "$SUMMARY" ]; then
    # Return empty string if DB isn't initialized or has no data
    echo ""
    exit 0
fi

# We expect a space-separated string of KEY=VALUE pairs from the summary function
eval "$SUMMARY"

OUTPUT=""

# Only append non-zero counts
if [ "${RUN:-0}" -gt 0 ]; then
    OUTPUT+="#[fg=$COLOR_RUN]$ICON_RUN $RUN "
fi

if [ "${PEND:-0}" -gt 0 ]; then
    OUTPUT+="#[fg=$COLOR_PEND]$ICON_PEND $PEND "
fi

if [ "${EXIT:-0}" -gt 0 ] || [ "${SSUSP:-0}" -gt 0 ] || [ "${USUSP:-0}" -gt 0 ]; then
    ERR_TOTAL=$((EXIT + SSUSP + USUSP))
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
