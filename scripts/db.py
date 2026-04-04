#!/usr/bin/env python3

import sqlite3
import json
import sys
import os
from datetime import datetime


def get_db_path():
    data_dir = os.environ.get(
        "XDG_DATA_HOME", os.path.join(os.environ["HOME"], ".local", "share")
    )
    plugin_dir = os.path.join(data_dir, "tmux-lsf-status")
    os.makedirs(plugin_dir, exist_ok=True)
    return os.path.join(plugin_dir, "jobs.db")


def init_db(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            stat TEXT,
            name TEXT,
            queue TEXT,
            submit_time TEXT,
            start_time TEXT,
            exec_host TEXT,
            last_seen DATETIME DEFAULT CURRENT_TIMESTAMP,
            dismissed INTEGER DEFAULT 0
        )
    """)
    # Gracefully upgrade existing databases that predate the dismissed column
    try:
        conn.execute("ALTER TABLE jobs ADD COLUMN dismissed INTEGER DEFAULT 0")
    except Exception:
        pass  # Column already exists
    conn.commit()


def upsert(conn, job_data):
    # Expects JSON array of dicts from bjobs -json .RECORDS or the awk fallback.
    # Field names are uppercase (JOBID, STAT, JOB_NAME, QUEUE, ...).
    # We guard against None values and missing keys defensively.
    job_data = job_data.strip()
    if not job_data or job_data in ("null", "[]"):
        return
    try:
        jobs = json.loads(job_data)
        if not isinstance(jobs, list):
            print(f"Expected JSON array, got: {type(jobs)}", file=sys.stderr)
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
                INSERT INTO jobs (id, stat, name, queue, submit_time, start_time, exec_host, last_seen)
                VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET
                    stat=excluded.stat,
                    name=excluded.name,
                    queue=excluded.queue,
                    submit_time=excluded.submit_time,
                    start_time=excluded.start_time,
                    exec_host=excluded.exec_host,
                    last_seen=CURRENT_TIMESTAMP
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
    except json.JSONDecodeError as e:
        print(f"Error decoding JSON: {e}", file=sys.stderr)


def summary(conn):
    cursor = conn.cursor()
    cursor.execute("""
        SELECT stat, count(*) FROM jobs
        WHERE last_seen >= datetime('now', '-1 day')
        AND dismissed = 0
        GROUP BY stat
    """)

    # We'll just output a simple key-value format for bash to parse easily
    counts = {
        "RUN": 0,
        "PEND": 0,
        "DONE": 0,
        "EXIT": 0,
        "SSUSP": 0,
        "USUSP": 0,
        "PSUSP": 0,
    }
    for row in cursor.fetchall():
        stat, count = row
        if stat in counts:
            counts[stat] = count
        else:
            counts[stat] = count  # capture unknown states too

    # Output space separated KEY=VALUE for easy eval in bash
    out = []
    for k, v in counts.items():
        out.append(f"{k}={v}")
    print(" ".join(out))


def list_jobs(conn):
    cursor = conn.cursor()
    # Output format suitable for fzf: DISMISSED_MARKER ID STAT QUEUE NAME
    cursor.execute("""
        SELECT id, stat, queue, name, submit_time, exec_host, dismissed
        FROM jobs
        ORDER BY last_seen DESC
        LIMIT 1000
    """)
    ANSI_DIM = "\033[2m"
    ANSI_RESET = "\033[0m"
    for row in cursor.fetchall():
        jobid = str(row[0]).ljust(10)
        stat = str(row[1]).ljust(8)
        queue = str(row[2]).ljust(15)
        name = str(row[3])
        dismissed = row[6]
        marker = "[x]" if dismissed else "[ ]"
        line = f"{marker} {jobid} {stat} {queue} {name}"
        if dismissed:
            print(f"{ANSI_DIM}{line}{ANSI_RESET}")
        else:
            print(line)


def toggle_dismiss(conn, job_id):
    conn.execute("UPDATE jobs SET dismissed = 1 - dismissed WHERE id = ?", (job_id,))
    conn.commit()


def main():
    if len(sys.argv) < 2:
        print("Usage: db.py [init|upsert|summary|list|toggle <jobid>]", file=sys.stderr)
        sys.exit(1)

    cmd = sys.argv[1]
    db_path = get_db_path()

    with sqlite3.connect(db_path) as conn:
        init_db(conn)

        if cmd == "init":
            pass  # DB already initialized above
        elif cmd == "upsert":
            job_data = sys.stdin.read()
            if job_data:
                upsert(conn, job_data)
        elif cmd == "summary":
            summary(conn)
        elif cmd == "list":
            list_jobs(conn)
        elif cmd == "toggle":
            if len(sys.argv) < 3:
                print("Usage: db.py toggle <jobid>", file=sys.stderr)
                sys.exit(1)
            toggle_dismiss(conn, sys.argv[2])
        else:
            print(f"Unknown command: {cmd}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
