#!/usr/bin/env bash

# Entry point for the tmux-lsf-status plugin

CURRENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_DIR="$CURRENT_DIR/scripts"

# Source helper functions
source "$SCRIPTS_DIR/helpers.sh"

# Default configuration options
LSF_STATUS_KEY=$(get_tmux_option "@lsf-status-key" "Q")

# String to replace in status configuration
LSF_STATUS_WIDGET="#($SCRIPTS_DIR/widget.sh)"

# Function to update status lines (left and right)
update_tmux_option() {
    local option="$1"
    local option_value=$(get_tmux_option "$option" "")
    
    # Check if the string #{lsf_status} is in the option value
    if [[ "$option_value" == *"#{lsf_status}"* ]]; then
        # Replace #{lsf_status} with the widget script call
        local new_option_value="${option_value//\#\{lsf_status\}/$LSF_STATUS_WIDGET}"
        tmux set-option -gq "$option" "$new_option_value"
    fi
}

main() {
    # 1. Update status bars
    update_tmux_option "status-right"
    update_tmux_option "status-left"

    # 2. Bind the popup key
    # We use -n if the key doesn't need prefix, otherwise we just bind it
    tmux bind-key "$LSF_STATUS_KEY" run-shell -b "tmux display-popup -w 80% -h 80% -E '$SCRIPTS_DIR/popup.sh'"

    # 3. Start the daemon in the background
    # Ensure only one instance is running
    pkill -f "$SCRIPTS_DIR/daemon.sh" 2>/dev/null
    nohup "$SCRIPTS_DIR/daemon.sh" >/dev/null 2>&1 &
}

main
