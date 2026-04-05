# tmux-lsf-status

A persistent LSF job tracking plugin for Tmux. Provides a compact status bar
widget and an interactive `fzf`-driven popup for quick job inspection and
management.

## Features

- **Persistent Tracking:** Uses a local SQLite database to track job states,
  surviving LSF's ~15-minute purge window.
- **Instant Status Bar:** A background daemon writes a pre-rendered status
  string to a flat file. Tmux reads it with `cat` — zero latency, zero CPU.
- **Smart Preview Caching:** `bjobs -l` / `bhist -l` output is cached in
  SQLite. Terminal jobs (`DONE`/`EXIT`) are cached forever. Active jobs are
  re-fetched after a configurable threshold (default: 5 minutes).
- **Interactive Popup:** Press `prefix + Q` to open an `fzf` window listing
  all known jobs. Press `Enter` to copy a Job ID to your tmux buffer.
- **Dismiss Workflow:** Press `Ctrl-X` on any job to toggle it dismissed.
  Dismissed jobs are hidden from the status bar count and from the popup by
  default (clear the search to reveal them). Old dismissed jobs are
  automatically pruned after a configurable number of days (default: 7).
- **Safe by Design:** `fzf` extracts only the numeric Job ID (`{2}`) before
  passing it to any script. Job names containing shell metacharacters
  (`$()`, `;`, quotes) are never evaluated by the shell.

## Requirements

- `tmux` >= 2.1
- `python3` (standard library only — no pip dependencies)
- `fzf` >= 0.42.0
- LSF environment (`bjobs`, `bhist`)

## Installation

### Via TPM (Tmux Plugin Manager)

1. Add the plugin to your `~/.tmux.conf`:
   ```tmux
   set -g @plugin '<your-github-username>/tmux-lsf-status'
   ```
2. Add `#{lsf_status}` to your status line:
   ```tmux
   set -g status-right '#{lsf_status} %H:%M %d-%b-%y'
   ```
3. Press `prefix + I` to install.

## Configuration

All options are set in `~/.tmux.conf` with `set -g`.

| Option | Default | Description |
|---|---|---|
| `@lsf-status-interval` | `180` | Daemon poll interval in seconds |
| `@lsf-status-key` | `Q` | Key to open the popup (`prefix + Q`) |
| `@lsf-status-preview-cache` | `300` | Seconds before re-fetching active job detail |
| `@lsf-status-prune-days` | `7` | Days before dismissed jobs are deleted (0 = never) |
| `@lsf-status-show-zero` | `off` | Show `LSF 0` when no jobs are active |
| `@lsf-status-icon-run` | `▶` | Icon for running jobs |
| `@lsf-status-color-run` | `green` | Color for running jobs |
| `@lsf-status-icon-pend` | `⏳` | Icon for pending jobs |
| `@lsf-status-color-pend` | `yellow` | Color for pending jobs |
| `@lsf-status-icon-done` | `✔` | Icon for completed jobs |
| `@lsf-status-color-done` | `cyan` | Color for completed jobs |
| `@lsf-status-icon-err` | `✖` | Icon for errored/suspended jobs |
| `@lsf-status-color-err` | `red` | Color for errored/suspended jobs |

## Popup Keybindings

| Key | Action |
|---|---|
| `Enter` | Copy Job ID to tmux buffer |
| `Ctrl-X` | Toggle dismiss (hide from status bar) |
| `Ctrl-P` | Toggle preview pane |
| `Esc` | Close popup |

The popup opens with dismissed jobs hidden by default (`!^[x]` filter).
Clear the search bar with `Backspace` to reveal them.

## Architecture

```
tmux-lsf-status.tmux   TPM entry point — starts daemon, wires #{lsf_status}
scripts/
  lsf_status.py        Core Python engine (DB, polling, caching, widget)
  popup.sh             Thin fzf wrapper (~25 lines)
tests/
  test_lsf_status.py   Python unittest suite (run with: make test)
```

The daemon (`lsf_status.py daemon`) polls `bjobs` every N seconds, updates
the SQLite database at `$XDG_DATA_HOME/tmux-lsf-status/jobs.db`, and writes
the pre-rendered tmux color string to `widget.txt` in the same directory.
Tmux reads `widget.txt` via `#(cat ...)` — the status bar never blocks on
a database query or LSF call.

## Development

```bash
make test   # Run the full test suite
```

See `AGENTS.md` for architectural rules and development guidelines.
