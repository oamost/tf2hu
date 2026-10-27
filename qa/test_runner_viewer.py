import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run import runner_viewer


class RunnerViewerTests(unittest.TestCase):
    def test_unreadable_ledger_is_reported_not_rendered_as_a_plan(self):
        with patch.object(runner_viewer, "ROOT", Path("/nonexistent/tf2hu")):
            view = runner_viewer._workflow_plan()
        self.assertIn("Workflow plan unavailable", view)
        self.assertNotIn("FORCED", view)

    def temporary_directory(self):
        return tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")

    def test_detached_run_lifecycle_and_single_active_run(self):
        with self.temporary_directory() as directory:
            base = Path(directory)
            pid_file = base / "runner_pid.json"
            log_path = base / "log.txt"
            command = [sys.executable, "-c", "import time; time.sleep(0.4)"]
            record = runner_viewer.start_detached_run(
                command, pid_file=pid_file, log_path=log_path
            )
            self.assertEqual(record["pid"], runner_viewer.live_run_status(pid_file=pid_file)["pid"])
            self.assertTrue(runner_viewer.live_run_status(pid_file=pid_file)["running"])
            with self.assertRaisesRegex(RuntimeError, str(record["pid"])):
                runner_viewer.start_detached_run(
                    command, pid_file=pid_file, log_path=log_path
                )
            stopped = runner_viewer.stop_detached_run(
                pid_file=pid_file, log_path=log_path
            )
            self.assertEqual(stopped, {"stopped": True, "pid": record["pid"]})
            deadline = time.monotonic() + 3
            while runner_viewer.live_run_status(pid_file=pid_file)["running"] and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(runner_viewer.live_run_status(pid_file=pid_file)["running"])
            self.assertIn("event=start", log_path.read_text(encoding="utf-8"))
            self.assertIn("event=stop", log_path.read_text(encoding="utf-8"))

    def test_viewer_disconnect_does_not_stop_runner(self):
        with self.temporary_directory() as directory:
            base = Path(directory)
            pid_file = base / "runner_pid.json"
            log_path = base / "log.txt"
            record = runner_viewer.start_detached_run(
                [sys.executable, "-c", "import time; time.sleep(0.4)"],
                pid_file=pid_file, log_path=log_path,
            )
            # This tests disconnect isolation, not the time required to fingerprint
            # the real multi-speaker dataset and model store for a plan.
            with patch.object(runner_viewer, "_workflow_plan", return_value="plan"):
                runner_viewer.attach_viewer(
                    pid_file=pid_file, log_path=log_path, is_tty=False,
                    out=_BrokenPipeWriter(),
                )
            self.assertTrue(runner_viewer.live_run_status(pid_file=pid_file)["running"])
            runner_viewer.stop_detached_run(pid_file=pid_file, log_path=log_path)
            deadline = time.monotonic() + 3
            while runner_viewer.live_run_status(pid_file=pid_file)["running"] and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(record["pid"], runner_viewer.live_run_status(pid_file=pid_file)["pid"])

    def test_render_has_tty_panes_and_plain_ansi_free_fallback(self):
        with self.temporary_directory() as directory:
            log_path = Path(directory) / "log.txt"
            log_path.write_text("first line\n\nsecond line\n", encoding="utf-8")
            tty = runner_viewer.render_viewer_frame(
                pid_file=Path(directory) / "missing.json", log_path=log_path, is_tty=True
            )
            plain = runner_viewer.render_viewer_frame(
                pid_file=Path(directory) / "missing.json", log_path=log_path, is_tty=False
            )
            self.assertIn("+", tty)
            self.assertIn("second line", tty)
            self.assertIn("first line", plain)
            self.assertIn("second line", plain)
            self.assertNotIn("\x1b[", plain)

    def test_run_sh_is_executable_valid_and_no_argument_path_succeeds(self):
        script = ROOT / "run/run.sh"
        self.assertTrue(os.access(script, os.X_OK))
        subprocess.run(["bash", "-n", str(script)], check=True, cwd=ROOT)
        env = os.environ.copy()
        env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(ROOT)})
        result = subprocess.run(
            [str(script)], cwd=ROOT, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("preflight: PASS", result.stdout)
        self.assertIn("Runner: IDLE", result.stdout)
        self.assertIn("install_overlay", result.stdout)
        self.assertIn("Log:", result.stdout)


class _BrokenPipeWriter:
    def write(self, _value):
        raise BrokenPipeError

    def flush(self):
        pass


if __name__ == "__main__":
    unittest.main()
