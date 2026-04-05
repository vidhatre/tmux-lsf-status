#!/usr/bin/env bash
# popup.sh — Thin fzf wrapper for tmux-lsf-status
#
# All heavy lifting (DB queries, LSF fetching, caching) is handled by
# lsf_status.py. This script only drives the fzf UI.
#
# fzf extracts field {2} (the Job ID) from the selected line, so the
# dangerous job name string is NEVER passed to the shell.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="python3 $SCRIPT_DIR/lsf_status.py"

# Read configurable preview cache threshold (default: 300s = 5 mins)
CACHE_SEC=$(tmux show-option -gqv "@lsf-status-preview-cache")
[ -z "$CACHE_SEC" ] && CACHE_SEC=300

# Use bat for syntax-highlighted YAML preview if available, else plain cat
if command -v bat >/dev/null 2>&1; then
    PREVIEW_CMD="$PY preview {2} $CACHE_SEC | bat -l yaml --color=always --style=plain"
else
    PREVIEW_CMD="$PY preview {2} $CACHE_SEC"
fi

$PY list | fzf \
    --ansi \
    --query='!^[x]' \
    --prompt="LSF> " \
    --header="^X:dismiss  ^P:preview  Enter:copy  Esc:close" \
    --layout=reverse \
    --info=inline \
    --border=rounded \
    --margin=1 \
    --padding=1 \
    --preview="$PREVIEW_CMD" \
    --preview-window="right:60%:wrap" \
    --bind="enter:execute-silent(tmux set-buffer {2}; tmux display-message \"Copied Job ID {2}\")+abort" \
    --bind="ctrl-x:execute-silent($PY toggle {2})+reload($PY list)+execute-silent(tmux refresh-client -S)" \
    --bind="ctrl-p:toggle-preview"
