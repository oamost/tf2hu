import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from run import dub_supervisor as supervisor


class DubSupervisorTests(unittest.TestCase):
    def test_parse_progress_tails_and_ignores_truncated_record(self):
        with tempfile.TemporaryDirectory(dir=supervisor.ROOT / "bin/staging") as folder:
            log = Path(folder) / "synthetic.log"
            content = (
                "[2026-10-26T10:00:00+00:00] [dub] [DUB] [INFO] batch-complete speaker=scout completed=4 offset=0\n"
                "[2026-10-26T10:01:00+00:00] [dub] [DUB] [INFO] batch-failed speaker=spy offset=4 lines=2 error=bad_audio\n"
                "[2026-10-26T10:02:00+00:00] [dub] [DUB] [INFO] batch-split speaker=spy offset=4 lines=2 error=bad_audio\n"
                "[2026-10-26T10:03:00+00:00] [dub] [DUBRUN] [INFO] resume started\n"
                "[2026-10-26T10:04:00+00:00] [dub] [DUB] [INFO] batch-complete speaker=unfinished"
            )
            log.write_text(content, encoding="utf-8")
            result = supervisor.parse_progress(log, tail_bytes=len(content.encode()))
            self.assertEqual(result["completed_lines"], 4)
            self.assertEqual(result["failed_lines"], 2)
            self.assertEqual(result["failed_batches"], [{"speaker": "spy", "offset": 4, "lines": 2, "error": "bad_audio"}])
            self.assertEqual(result["speakers_seen"], ["scout", "spy"])
            self.assertEqual(result["last_event_at"], 1793008980.0)
            limited = supervisor.parse_progress(log, tail_bytes=80)
            self.assertEqual(limited["completed_lines"], 0)

    def test_health_verdicts(self):
        recent = {"last_event_at": 100.0, "last_event_age_s": 2.0, "completed_lines": 4}
        self.assertEqual(supervisor.check_health(progress=recent, process_alive=lambda: True, now=102)["verdict"], "running")
        stale = {**recent, "last_event_age_s": 2000.0}
        self.assertEqual(supervisor.check_health(progress=stale, process_alive=lambda: True, now=2100)["verdict"], "stalled")
        self.assertEqual(supervisor.check_health(progress=recent, process_alive=lambda: False)["verdict"], "dead")
        self.assertEqual(supervisor.check_health(progress={}, process_alive=lambda: None)["verdict"], "unknown")

    def test_remaining_work_is_read_only(self):
        with tempfile.TemporaryDirectory(dir=supervisor.ROOT / "bin/staging") as folder:
            root = Path(folder)
            good, missing = root / "good.wav", root / "missing.wav"
            good.write_bytes(b"audio")
            ledger = root / "ledger.json"
            data = {"scout": {"one": {"output_sha256": "abc"}}}
            ledger.write_text(json.dumps(data), encoding="utf-8")
            before = ledger.read_bytes()
            entries = [
                {"speaker": "scout", "line_id": "one", "output_path": good},
                {"speaker": "scout", "line_id": "two", "output_path": missing},
                {"speaker": "spy", "line_id": "three", "output_path": missing},
            ]
            result = supervisor.remaining_work(entries, ledger)
            self.assertEqual(result["total"], 2)
            self.assertEqual(result["per_speaker"], {"scout": 1, "spy": 1})
            self.assertEqual(ledger.read_bytes(), before)

    def test_lock_excludes_second_holder_and_releases(self):
        with tempfile.TemporaryDirectory(dir=supervisor.ROOT / "bin/staging") as folder:
            path = Path(folder) / "lock"
            first = supervisor.acquire_lock(path)
            try:
                with self.assertRaises(RuntimeError):
                    supervisor.acquire_lock(path)
            finally:
                supervisor.release_lock(first)
            second = supervisor.acquire_lock(path)
            supervisor.release_lock(second)

    def test_resume_command_targets_pending_speakers(self):
        cmd = supervisor.resume_command(batch_size=50, speakers=["scout", "spy"])
        self.assertEqual(Path(cmd[0]), (supervisor.ROOT / "thirdparty/venv/bin/python").absolute())
        self.assertIn("--allow-shared-gpu", cmd)
        self.assertEqual(cmd[cmd.index("--speakers") + 1:], ["scout", "spy"])

    def test_dry_run_never_launches(self):
        with mock.patch.object(supervisor, "check_health", return_value={"verdict": "running", "should_resume": False}), \
             mock.patch.object(supervisor, "_launch", side_effect=AssertionError("launched")) as launch, \
             mock.patch.object(supervisor.time, "sleep"):
            result = supervisor.supervise(execute=False, iterations=2, poll_seconds=0)
        self.assertEqual(result["iterations"], 2)
        launch.assert_not_called()

    def test_execute_refuses_running_process(self):
        with mock.patch.object(supervisor, "check_health", return_value={"verdict": "running", "should_resume": False}), \
             mock.patch.object(supervisor, "_launch") as launch:
            result = supervisor.supervise(execute=True, iterations=1, poll_seconds=0)
        launch.assert_not_called()
        self.assertFalse(result["launched"])


if __name__ == "__main__":
    unittest.main()
