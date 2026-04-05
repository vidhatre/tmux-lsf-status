# fzf Shell Vulnerabilities: A Post-Mortem

This document explains the shell injection vulnerability we discovered and
fixed during the development of `tmux-lsf-status`. It is required reading
before modifying any `fzf` `--preview` or `--bind` arguments in `popup.sh`.

---

## The Problem: How fzf Executes Commands

When `fzf` runs a `--preview` or `--bind` command, it constructs a shell
command string and passes it to `sh -c`. For example:

```bash
fzf --preview="myscript.sh '{}'"
```

When you highlight a line, `fzf` substitutes `{}` with the content of that
line and executes:

```sh
sh -c "myscript.sh '[-] 6462446 DONE normal my_job_name'"
```

This works perfectly for simple job names. But LSF job names are arbitrary
user-defined strings. In this project, real job names looked like:

```
echo host: $(hostname); date; sleep 3m
```

When `fzf` substitutes this into the command string, `sh -c` receives:

```sh
sh -c "myscript.sh '[-] 6462446 DONE normal echo host: $(hostname); date; sleep 3m'"
```

The shell evaluates `$(hostname)` and executes `date` as a separate command.
This is **arbitrary code execution** triggered by the content of a job name.

---

## The Attempts That Failed

### Attempt 1: Unquoted `{}`

```bash
--preview="myscript.sh {}"
```

`sh -c` word-splits the line. `[ ]` becomes two separate arguments (`[` and
`]`). The script receives `]` as the job ID and LSF returns `]: Illegal job ID`.

### Attempt 2: Quoted `'{}'`

```bash
--preview="myscript.sh '{}'"
```

Works for simple names. Fails when the job name contains a single quote
(e.g., `echo 'hello'`). The single quote inside the name prematurely closes
the outer single quote, breaking the shell command and allowing metacharacter
evaluation.

### Attempt 3: `{q}` (fzf query string)

```bash
--preview="myscript.sh {q}"
```

`{q}` is the **search query string** the user has typed, not the selected
line. When the search box is empty (the default), `{q}` is an empty string.
This caused `No job selected` for every preview attempt.

---

## The Solution: `{2}` Field Extraction

`fzf` supports extracting a specific whitespace-separated field from the
selected line using `{N}` syntax. Field `{2}` extracts the second token.

Our list format is:

```
[-] 6462446    DONE     normal     echo host: $(hostname); date; sleep 3m
 ^  ^^^^^^^
 |  Field 2 = Job ID (safe numeric string)
 Field 1 = marker
```

By using `{2}`, `fzf` extracts ONLY the numeric Job ID before constructing
the shell command. The dangerous job name is never passed to `sh -c`:

```bash
# fzf executes: sh -c "python3 lsf_status.py preview 6462446"
--preview="python3 lsf_status.py preview {2}"
```

The Python script then looks up the full job detail from SQLite using the
safe numeric ID. The job name string never touches the shell.

---

## The Marker Design Requirement

The `{2}` solution only works if the Job ID is **always** the second
whitespace-separated field. This drove the marker design decision:

- `[-]` (active) — single token, Job ID is field 2 ✓
- `[x]` (dismissed) — single token, Job ID is field 2 ✓
- `[ ]` (original active marker) — **two tokens** (`[` and `]`), Job ID
  would be field 3 ✗

The `[ ]` marker was replaced with `[-]` specifically to ensure consistent
field alignment regardless of dismiss state.

---

## Summary

| Approach | Problem |
|---|---|
| `{}` unquoted | Word-splits on spaces in job name |
| `'{}'` single-quoted | Breaks on single quotes in job name |
| `{q}` | Passes search query, not selected line |
| `{2}` field extraction | **Safe** — only passes numeric Job ID |
