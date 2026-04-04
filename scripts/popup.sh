#!/usr/bin/env bash

# Interactive fzf TUI for LSF Jobs

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/db.py"

# Preview: show bjobs -l for active jobs, bhist -l for finished ones.
# fzf runs this in a plain sh -c context so we use a self-contained script.
preview_job() {
    local job_id stat
    job_id=$(echo "$1" | awk '{print $1}')
    stat=$(echo "$1"    | awk '{print $2}')

    case "$stat" in
        RUN|PEND|SSUSP|USUSP)
            if command -v bjobs &>/dev/null; then
                bjobs -l "$job_id"
            else
                echo "bjobs not found"
            fi
            ;;
        *)
            if command -v bhist &>/dev/null; then
                bhist -l "$job_id"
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

# Copy selected job ID to tmux buffer and notify
copy_job_id() {
    local job_id
    job_id=$(echo "$1" | awk '{print $1}')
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
    --prompt="LSF Jobs> " \
    --header="Enter: Copy Job ID to buffer | ESC: Close" \
    --layout=reverse \
    --info=inline \
    --border=rounded \
    --margin=1 \
    --padding=1 \
    --preview="$SCRIPT_DIR/popup.sh --preview {}" \
    --preview-window="right:60%:wrap" \
    --bind="enter:execute-silent($SCRIPT_DIR/popup.sh --copy {})+abort"

