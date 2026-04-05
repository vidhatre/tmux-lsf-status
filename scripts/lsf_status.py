#!/usr/bin/env python3
"""
lsf_status.py — Core engine for tmux-lsf-status plugin.

Subcommands:
  daemon              Poll LSF, update DB, write widget file (runs forever)
  list                Print job list for fzf
  preview <jobid>     Print cached or freshly-fetched bjobs/bhist detail
  toggle  <jobid>     Toggle dismissed state, refresh widget file
  widget              (Re)write the widget file on demand
  init                Initialise the database only

All state is stored in:
  $XDG_DATA_HOME/tmux-lsf-status/jobs.db      (SQLite)
  $XDG_DATA_HOME/tmux-lsf-status/widget.txt   (pre-rendered tmux status string)
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

TERMINAL_STATES = {"DONE", "EXIT"}


def get_data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))
    d = Path(base) / "tmux-lsf-status"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_db_path() -> Path:
    return get_data_dir() / "jobs.db"


def get_widget_path() -> Path:
    return get_data_dir() / "widget.txt"


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id          TEXT PRIMARY KEY,
            stat        TEXT,
            name        TEXT,
            queue       TEXT,
            submit_time TEXT,
            start_time  TEXT,
            exec_host   TEXT,
            last_seen   DATETIME DEFAULT CURRENT_TIMESTAMP,
            dismissed   INTEGER  DEFAULT 0,
            detail_text TEXT,
            detail_time DATETIME
        )
    """)
    # Gracefully upgrade existing databases
    for col, definition in [
        ("dismissed", "INTEGER DEFAULT 0"),
        ("detail_text", "TEXT"),
        ("detail_time", "DATETIME"),
    ]:
        try:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {definition}")
        except sqlite3.OperationalError:
            pass  # Column already exists
    conn.commit()


def upsert(conn: sqlite3.Connection, job_data: str) -> None:
    """Insert or update jobs from a JSON array string."""
    job_data = (job_data or "").strip()
    if not job_data or job_data in ("null", "[]"):
        return
    try:
        jobs = json.loads(job_data)
    except json.JSONDecodeError as e:
        print(f"lsf_status: JSON decode error: {e}", file=sys.stderr)
        return
    if not isinstance(jobs, list):
        return
    cursor = conn.cursor()
    for job in jobs:
        if not isinstance(job, dict):
            continue
        jobid = job.get("JOBID") or job.get("jobid")
        if not jobid:
            continue
        cursor.execute(
            """
            INSERT INTO jobs (id, stat, name, queue, submit_time, start_time,
                              exec_host, last_seen)
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
                stat        = excluded.stat,
                name        = excluded.name,
                queue       = excluded.queue,
                submit_time = excluded.submit_time,
                start_time  = excluded.start_time,
                exec_host   = excluded.exec_host,
                last_seen   = CURRENT_TIMESTAMP
        """,
            (
                str(jobid),
                job.get("STAT") or job.get("stat") or "UNKN",
                job.get("JOB_NAME") or job.get("job_name") or "",
                job.get("QUEUE") or job.get("queue") or "",
                job.get("SUBMIT_TIME") or job.get("submit_time") or "",
                job.get("START_TIME") or job.get("start_time") or "",
                job.get("EXEC_HOST") or job.get("exec_host") or "",
            ),
        )
    conn.commit()


def get_summary(conn: sqlite3.Connection) -> dict:
    """Return counts per stat, excluding dismissed jobs seen in the last day."""
    cursor = conn.execute("""
        SELECT stat, count(*) FROM jobs
        WHERE last_seen >= datetime('now', '-1 day')
          AND dismissed = 0
        GROUP BY stat
    """)
    defaults = {
        "RUN": 0,
        "PEND": 0,
        "DONE": 0,
        "EXIT": 0,
        "SSUSP": 0,
        "USUSP": 0,
        "PSUSP": 0,
    }
    for stat, count in cursor.fetchall():
        defaults[stat] = count
    return defaults


def get_list(conn: sqlite3.Connection) -> list:
    """Return formatted lines suitable for fzf."""
    ANSI_DIM = "\033[2m"
    ANSI_RESET = "\033[0m"
    cursor = conn.execute("""
        SELECT id, stat, queue, name, dismissed
        FROM jobs
        ORDER BY last_seen DESC
        LIMIT 1000
    """)
    lines = []
    for jobid, stat, queue, name, dismissed in cursor.fetchall():
        marker = "[x]" if dismissed else "[-]"
        line = (
            f"{marker} "
            f"{str(jobid).ljust(10)} "
            f"{str(stat).ljust(8)} "
            f"{str(queue).ljust(15)} "
            f"{name}"
        )
        if dismissed:
            line = f"{ANSI_DIM}{line}{ANSI_RESET}"
        lines.append(line)
    return lines


def toggle_dismiss(conn: sqlite3.Connection, job_id: str) -> None:
    """Flip the dismissed flag for a job."""
    conn.execute("UPDATE jobs SET dismissed = 1 - dismissed WHERE id = ?", (job_id,))
    conn.commit()


def prune_old_jobs(conn: sqlite3.Connection, prune_days: int = 7) -> None:
    """
    Delete dismissed jobs not seen within prune_days.
    Setting prune_days=0 disables pruning entirely.
    """
    if prune_days <= 0:
        return
    conn.execute(
        """
        DELETE FROM jobs
        WHERE dismissed = 1
          AND last_seen < datetime('now', ? )
    """,
        (f"-{prune_days} days",),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# LSF fetching & preview caching
# ---------------------------------------------------------------------------


# Blocks whose internal whitespace/newlines must be preserved verbatim
# (they contain tables or pre-formatted text that _unwrap_lsf must not flatten).
_PRESERVE_BLOCKS = {
    "SCHEDULING PARAMETERS:",
    "EXTERNAL MESSAGES:",
    "RESOURCE REQUIREMENT DETAILS:",
}


def _unwrap_lsf_parsed(text: str) -> list:
    """
    Internal version of _unwrap_lsf that returns a mixed list:
      - str  → a normal unwrapped line
      - tuple(str, str) → (header, body) for a preserved verbatim block

    LSF hard-wraps at exactly 78 columns:
      - Previous *physical* line exactly 78 chars: mid-word wrap → join WITHOUT space.
      - Previous *physical* line shorter: logical continuation → join WITH space.

    IMPORTANT: we track the length of the previous *physical* line (before
    any joining), not the length of the accumulated result[-1] string.
    result[-1] grows with every join, so checking len(result[-1]) == 78
    only works for the first continuation and breaks on subsequent ones.

    Blocks in _PRESERVE_BLOCKS keep their internal newlines/indentation
    exactly as-is; the block ends at the first blank line.
    """
    lines = text.splitlines()
    result: list = []
    preserve_header: str | None = None
    preserve_body: list[str] = []
    last_physical_len: int = 0  # length of the previous physical line

    for line in lines:
        stripped = line.strip()

        if stripped in _PRESERVE_BLOCKS:
            preserve_header = stripped
            preserve_body = []
            last_physical_len = len(line)
            continue

        if preserve_header is not None:
            if stripped == "":
                result.append((preserve_header, "\n".join(preserve_body)))
                preserve_header = None
                preserve_body = []
            else:
                preserve_body.append(line)
            last_physical_len = len(line)
            continue

        if line and line[0] in (" ", "\t") and result:
            last = result[-1]
            if isinstance(last, str):
                # Use the physical length of the PREVIOUS line, not the
                # accumulated sentence length.
                if last_physical_len == 78:
                    result[-1] = last + line.strip()
                else:
                    result[-1] = last + " " + line.strip()
            else:
                result.append(line.strip())
            # A continuation line: update last_physical_len to THIS line's
            # length so the NEXT continuation knows what came before it.
            last_physical_len = len(line)
        else:
            result.append(line)
            last_physical_len = len(line)

    if preserve_header is not None:
        result.append((preserve_header, "\n".join(preserve_body)))

    return result


def _unwrap_lsf(text: str) -> str:
    """
    Public str→str wrapper around _unwrap_lsf_parsed.
    Preserved blocks are serialised back as their header + body joined with
    newlines so the string representation is still human-readable.
    """
    parts = []
    for item in _unwrap_lsf_parsed(text):
        if isinstance(item, str):
            parts.append(item)
        else:
            header, body = item
            parts.append(header)
            if body:
                parts.append(body)
    return "\n".join(parts)


# Matches a single "Key <value>" token inside a dense LSF header line.
_FIELD_RE = re.compile(r"([A-Za-z][A-Za-z0-9_ ]*?)\s*<([^>]*)>")

# Day-of-week prefixes that mark timestamped event log lines.
_DOW = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}

# All-caps words that introduce resource/scheduling blocks.
_RESOURCE_RE = re.compile(r"^[A-Z][A-Z0-9 _]+:")

# YAML-unsafe characters that need quoting (simple heuristic)
_YAML_SPECIAL = re.compile(r"[:{}\[\],&*?|<>=!%@`#]")


def _yaml_scalar(value: str) -> str:
    """Return value quoted for YAML if it contains special characters."""
    if _YAML_SPECIAL.search(value) or value.startswith(("'", '"')):
        escaped = value.replace("'", "''")
        return f"'{escaped}'"
    return value


def _format_command(cmd: str) -> str:
    """
    Format a shell command string as a YAML literal block scalar (indented
    2 spaces), breaking long lines at semicolons and at -/-- arguments when
    the current line exceeds 40 characters.

    Rules:
      - After a semicolon-terminated token, always break.
      - Before a -arg or --arg token, break only if current line > 40 chars.
      - Continuation lines end with ' \\'.
      - All lines are indented with 2 spaces (YAML literal block body).
    """
    tokens = cmd.split()
    if not tokens:
        return "  "

    lines: list[str] = []
    current = ""

    for token in tokens:
        if not current:
            current = token
        elif token.startswith("-") and len(current) > 40:
            lines.append(current + " \\")
            current = token
        else:
            current = current + " " + token

        # After a semicolon, always break
        if current.rstrip().endswith(";"):
            lines.append(current + " \\")
            current = ""

    if current:
        lines.append(current)

    return "\n".join("  " + l for l in lines)


def _format_lsf_detail(text: str) -> str:
    """
    Transform raw (already-unwrapped) bjobs -l / bhist -l output into a
    valid YAML string for display in the fzf preview pane with bat -l yaml.

    Structure:
      - Header fields (Key <value> pairs) → top-level YAML key: value.
      - Command field → YAML literal block scalar with smart line-breaking.
      - Timestamped event lines → grouped under Events: list, broken on commas.
      - Resource/metric lines → grouped under Resources: list, broken on semicolons.
      - Preserved tabular blocks → emitted verbatim as YAML literal blocks.
    """
    if not text or not text.strip():
        return text

    header_fields: list[tuple[str, str]] = []
    command_value: str | None = None
    events: list[str] = []
    resources: list[str] = []
    tables: list[tuple[str, str]] = []

    for item in _unwrap_lsf_parsed(text):
        # Preserved verbatim block (tuple)
        if isinstance(item, tuple):
            tables.append(item)
            continue

        stripped = item.strip()
        if not stripped:
            continue

        # Event log lines: start with a day-of-week abbreviation
        first_word = stripped.split()[0].rstrip(":")
        if first_word in _DOW:
            events.append(stripped)
            continue

        # Resource/scheduling block headers (ALL CAPS WORD:)
        if _RESOURCE_RE.match(stripped):
            resources.append(stripped)
            continue

        # Header field lines: extract Key <value> pairs
        fields = _FIELD_RE.findall(stripped)
        if fields:
            for key, value in fields:
                key = key.strip()
                value = value.strip()
                if key.lower() == "command":
                    command_value = value
                else:
                    header_fields.append((key, value))
            continue

        # Anything else: plain resource/info line
        resources.append(stripped)

    # ------------------------------------------------------------------
    # Build YAML output
    # ------------------------------------------------------------------
    out: list[str] = []

    for key, value in header_fields:
        out.append(f"{key}: {_yaml_scalar(value)}")

    if command_value is not None:
        out.append("Command: |")
        out.append(_format_command(command_value))

    if events:
        out.append("")
        out.append("Events:")
        for e in events:
            broken = e.replace(", ", ",\n    ")
            out.append("  - |")
            for line in broken.splitlines():
                out.append(f"    {line}")

    if resources or tables:
        out.append("")
        out.append("Resources:")
        for r in resources:
            broken = r.replace("; ", ";\n    ").replace(";  ", ";\n    ")
            out.append("  - |")
            for line in broken.splitlines():
                out.append(f"    {line}")
        for header, body in tables:
            out.append("  - |")
            out.append(f"    {header}")
            for line in body.splitlines():
                out.append(f"    {line}")

    return "\n".join(out)


def fetch_lsf_detail(job_id: str) -> str:
    """
    Fetch detail from LSF for a given job ID.
    Tries bjobs -l first; falls back to bhist -l.
    Returns the formatted YAML text, or an error message.
    """
    for cmd in (["bjobs", "-l", job_id], ["bhist", "-l", job_id]):
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
            )
            if result.returncode == 0 and result.stdout.strip():
                return _format_lsf_detail(result.stdout)
        except FileNotFoundError:
            continue
    return f"No LSF detail available for job {job_id}"


def get_preview(conn: sqlite3.Connection, job_id: str, cache_seconds: int = 300) -> str:
    """
    Return preview text for a job, using the cache where appropriate.

    Cache policy:
      - Terminal states (DONE, EXIT): serve cache forever, never re-fetch.
      - Active states: serve cache if detail_time is within cache_seconds.
      - No cache: fetch from LSF, store, and return.
    """
    row = conn.execute(
        "SELECT stat, detail_text, detail_time FROM jobs WHERE id = ?", (job_id,)
    ).fetchone()

    if not row:
        return f"Job {job_id} not found in local database."

    stat, detail_text, detail_time = row

    # Terminal jobs: serve cache forever
    if stat in TERMINAL_STATES and detail_text:
        return detail_text

    # Active jobs: serve cache if fresh
    if detail_text and detail_time:
        try:
            cached_at = datetime.fromisoformat(detail_time)
            # SQLite stores UTC without timezone info — treat as UTC
            if cached_at.tzinfo is None:
                cached_at = cached_at.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - cached_at).total_seconds()
            if age < cache_seconds:
                return detail_text
        except ValueError:
            pass  # Malformed timestamp — fall through to re-fetch

    # Fetch fresh data from LSF
    text = fetch_lsf_detail(job_id)
    conn.execute(
        "UPDATE jobs SET detail_text = ?, detail_time = CURRENT_TIMESTAMP WHERE id = ?",
        (text, job_id),
    )
    conn.commit()
    return text


# ---------------------------------------------------------------------------
# Widget file
# ---------------------------------------------------------------------------


def _tmux_option(name: str, default: str) -> str:
    try:
        result = subprocess.run(
            ["tmux", "show-option", "-gqv", name], capture_output=True, text=True
        )
        return result.stdout.strip() or default
    except FileNotFoundError:
        return default


def write_widget_file(conn: sqlite3.Connection) -> None:
    """
    Compute the tmux status string from the DB and write it to widget.txt.
    The daemon calls this after every poll; toggle calls it after every dismiss.
    """
    counts = get_summary(conn)

    icon_run = _tmux_option("@lsf-status-icon-run", "▶")
    color_run = _tmux_option("@lsf-status-color-run", "green")
    icon_pend = _tmux_option("@lsf-status-icon-pend", "⏳")
    color_pend = _tmux_option("@lsf-status-color-pend", "yellow")
    icon_done = _tmux_option("@lsf-status-icon-done", "✔")
    color_done = _tmux_option("@lsf-status-color-done", "cyan")
    icon_err = _tmux_option("@lsf-status-icon-err", "✖")
    color_err = _tmux_option("@lsf-status-color-err", "red")
    show_zero = _tmux_option("@lsf-status-show-zero", "off")

    parts = []
    if counts.get("RUN", 0) > 0:
        parts.append(f"#[fg={color_run}]{icon_run} {counts['RUN']}")
    if counts.get("PEND", 0) > 0:
        parts.append(f"#[fg={color_pend}]{icon_pend} {counts['PEND']}")
    if counts.get("DONE", 0) > 0:
        parts.append(f"#[fg={color_done}]{icon_done} {counts['DONE']}")
    err_total = counts.get("EXIT", 0) + counts.get("SSUSP", 0) + counts.get("USUSP", 0)
    if err_total > 0:
        parts.append(f"#[fg={color_err}]{icon_err} {err_total}")

    if parts:
        content = " ".join(parts)
        output = f"#[range=user|lsf_status]{content}#[norange] #[default]"
    elif show_zero == "on":
        output = "#[range=user|lsf_status]#[fg=colour240]LSF 0#[norange]#[default]"
    else:
        output = ""

    get_widget_path().write_text(output)


# ---------------------------------------------------------------------------
# Daemon
# ---------------------------------------------------------------------------


def _poll_lsf(conn: sqlite3.Connection) -> None:
    """Single poll of bjobs; update DB and widget file."""
    try:
        result = subprocess.run(
            [
                "bjobs",
                "-a",
                "-json",
                "-o",
                "jobid stat job_name queue submit_time start_time exec_host",
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            data = json.loads(result.stdout)
            records = data.get("RECORDS") or []
            upsert(conn, json.dumps(records))
        else:
            # Fallback: plain text bjobs -a -w
            result2 = subprocess.run(
                ["bjobs", "-a", "-w"], capture_output=True, text=True
            )
            if result2.returncode == 0:
                jobs = []
                for line in result2.stdout.splitlines()[1:]:  # skip header
                    parts = line.split()
                    if len(parts) >= 7:
                        jobs.append(
                            {
                                "JOBID": parts[0],
                                "STAT": parts[2],
                                "QUEUE": parts[3],
                                "EXEC_HOST": parts[5],
                                "JOB_NAME": parts[6],
                            }
                        )
                upsert(conn, json.dumps(jobs))
    except FileNotFoundError:
        pass  # bjobs not available — not an LSF environment
    except (json.JSONDecodeError, KeyError):
        pass  # Unexpected output format

    write_widget_file(conn)

    # Prune old dismissed jobs (configurable, default 7 days, 0 = disabled)
    try:
        prune_days = int(_tmux_option("@lsf-status-prune-days", "7"))
    except ValueError:
        prune_days = 7
    prune_old_jobs(conn, prune_days)


def run_daemon(interval: int = 180) -> None:
    db_path = get_db_path()
    with sqlite3.connect(str(db_path)) as conn:
        init_db(conn)
        while True:
            _poll_lsf(conn)
            time.sleep(interval)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> None:
    if len(sys.argv) < 2:
        print(
            "Usage: lsf_status.py <daemon|list|preview|toggle|widget|init>",
            file=sys.stderr,
        )
        sys.exit(1)

    cmd = sys.argv[1]
    db_path = get_db_path()

    if cmd == "daemon":
        interval = int(sys.argv[2]) if len(sys.argv) > 2 else 180
        run_daemon(interval)
        return

    with sqlite3.connect(str(db_path)) as conn:
        init_db(conn)

        if cmd == "init":
            pass

        elif cmd == "list":
            for line in get_list(conn):
                print(line)

        elif cmd == "preview":
            if len(sys.argv) < 3:
                print(
                    "Usage: lsf_status.py preview <jobid> [cache_seconds]",
                    file=sys.stderr,
                )
                sys.exit(1)
            job_id = sys.argv[2]
            cache_secs = int(sys.argv[3]) if len(sys.argv) > 3 else 300
            print(get_preview(conn, job_id, cache_secs))

        elif cmd == "toggle":
            if len(sys.argv) < 3:
                print("Usage: lsf_status.py toggle <jobid>", file=sys.stderr)
                sys.exit(1)
            toggle_dismiss(conn, sys.argv[2])
            write_widget_file(conn)

        elif cmd == "widget":
            write_widget_file(conn)

        elif cmd == "upsert":
            data = sys.stdin.read()
            upsert(conn, data)

        elif cmd == "--widget-path":
            # Used by the tmux entry point to locate the widget file
            print(get_widget_path())
            return

        else:
            print(f"Unknown command: {cmd}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
