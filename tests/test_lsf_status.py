#!/usr/bin/env python3
"""
Tests for scripts/lsf_status.py

Covers:
  - DB init and schema (including dismissed, detail_text, detail_time columns)
  - upsert (idempotent, handles null/empty, handles both field-name cases)
  - summary (excludes dismissed, counts by stat)
  - list ([-] and [x] markers, ANSI dim for dismissed)
  - toggle (flips dismissed, updates widget file)
  - preview caching:
      - terminal states (DONE/EXIT) never re-fetch
      - active states re-fetch when stale
      - active states serve cache when fresh
  - widget file is written by daemon poll
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

# Ensure we can import lsf_status from the scripts directory
SCRIPTS_DIR = Path(__file__).parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import lsf_status


class TestDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["XDG_DATA_HOME"] = self.tmp
        self.db_path = lsf_status.get_db_path()
        self.conn = sqlite3.connect(self.db_path)
        lsf_status.init_db(self.conn)

    def tearDown(self):
        self.conn.close()
        import shutil

        shutil.rmtree(self.tmp)

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------
    def test_schema_has_dismissed_column(self):
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(jobs)")]
        self.assertIn("dismissed", cols)

    def test_schema_has_detail_text_column(self):
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(jobs)")]
        self.assertIn("detail_text", cols)

    def test_schema_has_detail_time_column(self):
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(jobs)")]
        self.assertIn("detail_time", cols)

    def test_init_db_is_idempotent(self):
        # Calling init_db twice should not raise
        lsf_status.init_db(self.conn)

    # ------------------------------------------------------------------
    # Upsert
    # ------------------------------------------------------------------
    def _seed(self, jobs):
        lsf_status.upsert(self.conn, json.dumps(jobs))

    def test_upsert_inserts_jobs(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "RUN",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        row = self.conn.execute("SELECT id, stat FROM jobs WHERE id='1'").fetchone()
        self.assertEqual(row, ("1", "RUN"))

    def test_upsert_updates_existing_job(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "RUN",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        row = self.conn.execute("SELECT stat FROM jobs WHERE id='1'").fetchone()
        self.assertEqual(row[0], "DONE")

    def test_upsert_is_idempotent(self):
        jobs = [
            {
                "JOBID": "1",
                "STAT": "RUN",
                "JOB_NAME": "j",
                "QUEUE": "q",
                "SUBMIT_TIME": "",
                "START_TIME": "",
                "EXEC_HOST": "",
            }
        ]
        self._seed(jobs)
        self._seed(jobs)
        count = self.conn.execute("SELECT count(*) FROM jobs").fetchone()[0]
        self.assertEqual(count, 1)

    def test_upsert_handles_null_json(self):
        lsf_status.upsert(self.conn, "null")  # should not raise

    def test_upsert_handles_empty_array(self):
        lsf_status.upsert(self.conn, "[]")  # should not raise

    def test_upsert_handles_lowercase_field_names(self):
        self._seed(
            [
                {
                    "jobid": "2",
                    "stat": "PEND",
                    "job_name": "j",
                    "queue": "q",
                    "submit_time": "",
                    "start_time": "",
                    "exec_host": "",
                }
            ]
        )
        row = self.conn.execute("SELECT id FROM jobs WHERE id='2'").fetchone()
        self.assertIsNotNone(row)

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    def test_summary_counts_by_stat(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "RUN",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                },
                {
                    "JOBID": "2",
                    "STAT": "PEND",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                },
                {
                    "JOBID": "3",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                },
            ]
        )
        counts = lsf_status.get_summary(self.conn)
        self.assertEqual(counts["RUN"], 1)
        self.assertEqual(counts["PEND"], 1)
        self.assertEqual(counts["DONE"], 1)

    def test_summary_excludes_dismissed_jobs(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        lsf_status.toggle_dismiss(self.conn, "1")
        counts = lsf_status.get_summary(self.conn)
        self.assertEqual(counts.get("DONE", 0), 0)

    # ------------------------------------------------------------------
    # List
    # ------------------------------------------------------------------
    def test_list_uses_dash_marker_for_active(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "RUN",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        lines = lsf_status.get_list(self.conn)
        self.assertTrue(any("[-]" in l and "1" in l for l in lines))

    def test_list_uses_x_marker_for_dismissed(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        lsf_status.toggle_dismiss(self.conn, "1")
        lines = lsf_status.get_list(self.conn)
        self.assertTrue(any("[x]" in l and "1" in l for l in lines))

    def test_list_dismissed_line_contains_ansi_dim(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        lsf_status.toggle_dismiss(self.conn, "1")
        lines = lsf_status.get_list(self.conn)
        dismissed = [l for l in lines if "[x]" in l]
        self.assertTrue(any("\033[2m" in l for l in dismissed))

    # ------------------------------------------------------------------
    # Toggle
    # ------------------------------------------------------------------
    def test_toggle_dismisses_job(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        lsf_status.toggle_dismiss(self.conn, "1")
        row = self.conn.execute("SELECT dismissed FROM jobs WHERE id='1'").fetchone()
        self.assertEqual(row[0], 1)

    def test_toggle_restores_job(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        lsf_status.toggle_dismiss(self.conn, "1")
        lsf_status.toggle_dismiss(self.conn, "1")
        row = self.conn.execute("SELECT dismissed FROM jobs WHERE id='1'").fetchone()
        self.assertEqual(row[0], 0)

    # ------------------------------------------------------------------
    # Preview caching
    # ------------------------------------------------------------------
    def test_preview_fetches_when_no_cache(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        with patch(
            "lsf_status.fetch_lsf_detail", return_value="detail text"
        ) as mock_fetch:
            result = lsf_status.get_preview(self.conn, "1", cache_seconds=300)
            mock_fetch.assert_called_once_with("1")
            self.assertEqual(result, "detail text")

    def test_preview_serves_cache_for_terminal_job(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        # Prime the cache
        self.conn.execute(
            "UPDATE jobs SET detail_text=?, detail_time=CURRENT_TIMESTAMP WHERE id='1'",
            ("cached detail",),
        )
        self.conn.commit()
        with patch("lsf_status.fetch_lsf_detail") as mock_fetch:
            result = lsf_status.get_preview(self.conn, "1", cache_seconds=300)
            mock_fetch.assert_not_called()
            self.assertEqual(result, "cached detail")

    def test_preview_serves_cache_for_fresh_active_job(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "RUN",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        self.conn.execute(
            "UPDATE jobs SET detail_text=?, detail_time=CURRENT_TIMESTAMP WHERE id='1'",
            ("fresh detail",),
        )
        self.conn.commit()
        with patch("lsf_status.fetch_lsf_detail") as mock_fetch:
            result = lsf_status.get_preview(self.conn, "1", cache_seconds=300)
            mock_fetch.assert_not_called()
            self.assertEqual(result, "fresh detail")

    def test_preview_refetches_stale_active_job(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "RUN",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        # Set detail_time to 10 minutes ago (stale)
        self.conn.execute(
            "UPDATE jobs SET detail_text=?, detail_time=datetime('now', '-10 minutes') WHERE id='1'",
            ("stale detail",),
        )
        self.conn.commit()
        with patch(
            "lsf_status.fetch_lsf_detail", return_value="fresh detail"
        ) as mock_fetch:
            result = lsf_status.get_preview(self.conn, "1", cache_seconds=30)
            mock_fetch.assert_called_once_with("1")
            self.assertEqual(result, "fresh detail")

    def test_preview_does_not_refetch_terminal_job_even_if_old(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "EXIT",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        # Set detail_time to 1 day ago — should still serve cache for terminal job
        self.conn.execute(
            "UPDATE jobs SET detail_text=?, detail_time=datetime('now', '-1 day') WHERE id='1'",
            ("old but terminal",),
        )
        self.conn.commit()
        with patch("lsf_status.fetch_lsf_detail") as mock_fetch:
            result = lsf_status.get_preview(self.conn, "1", cache_seconds=30)
            mock_fetch.assert_not_called()
            self.assertEqual(result, "old but terminal")

    # ------------------------------------------------------------------
    # Widget file
    # ------------------------------------------------------------------
    def test_widget_file_is_written_after_poll(self):
        widget_path = lsf_status.get_widget_path()
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "RUN",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                },
                {
                    "JOBID": "2",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                },
            ]
        )
        lsf_status.write_widget_file(self.conn)
        self.assertTrue(widget_path.exists())
        content = widget_path.read_text()
        self.assertGreater(len(content), 0)

    def test_widget_file_excludes_dismissed_jobs(self):
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        lsf_status.toggle_dismiss(self.conn, "1")
        lsf_status.write_widget_file(self.conn)
        content = lsf_status.get_widget_path().read_text()
        # DONE count should be 0 so the DONE icon should not appear
        self.assertNotIn("✔", content)

    def test_widget_file_is_empty_when_no_jobs(self):
        lsf_status.write_widget_file(self.conn)
        content = lsf_status.get_widget_path().read_text()
        self.assertEqual(content.strip(), "")

    # ------------------------------------------------------------------
    # Pruning
    # ------------------------------------------------------------------
    def test_prune_removes_old_dismissed_jobs(self):
        """Jobs dismissed and last seen > prune_days ago must be deleted."""
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        self.conn.execute(
            "UPDATE jobs SET dismissed=1, last_seen=datetime('now', '-8 days') WHERE id='1'"
        )
        self.conn.commit()
        lsf_status.prune_old_jobs(self.conn, prune_days=7)
        row = self.conn.execute("SELECT id FROM jobs WHERE id='1'").fetchone()
        self.assertIsNone(row)

    def test_prune_keeps_recent_dismissed_jobs(self):
        """Jobs dismissed but last seen within prune_days must be kept."""
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        self.conn.execute(
            "UPDATE jobs SET dismissed=1, last_seen=datetime('now', '-1 days') WHERE id='1'"
        )
        self.conn.commit()
        lsf_status.prune_old_jobs(self.conn, prune_days=7)
        row = self.conn.execute("SELECT id FROM jobs WHERE id='1'").fetchone()
        self.assertIsNotNone(row)

    def test_prune_ignores_active_jobs(self):
        """Active (non-dismissed) jobs must never be pruned regardless of age."""
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "RUN",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        self.conn.execute(
            "UPDATE jobs SET dismissed=0, last_seen=datetime('now', '-30 days') WHERE id='1'"
        )
        self.conn.commit()
        lsf_status.prune_old_jobs(self.conn, prune_days=7)
        row = self.conn.execute("SELECT id FROM jobs WHERE id='1'").fetchone()
        self.assertIsNotNone(row)

    def test_prune_disabled_when_prune_days_is_zero(self):
        """Setting prune_days=0 must disable pruning entirely."""
        self._seed(
            [
                {
                    "JOBID": "1",
                    "STAT": "DONE",
                    "JOB_NAME": "j",
                    "QUEUE": "q",
                    "SUBMIT_TIME": "",
                    "START_TIME": "",
                    "EXEC_HOST": "",
                }
            ]
        )
        self.conn.execute(
            "UPDATE jobs SET dismissed=1, last_seen=datetime('now', '-30 days') WHERE id='1'"
        )
        self.conn.commit()
        lsf_status.prune_old_jobs(self.conn, prune_days=0)
        row = self.conn.execute("SELECT id FROM jobs WHERE id='1'").fetchone()
        self.assertIsNotNone(row)


class TestUnwrapLsf(unittest.TestCase):
    """
    Smoke tests for _unwrap_lsf().

    The full behavioral contract (21-space stripping, mid-word joins,
    preserved blocks, residual-space regressions) is covered by the
    golden snapshot test in TestSnapshot. These two tests guard only
    the basic contract so a catastrophic breakage is caught quickly.
    """

    INDENT = " " * 21

    def test_continuation_joined_directly_no_space(self):
        """Core contract: 21-space continuation joins WITHOUT a space."""
        line1 = "Job <7137837>, User <vidhatre>, Project <23012.02.cad.hawit.smoke>, Status <RUN"
        line2 = self.INDENT + ">, Queue <normal>, Job Priority <50>;"
        result = lsf_status._unwrap_lsf(f"{line1}\n{line2}")
        self.assertIn("Status <RUN>", result)
        self.assertNotIn("RUN >", result)

    def test_non_continuation_line_kept_separate(self):
        """A line that does NOT start with 21 spaces is a new top-level line."""
        result = lsf_status._unwrap_lsf("line one\nline two")
        self.assertEqual(len(result.splitlines()), 2)


class TestFormatCommand(unittest.TestCase):
    """
    Tests for lsf_status._format_command(cmd).

    Rules:
      - If the command is short (<=40 chars total), return it as-is on one line.
      - After a semicolon token, always break to a new line with continuation.
      - A token starting with - or -- triggers a break ONLY if the current
        line is already longer than 40 chars.
      - Output is a YAML literal block scalar (indented with 2 spaces).
      - Each continuation line ends with ' \\' and the next line is indented.
      - The result must be valid bash when the YAML indentation is stripped.
    """

    def test_short_command_returned_as_single_line(self):
        result = lsf_status._format_command("echo hello")
        # Should be a single indented line, no continuations
        lines = [l for l in result.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn("echo hello", result)

    def test_semicolon_always_causes_break(self):
        result = lsf_status._format_command("echo a; date; sleep 3m")
        lines = result.splitlines()
        # Each command after ; should be on its own line
        cmds = [l.strip().lstrip("\\ ").strip() for l in lines if l.strip()]
        joined = " ".join(cmds)
        self.assertIn("echo a", joined)
        self.assertIn("date", joined)
        self.assertIn("sleep 3m", joined)
        # Must have more than one non-empty line
        non_empty = [l for l in lines if l.strip()]
        self.assertGreater(len(non_empty), 1)

    def test_long_arg_breaks_when_line_exceeds_40(self):
        # Build a command where the line is already >40 chars before --arg
        # "some_binary_with_a_long_name --first-argument" = 46 chars → next --arg breaks
        cmd = "some_binary_with_a_long_name --first-argument --second-argument"
        result = lsf_status._format_command(cmd)
        lines = result.splitlines()
        non_empty = [l for l in lines if l.strip()]
        self.assertGreater(len(non_empty), 1)

    def test_short_arg_breaks_when_line_exceeds_40(self):
        cmd = "some_binary_with_long_name -a -b -c -d -e -f"
        result = lsf_status._format_command(cmd)
        lines = result.splitlines()
        non_empty = [l for l in lines if l.strip()]
        self.assertGreater(len(non_empty), 1)

    def test_arg_does_not_break_when_line_is_short(self):
        # Short command: -v should NOT trigger a break
        result = lsf_status._format_command("ls -l")
        lines = [l for l in result.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)

    def test_continuation_lines_end_with_backslash(self):
        result = lsf_status._format_command("echo a; date; sleep 3m")
        # All lines except the last non-empty one must end with ' \'
        non_empty = [l for l in result.splitlines() if l.strip()]
        for line in non_empty[:-1]:
            self.assertTrue(
                line.rstrip().endswith("\\"),
                f"Expected line to end with '\\': {line!r}",
            )

    def test_output_is_indented_for_yaml_literal_block(self):
        result = lsf_status._format_command("echo hello")
        for line in result.splitlines():
            if line.strip():
                self.assertTrue(
                    line.startswith("  "),
                    f"Expected 2-space indent: {line!r}",
                )

    def test_semicolon_break_preserves_all_commands(self):
        cmd = "echo host: $(hostname); date; sleep 3m"
        result = lsf_status._format_command(cmd)
        self.assertIn("echo host: $(hostname)", result)
        self.assertIn("date", result)
        self.assertIn("sleep 3m", result)


class TestSnapshot(unittest.TestCase):
    """
    Golden snapshot tests for the end-to-end LSF detail formatting pipeline.

    Each test reads a raw fixture file (tests/fixtures/snapshot_NN_raw.txt)
    that contains the exact bytes of a real bjobs -l / bhist -l output,
    runs it through _format_lsf_detail(), and asserts byte-for-byte equality
    against the corresponding expected file (snapshot_NN_expected.yaml).

    To update a snapshot after an intentional formatting change:
      1. Run the pipeline manually and verify the new output looks correct.
      2. Overwrite the expected file:
           python3 -c "
           import sys; sys.path.insert(0, 'scripts'); import lsf_status
           from pathlib import Path
           raw = Path('tests/fixtures/snapshot_01_raw.txt').read_text()
           Path('tests/fixtures/snapshot_01_expected.yaml').write_text(
               lsf_status._format_lsf_detail(raw))
           "
      3. Commit both the updated expected file and the code change together.
    """

    FIXTURES_DIR = Path(__file__).parent / "fixtures"

    def _run_snapshot(self, name: str) -> None:
        raw_path = self.FIXTURES_DIR / f"{name}_raw.txt"
        expected_path = self.FIXTURES_DIR / f"{name}_expected.yaml"
        raw_text = raw_path.read_text()
        expected_text = expected_path.read_text()
        actual_text = lsf_status._format_lsf_detail(raw_text)
        self.assertMultiLineEqual(
            expected_text,
            actual_text,
            f"Output does not match golden snapshot: {expected_path.name}\n"
            f"To update: overwrite {expected_path.name} with the new output "
            f"after verifying it is correct.",
        )

    def test_snapshot_01_bjobs_done_job(self):
        """
        Full bjobs -l output for a DONE job (job 7152116).
        Covers: multi-wrap header fields, hostname/maxmem mid-word joins,
        command semicolon breaking, event comma breaking, preserved tables.
        """
        self._run_snapshot("snapshot_01")


if __name__ == "__main__":
    unittest.main(verbosity=2)
