#!/usr/bin/env bash

# LSF polling daemon
# Runs in the background, polls bjobs, and updates the SQLite DB

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DB_SCRIPT="$SCRIPT_DIR/db.py"

# Get configurable interval from tmux, default to 180s (3 mins)
INTERVAL=$(tmux show-option -gqv "@lsf-status-interval")
[ -z "$INTERVAL" ] && INTERVAL=180

# Initialize DB if it doesn't exist
"$DB_SCRIPT" init

# Check if we are running in a real LSF environment
HAS_BJOBS=0
if command -v bjobs &>/dev/null; then
    HAS_BJOBS=1
fi

while true; do
    if [ "$HAS_BJOBS" -eq 1 ]; then
        # Try to use -json output (LSF 10.1+)
        # We request specific fields to keep the payload small and consistent
        # Use -a to get recently finished jobs too
        BJOBS_OUT=$(bjobs -a -json -o "jobid stat job_name queue submit_time start_time exec_host" 2>/dev/null)
        
        if [ $? -eq 0 ] && [ -n "$BJOBS_OUT" ]; then
            # Extract the 'RECORDS' array from the JSON output and pipe to upsert
            echo "$BJOBS_OUT" | jq -c '.RECORDS' | "$DB_SCRIPT" upsert
        else
            # Fallback for older LSF versions without -json support
            # This is a bit more brittle as it parses standard output
            # We use awk to convert the fixed-width output into a basic JSON array
            bjobs -a -w 2>/dev/null | awk '
            BEGIN { print "[" }
            NR>1 {
                # Format: JOBID USER STAT QUEUE FROM_HOST EXEC_HOST JOB_NAME SUBMIT_TIME
                # Note: EXEC_HOST might be empty or contain multiple hosts
                jobid = $1; stat = $3; queue = $4;
                
                # Crude extraction of job name (assuming it does not contain spaces for simplicity here)
                # A more robust awk script would be needed for complex names, but we prioritize the JSON path
                name = $7;
                
                if (NR>2) printf ",\n"
                printf "  {\"JOBID\": \"%s\", \"STAT\": \"%s\", \"JOB_NAME\": \"%s\", \"QUEUE\": \"%s\"}", jobid, stat, name, queue
            }
            END { print "\n]" }
            ' | "$DB_SCRIPT" upsert
        fi
    fi
    
    # Sleep until next poll
    sleep "$INTERVAL"
done
