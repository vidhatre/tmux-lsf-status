# Agent Instructions & Architecture Rules

This file is the authoritative guide for any AI agent (or developer) working
on `tmux-lsf-status`. Read it before making any changes. It documents the
hard-won architectural decisions made during the initial development session
and the traps to avoid.

---

## Core Rules

### Rule 1: Python over Bash for all logic

Bash is strictly limited to two thin wrappers:
- `tmux-lsf-status.tmux` — TPM entry point only (start daemon, wire keybindings)
- `scripts/popup.sh` — `fzf` invocation only (~25 lines)

**All** state management, parsing, subprocess execution, caching, and business
logic MUST live in `scripts/lsf_status.py`.

**Why:** Bash word-splitting, quoting rules, and `eval` caused severe bugs and
a shell injection vulnerability during development. Python's `subprocess.run()`
with a list argument completely bypasses `sh -c` evaluation. Python's
`sqlite3`, `json`, and `datetime` standard library modules are robust and
testable.

**Ask before adding Bash logic:** If you find yourself writing more than 5
lines of Bash outside the two permitted files, stop and ask whether it belongs
in Python instead.

---

### Rule 2: The `{2}` Rule — never pass raw fzf lines to the shell

The `fzf` list output format is:

```
[-] <JOBID>    <STAT>    <QUEUE>    <JOB_NAME>
[x] <JOBID>    <STAT>    <QUEUE>    <JOB_NAME>
```

`JOB_NAME` is user-controlled and **will** contain shell metacharacters
(`$()`, `;`, `'`, `"`, spaces). If you pass the full line to `sh -c`, the
shell will evaluate those characters.

**The rule:** Always use `fzf`'s field extractor `{2}` to pass ONLY the
numeric Job ID to any `--preview` or `--bind` command. Never use `{}`,
`{q}`, or `'{}'`.

```bash
# CORRECT
--preview="python3 lsf_status.py preview {2}"
--bind="ctrl-x:execute-silent(python3 lsf_status.py toggle {2})"

# WRONG — job name will be evaluated by sh -c
--preview="script.sh '{}'"
--preview="script.sh {q}"
```

See `docs/fzf_shell_vulnerabilities.md` for the full post-mortem.

---

### Rule 3: Decoupled tmux status bar performance

**Never** run a database query or Python script directly in `status-right` or
`status-left`. This blocks tmux's rendering loop.

The correct pattern:
1. The daemon writes the final pre-rendered tmux color string to `widget.txt`
   after every poll and after every `toggle` operation.
2. The tmux config reads it with `#(cat /path/to/widget.txt)`.

```tmux
# CORRECT — instant, zero CPU
set -g status-right '#(cat ~/.local/share/tmux-lsf-status/widget.txt) %H:%M'

# WRONG — blocks tmux every status-interval seconds
set -g status-right '#(python3 lsf_status.py widget) %H:%M'
```

---

### Rule 4: Test-Driven Development

All Python logic in `lsf_status.py` must be covered by `unittest` in
`tests/test_lsf_status.py`. The test suite uses `unittest.mock.patch` to
mock `fetch_lsf_detail` and `subprocess` calls — no live LSF environment
is required to run tests.

```bash
make test   # Must pass before every commit
```

**The TDD workflow used in this project:**
1. Write a failing test that proves the bug or specifies the new behaviour.
2. Confirm it fails (`make test`).
3. Implement the fix/feature.
4. Confirm all tests pass (`make test`).
5. Commit.

---

### Rule 5: Ask before implementing complex Bash quoting

If you are about to write a Bash string that involves any of the following,
**stop and ask** whether there is a simpler Python alternative:

- Nested quotes (`"'${var}'"`)
- `eval`
- `sed` for parsing structured data
- `awk` for anything beyond simple column extraction
- Passing user-controlled strings through `sh -c`

The development history of this plugin contains multiple bugs caused by
underestimating Bash quoting complexity.

---

### Rule 6: Keep it simple — avoid pre-optimization

This plugin follows a "make it work, then make it right" philosophy. Do not
add configuration options, caching layers, or abstraction until there is a
concrete need. When in doubt, implement the simplest version first and iterate.

**Example:** The dismiss/hide feature was initially over-engineered with state
files and global settings. The final solution was two lines: a `DELETE` query
in the daemon and a `--query='!^[x]'` flag in `fzf`.

---

## Architecture Overview

```
tmux-lsf-status.tmux        TPM entry point
scripts/
  lsf_status.py             Core engine — all logic lives here
  popup.sh                  Thin fzf wrapper — UI only
tests/
  test_lsf_status.py        Full unittest suite
docs/
  fzf_shell_vulnerabilities.md   Post-mortem on fzf quoting bugs
  lsf_text_wrapping.md           How LSF wraps bjobs -l output
Makefile                    make test
```

## Key Design Decisions

| Decision | Rationale |
|---|---|
| Python stdlib only | No pip dependencies, works on any HPC with Python 3.6+ |
| SQLite for state | Survives LSF's 15-min purge window; fast; no server needed |
| `cat widget.txt` for status bar | Decouples tmux rendering from DB/LSF latency |
| `{2}` field extraction in fzf | Prevents shell injection from job names |
| Terminal state cache forever | `DONE`/`EXIT` jobs never change; no need to re-fetch |
| `!^[x]` default fzf query | Hides dismissed jobs without any state management |
| 7-day auto-prune | Keeps DB bounded; configurable via `@lsf-status-prune-days` |

## Configuration Reference

| Option | Default | Description |
|---|---|---|
| `@lsf-status-interval` | `180` | Daemon poll interval (seconds) |
| `@lsf-status-key` | `Q` | Popup keybinding (`prefix + Q`) |
| `@lsf-status-preview-cache` | `300` | Active job preview cache TTL (seconds) |
| `@lsf-status-prune-days` | `7` | Auto-prune dismissed jobs older than N days (0=off) |
| `@lsf-status-show-zero` | `off` | Show widget when no jobs are active |

## Appendix: When to Read the Docs

| Situation | Read |
|---|---|
| Changing how `fzf` bindings pass data to scripts | `docs/fzf_shell_vulnerabilities.md` |
| Changing how `bjobs -l` / `bhist -l` output is parsed or displayed | `docs/lsf_text_wrapping.md` |
