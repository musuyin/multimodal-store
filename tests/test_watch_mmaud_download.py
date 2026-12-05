from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import watch_mmaud_download as watch  # noqa: E402


class DownloadWatchTests(unittest.TestCase):
    def test_backoff_doubles_and_caps_at_fifteen_minutes(self):
        backoff = watch.Backoff()
        with patch.object(watch, "log"):
            self.assertFalse(backoff.ready(0))
            now = 0
            for delay in (15, 30, 60, 120, 240, 480, 900, 900):
                self.assertFalse(backoff.ready(now + delay - 1))
                now += delay
                self.assertTrue(backoff.ready(now))
                backoff.tried(now)

    def test_reading_existing_files_prevents_a_false_stall(self):
        progress = watch.Progress()
        step = watch.MEANINGFUL_IO
        self.assertEqual(progress.observe(42, (0, 0), 0), (False, False))
        self.assertEqual(progress.observe(42, (step, 0), 590), (False, False))
        self.assertEqual(progress.observe(42, (2 * step, 0), 1180), (False, False))
        self.assertEqual(progress.observe(42, (2 * step, 0), 1780), (True, False))
        self.assertEqual(progress.observe(42, (2 * step, 16 * step), 1795), (False, True))

    def test_network_failures_retry_but_access_and_integrity_failures_pause(self):
        self.assertTrue(watch.recoverable_failure({}, {"reason": "SSLError"}))
        self.assertTrue(watch.recoverable_failure({}, {"http_status": 503}))
        self.assertFalse(watch.recoverable_failure({}, {"http_status": 429, "reason": "ConnectionError"}))
        self.assertFalse(watch.recoverable_failure({}, {"http_status": 403}))
        self.assertFalse(watch.recoverable_failure({}, {"reason": "size or SHA-256 mismatch"}))

    def test_stopped_or_completed_task_is_left_alone(self):
        for state, substate in (("inactive", "dead"), ("active", "exited")):
            with self.subTest(state=state, substate=substate), patch.object(
                watch, "service_status", return_value={
                    "ActiveState": state, "SubState": substate, "InvocationID": "one", "MainPID": "0",
                },
            ), patch.object(watch.time, "sleep", side_effect=KeyboardInterrupt), patch.object(
                watch, "check_proxy", Mock(),
            ) as probe, patch.object(watch, "command", Mock()) as command, patch.object(watch, "log"):
                with self.assertRaises(KeyboardInterrupt):
                    watch.watch({}, Path("proxy"), Path("job"))
                probe.assert_not_called()
                command.assert_not_called()

    def test_failed_job_restarts_only_after_a_successful_probe(self):
        status = {"ActiveState": "failed", "SubState": "failed", "InvocationID": "one", "MainPID": "0"}
        events = [{"event": "paused", "reason": "SSLError", "path": "bag"}]
        with patch.object(watch, "service_status", return_value=status), patch.object(
            watch, "invocation_events", return_value=events,
        ), patch.object(watch.time, "monotonic", side_effect=(0, 15, 15, 30, 45, 45)), patch.object(
            watch.time, "sleep", side_effect=(None, None, None, KeyboardInterrupt),
        ), patch.object(watch, "check_proxy", side_effect=("retry", "ready")) as probe, patch.object(
            watch, "command", Mock(),
        ) as command, patch.object(watch, "log"):
            with self.assertRaises(KeyboardInterrupt):
                watch.watch({}, Path("proxy"), Path("job"))
        self.assertEqual(probe.call_count, 2)
        command.assert_called_once_with("systemctl", "--user", "restart", watch.UNIT, timeout=110)


if __name__ == "__main__":
    unittest.main()
