#!/usr/bin/env bash

# LSF polling daemon
# Runs in the background, polls bjobs, and updates the SQLite DB

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/db.py"

# Get configurable interval from tmux, default to 180s (3 mins)
INTERVAL=$(tmux show-option -gqv "@lsf-status-interval")
[ -z "$INTERVAL" ] && INTERVAL=180

# Initialize DB
"$DB_SCRIPT" init

poll_once() {
    # Check for bjobs on every poll — LSF env may not be loaded at daemon start
    if ! command -v bjobs &>/dev/null; then
        return
    fi

    # Try -json output first (LSF 10.1+). Capture output and exit code separately
    # to avoid the $? clobbering bug from command substitution.
    local bjobs_out
    bjobs_out=$(bjobs -a -json -o "jobid stat job_name queue submit_time start_time exec_host" 2>/dev/null)
    local bjobs_rc=$?

    if [ $bjobs_rc -eq 0 ] && [ -n "$bjobs_out" ]; then
        # Extract the RECORDS array and pipe to upsert
        echo "$bjobs_out" | jq -c '.RECORDS // []' | "$DB_SCRIPT" upsert
    else
        # Fallback: parse bjobs -w text output into JSON
        # Columns: JOBID USER STAT QUEUE FROM_HOST EXEC_HOST JOB_NAME SUBMIT_TIME...
        bjobs -a -w 2>/dev/null | awk '
        NR==1 { next }  # skip header
        {
            jobid = $1; stat = $3; queue = $4; exec_host = $6; name = $7
            # escape any double quotes in the name
            gsub(/"/, "\\\"", name)
            rows[NR] = sprintf("{\"JOBID\":\"%s\",\"STAT\":\"%s\",\"JOB_NAME\":\"%s\",\"QUEUE\":\"%s\",\"EXEC_HOST\":\"%s\"}", jobid, stat, name, queue, exec_host)
        }
        END {
            printf "["
            for (i=2; i<=NR; i++) {
                if (i>2) printf ","
                printf "%s", rows[i]
            }
            printf "]"
        }
        ' | "$DB_SCRIPT" upsert
    fi
}

while true; do
    poll_once
    sleep "$INTERVAL"
done
