#!/usr/bin/env bash

# Interactive fzf TUI for LSF Jobs

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/db.py"

# Un-wrap LSF's hard-wrapped output (continuation lines start with spaces).
# This lets fzf's --preview-window=wrap handle line breaks naturally.
unwrap_lsf() {
    awk '
        /^[^ ]/ {
            if (NR > 1) printf "\n"
            printf "%s", $0
            next
        }
        {
            # Continuation line — strip leading whitespace and append
            sub(/^[[:space:]]+/, " ")
            printf "%s", $0
        }
        END { if (NR > 0) printf "\n" }
    '
}

# Preview: show bjobs -l for active jobs, bhist -l for finished ones.
# Job ID is field $2 (field $1 is the [ ]/[x] dismiss marker).
preview_job() {
    local job_id stat
    job_id=$(echo "$1" | awk '{print $2}')
    stat=$(echo "$1"    | awk '{print $3}')

    case "$stat" in
        RUN|PEND|SSUSP|USUSP)
            if command -v bjobs &>/dev/null; then
                bjobs -l "$job_id" | unwrap_lsf
            else
                echo "bjobs not found"
            fi
            ;;
        *)
            if command -v bhist &>/dev/null; then
                bhist -l "$job_id" | unwrap_lsf
            else
                echo "bhist not found"
            fi
            ;;
    esac
}

# When called as: popup.sh --preview <line>
if [[ "${1-}" == "--preview" ]]; then
    preview_job "$2"
    exit 0
fi

# Copy selected job ID to tmux buffer and notify.
# Job ID is field $2 (field $1 is the [ ]/[x] dismiss marker).
copy_job_id() {
    local job_id
    job_id=$(echo "$1" | awk '{print $2}')
    tmux set-buffer "$job_id"
    tmux display-message "Job ID $job_id copied to tmux buffer"
}

# When called as: popup.sh --copy <line>
if [[ "${1-}" == "--copy" ]]; then
    copy_job_id "$2"
    exit 0
fi

# Main: list jobs and open fzf
"$DB_SCRIPT" list | fzf \
    --ansi \
    --prompt="LSF Jobs> " \
    --header="Enter: Copy Job ID | Ctrl-X: Toggle Dismiss | ESC: Close" \
    --layout=reverse \
    --info=inline \
    --border=rounded \
    --margin=1 \
    --padding=1 \
    --preview="$SCRIPT_DIR/popup.sh --preview {}" \
    --preview-window="right:60%:wrap" \
    --bind="enter:execute-silent($SCRIPT_DIR/popup.sh --copy {})+abort" \
    --bind="ctrl-x:execute-silent($DB_SCRIPT toggle {2})+reload($DB_SCRIPT list)+execute-silent(tmux refresh-client -S)"

