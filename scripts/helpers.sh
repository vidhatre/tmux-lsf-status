#!/usr/bin/env bash

# Shared helper functions for tmux-lsf-status

get_tmux_option() {
    local option="$1"
    local default_value="$2"
    local option_value
    option_value=$(tmux show-option -gqv "$option")
    if [ -z "$option_value" ]; then
        echo "$default_value"
    else
        echo "$option_value"
    fi
}

get_db_path() {
    local path="${XDG_DATA_HOME:-$HOME/.local/share}/tmux-lsf-status"
    mkdir -p "$path"
    echo "$path/jobs.db"
}

# SQLite helper to run queries
run_query() {
    local query="$1"
    local db_path
    db_path=$(get_db_path)
    sqlite3 "$db_path" "$query"
}

# Version check for tmux features
tmux_at_least() {
    local version
    version=$(tmux -V | cut -d' ' -f2 | sed 's/[^0-9.]//g')
    [ "$(printf '%s\n' "$1" "$version" | sort -V | head -n1)" = "$1" ]
}

# Notify wrapper using hpc-notify if available
notify() {
    local title="$1"
    local msg="$2"
    if command -v hpc-notify &>/dev/null; then
        hpc-notify "$title" "$msg"
    elif [ -x "$HOME/.local/bin/hpc-notify" ]; then
        "$HOME/.local/bin/hpc-notify" "$title" "$msg"
    fi
}
