#!/usr/bin/env bash

# Interactive fzf TUI for LSF Jobs

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/db.py"

# Strip ANSI escape codes from a string
strip_ansi() {
    sed 's/\x1b\[[0-9;]*m//g'
}

# Extract clean job ID from a fzf line.
# Both [-] and [x] are single tokens, so Job ID is always field $2.
extract_job_id() {
    echo "$1" | strip_ansi | awk '{print $2}'
}

# Extract clean stat from a fzf line. Stat is always field $3.
extract_stat() {
    echo "$1" | strip_ansi | awk '{print $3}'
}

# Un-wrap LSF's hard-wrapped output (continuation lines start with spaces).
unwrap_lsf() {
    awk '
        /^[^ ]/ {
            if (NR > 1) printf "\n"
            printf "%s", $0
            next
        }
        {
            sub(/^[[:space:]]+/, " ")
            printf "%s", $0
        }
        END { if (NR > 0) printf "\n" }
    '
}

# Preview: show bjobs -l for active jobs, bhist -l for finished ones.
preview_job() {
    local job_id stat
    job_id=$(extract_job_id "$1")
    stat=$(extract_stat "$1")

    if [ -z "$job_id" ] || [ "$job_id" = "[-]" ] || [ "$job_id" = "[x]" ]; then
        echo "No job selected"
        return
    fi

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
copy_job_id() {
    local job_id
    job_id=$(extract_job_id "$1")
    tmux set-buffer "$job_id"
    tmux display-message "Job ID $job_id copied to tmux buffer"
}

# When called as: popup.sh --copy <line>
if [[ "${1-}" == "--copy" ]]; then
    copy_job_id "$2"
    exit 0
fi

# Toggle dismiss: strip ANSI then pass clean job ID to db.py
toggle_job() {
    local job_id
    job_id=$(extract_job_id "$1")
    python3 "$DB_SCRIPT" toggle "$job_id"
}

# When called as: popup.sh --toggle <line>
if [[ "${1-}" == "--toggle" ]]; then
    toggle_job "$2"
    exit 0
fi

# Main: list jobs and open fzf
"$DB_SCRIPT" list | fzf \
    --ansi \
    --prompt="LSF> " \
    --header="^X:dismiss  ^P:preview  Enter:copy  Esc:close" \
    --layout=reverse \
    --info=inline \
    --border=rounded \
    --margin=1 \
    --padding=1 \
    --preview="$SCRIPT_DIR/popup.sh --preview '{}'" \
    --preview-window="right:60%:wrap" \
    --bind="enter:execute-silent($SCRIPT_DIR/popup.sh --copy '{}')+abort" \
    --bind="ctrl-x:execute-silent($SCRIPT_DIR/popup.sh --toggle '{}')+reload($DB_SCRIPT list)+execute-silent(tmux refresh-client -S)" \
    --bind="ctrl-p:toggle-preview"

