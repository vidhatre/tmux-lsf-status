# tmux-lsf-status

A persistent LSF job tracking plugin for Tmux, featuring a status bar widget and an interactive `fzf`-driven popup for quick job management.

## Features

- **Persistent Tracking:** Uses a local SQLite database (via Python3) to track job states, surviving LSF's ~15-minute purge window.
- **Status Bar Widget:** Compact, colorful summary of RUN, PEND, and Error states right in your tmux status bar.
- **Interactive Popup:** Press `prefix + Q` (configurable) to open an `fzf` window showing all recent jobs. Press `Enter` on any job to copy its ID to your tmux buffer (and system clipboard).
- **Preview Pane:** Highlights a job in the popup to see full `bjobs -l` or `bhist -l` details instantly.
- **Low Impact:** Polling is completely decoupled from rendering. The daemon polls LSF every 3 minutes (configurable) in the background, ensuring your tmux status bar never hangs or stutters.

## Requirements

- `tmux` (2.1 and above)
- `python3` (built-in SQLite module used for state management)
- `fzf` (for the interactive popup)
- `jq` (optional, but recommended for faster JSON parsing if your LSF supports it)
- LSF environment (`bjobs`, `bhist`)

## Installation

### Via TPM (Tmux Plugin Manager)

1. Add plugin to the list of TPM plugins in `~/.tmux.conf`:
   ```tmux
   set -g @plugin '<username>/tmux-lsf-status'
   ```
2. Hit `prefix + I` to fetch the plugin and source it.
3. Add `#{lsf_status}` to your `status-right` or `status-left` option in `~/.tmux.conf`:
   ```tmux
   set -g status-right '#{lsf_status} %H:%M %d-%b-%y'
   ```

## Configuration

You can customize the plugin by setting the following options in your `~/.tmux.conf`:

```tmux
# Change the default polling interval (in seconds, default: 180)
set -g @lsf-status-interval 180

# Change the default popup keybinding (default: 'Q')
# Use 'prefix + Q' to open the popup
set -g @lsf-status-key 'Q'

# Customize the icons and colors shown in the status bar
set -g @lsf-status-icon-run '▶'
set -g @lsf-status-color-run 'green'

set -g @lsf-status-icon-pend '⏳'
set -g @lsf-status-color-pend 'yellow'

set -g @lsf-status-icon-err '✖'
set -g @lsf-status-color-err 'red'

# Show 'LSF 0' when no jobs are running (default: off)
set -g @lsf-status-show-zero 'off'
```

## How it works

The plugin starts a lightweight background daemon (`scripts/daemon.sh`) that periodically polls LSF using `bjobs`. The parsed results are stored in a local SQLite database (`~/.local/share/tmux-lsf-status/jobs.db`) using a Python wrapper (`scripts/db.py`).

The status bar widget and the popup UI simply query this local database, meaning they are instant and never block your tmux interface waiting on remote LSF queries.
