#!/usr/bin/env bash
# tmux-lsf-status.tmux — TPM entry point for tmux-lsf-status plugin

CURRENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_DIR="$CURRENT_DIR/scripts"
PY_SCRIPT="$SCRIPTS_DIR/lsf_status.py"

# Read configurable options
LSF_STATUS_KEY=$(tmux show-option -gqv "@lsf-status-key")
[ -z "$LSF_STATUS_KEY" ] && LSF_STATUS_KEY="Q"

INTERVAL=$(tmux show-option -gqv "@lsf-status-interval")
[ -z "$INTERVAL" ] && INTERVAL=180

# Widget file path (written by the daemon, read by tmux via cat)
WIDGET_FILE=$(python3 "$PY_SCRIPT" --widget-path 2>/dev/null)
[ -z "$WIDGET_FILE" ] && WIDGET_FILE="$HOME/.local/share/tmux-lsf-status/widget.txt"

# Ensure widget file exists so cat doesn't error on first load
touch "$WIDGET_FILE"

# Replace #{lsf_status} in status-right and status-left with a cat of the widget file
_update_tmux_option() {
    local option="$1"
    local value
    value=$(tmux show-option -gqv "$option")
    if [[ "$value" == *"#{lsf_status}"* ]]; then
        local new_value="${value//\#\{lsf_status\}/#(cat $WIDGET_FILE)}"
        tmux set-option -gq "$option" "$new_value"
    fi
}

_update_tmux_option "status-right"
_update_tmux_option "status-left"

# Bind popup key
tmux bind-key "$LSF_STATUS_KEY" display-popup \
    -w 80% -h 80% -E "$SCRIPTS_DIR/popup.sh"

# Bind mouse click on the widget
tmux bind-key -n MouseDown1Status if-shell -F '#{==:#{mouse_status_range},lsf_status}' \
    "display-popup -w 80% -h 80% -E '$SCRIPTS_DIR/popup.sh'"

# Start daemon (kill any existing instance first to pick up config changes)
pkill -f "lsf_status.py daemon" 2>/dev/null
sleep 0.2
nohup python3 "$PY_SCRIPT" daemon "$INTERVAL" \
    >/dev/null 2>&1 &
