#!/usr/bin/env bash

# Interactive fzf TUI for LSF Jobs

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/db.py"

# Custom commands for the fzf preview window
# We want to show bjobs if it's running/pending, or bhist if it's done/exited
export FZF_PREVIEW_CMD='
    job_id=$(echo {} | awk "{print \$1}")
    stat=$(echo {} | awk "{print \$2}")
    
    if [[ "$stat" == "RUN" || "$stat" == "PEND" || "$stat" == "SSUSP" || "$stat" == "USUSP" ]]; then
        if command -v bjobs &> /dev/null; then
            bjobs -l "$job_id"
        else
            echo "bjobs command not found (not in LSF environment?)"
        fi
    else
        if command -v bhist &> /dev/null; then
            bhist -l "$job_id"
        else
            echo "bhist command not found (not in LSF environment?)"
        fi
    fi
'

# The action to take when Enter is pressed
# Note: we are inside a tmux popup, so we use tmux set-buffer to copy the ID
export FZF_ENTER_CMD='
    job_id=$(echo {} | awk "{print \$1}")
    tmux set-buffer "$job_id"
    tmux display-message "Copied Job ID $job_id to tmux buffer"
    
    # Optional: Also try to copy to system clipboard if we are in WSL
    if command -v clip.exe &> /dev/null; then
        echo -n "$job_id" | clip.exe
    fi
'

# List all known jobs from the SQLite DB and pipe them to fzf
"$DB_SCRIPT" list | fzf \
    --prompt="LSF Jobs> " \
    --header="Enter: Copy Job ID to buffer | ESC/Ctrl-C: Close" \
    --layout=reverse \
    --info=inline \
    --border=rounded \
    --margin=1 \
    --padding=1 \
    --preview="$FZF_PREVIEW_CMD" \
    --preview-window="right:60%:wrap" \
    --bind="enter:execute-silent($FZF_ENTER_CMD)+abort"

