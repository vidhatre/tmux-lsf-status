# LSF Text Wrapping: bjobs -l and bhist -l Output

This document explains how IBM LSF formats the output of `bjobs -l` and
`bhist -l`, and how `tmux-lsf-status` handles it for display in the `fzf`
preview pane.

---

## The Problem: LSF Hard-Wraps at ~80 Characters

LSF's `-l` (long format) output hard-wraps long lines at approximately 80
characters. Continuation lines are indented with leading whitespace. For
example:

```
Job <6462446>, User <vidhatre>, Project <23012.02.cad.hawit.smoke>, License Pro
                     ject <default>, Service Class <core_pd_sc>, Status <PEND>,
                      Queue <normal>, Interactive pseudo-terminal mode, Job Pri
                     ority <50>, Command <echo host: $(hostname); date; sleep 3
                     m>
```

The logical content is a single sentence, but LSF has split it across 5 lines.
When this is displayed in `fzf`'s preview pane (which has its own width-based
wrapping), the result is double-wrapped, broken text that is very hard to read.

---

## The Solution: `_unwrap_lsf()` in Python

The function `_unwrap_lsf(text: str) -> str` in `scripts/lsf_status.py`
reconstructs the logical lines before storing them in SQLite.

**The rule LSF follows:** A continuation line always starts with one or more
spaces. A new logical line always starts at column 0 (no leading whitespace).

```python
def _unwrap_lsf(text: str) -> str:
    lines = text.splitlines()
    result = []
    for line in lines:
        if line and line[0] in (" ", "\t") and result:
            # Continuation line — strip leading whitespace and append
            result[-1] = result[-1] + " " + line.strip()
        else:
            # New logical line
            result.append(line)
    return "\n".join(result)
```

After unwrapping, the example above becomes:

```
Job <6462446>, User <vidhatre>, Project <23012.02.cad.hawit.smoke>, License Project <default>, Service Class <core_pd_sc>, Status <PEND>, Queue <normal>, Interactive pseudo-terminal mode, Job Priority <50>, Command <echo host: $(hostname); date; sleep 3m>
```

`fzf`'s `--preview-window=wrap` then wraps this single long line to the
actual width of the preview pane, producing clean, readable output.

---

## Where This Happens

The unwrapping is applied in `fetch_lsf_detail()` before the text is stored
in the `detail_text` column of the SQLite database:

```python
def fetch_lsf_detail(job_id: str) -> str:
    for cmd in (["bjobs", "-l", job_id], ["bhist", "-l", job_id]):
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            return _unwrap_lsf(result.stdout)   # <-- unwrap before caching
    return f"No LSF detail available for job {job_id}"
```

Because the unwrapped text is cached in SQLite, the unwrapping only happens
once per job (or once per cache TTL for active jobs). Subsequent preview
requests serve the already-unwrapped text directly from the database.

---

## Edge Cases

- **Section headers** (e.g., `PENDING REASONS:`, `SCHEDULING PARAMETERS:`)
  start at column 0 and are treated as new logical lines — correct behaviour.
- **Empty lines** in the output are preserved as-is since they don't start
  with whitespace.
- **`bhist -l`** uses the same wrapping convention as `bjobs -l`, so the
  same unwrapping logic applies to both.
