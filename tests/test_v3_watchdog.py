"""Pipeline v3 watchdog: drives the real bash script against a fake ROOT/MK/V3DIR/PGREP.

No GPU, no real ./v3.sh, no real pipeline state: every path and command the script
touches is redirected through the WATCHDOG_* env overrides, and WATCHDOG_SLEEP_SCALE=0
skips the script's 10 s / 20 s pauses.
"""
import os
import subprocess
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "run" / "v3_watchdog.sh"

# Fake loop detector: exit 0 (alive) when the flag file exists, else exit 1.
FAKE_PGREP = """#!/bin/bash
[ -f "$WATCHDOG_TEST_ALIVE" ] && exit 0
exit 1
"""

# Fake v3.sh: records every invocation's arguments, one call per line.
FAKE_V3 = """#!/bin/bash
echo "$@" >> "$WATCHDOG_TEST_CALLS"
"""


class World:
    def __init__(self, tmp_path, *, armed=True, stop=False, alive=False,
                 fresh=False, old=False, restarts=0):
        self.tmp = tmp_path
        self.root = tmp_path / "root"
        self.mk = tmp_path / "mk"
        self.v3dir = tmp_path / "v3"
        self.alive_flag = tmp_path / "alive.flag"
        self.calls = tmp_path / "calls.log"
        for d in (self.root, self.mk, self.v3dir):
            d.mkdir()
        self._script(self.root / "v3.sh", FAKE_V3)
        self.pgrep = self._script(tmp_path / "pgrep", FAKE_PGREP)
        self.calls.write_text("")
        if armed:
            (self.mk / "ARMED").write_text("")
        if stop:
            (self.mk / "WATCHDOG_STOP").write_text("")
        if alive:
            self.alive_flag.write_text("")
        if fresh:
            (self.v3dir / "chunk_000.wav").write_text("x")
        if old:
            old_file = self.v3dir / "chunk_000.wav"
            old_file.write_text("x")
            two_hours_ago = time.time() - 2 * 3600
            os.utime(old_file, (two_hours_ago, two_hours_ago))
        if restarts:
            now = int(time.time())
            (self.mk / "watchdog_restarts").write_text("".join(f"{now - i}\n" for i in range(restarts)))

    @staticmethod
    def _script(path, body):
        path.write_text(body)
        path.chmod(0o755)
        return path

    def env(self, **extra):
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.tmp),
            "WATCHDOG_MK": str(self.mk),
            "WATCHDOG_V3": str(self.v3dir),
            "WATCHDOG_ROOT": str(self.root),
            "WATCHDOG_PGREP": str(self.pgrep),
            "WATCHDOG_SLEEP_SCALE": "0",
            "WATCHDOG_TEST_ALIVE": str(self.alive_flag),
            "WATCHDOG_TEST_CALLS": str(self.calls),
            "STALL_MIN": "1",
        }
        env.update(extra)
        return env

    def run(self, **extra):
        proc = subprocess.run(["bash", str(SCRIPT)], env=self.env(**extra),
                              capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stderr
        return proc

    def calls_made(self):
        return [line for line in self.calls.read_text().splitlines() if line]

    def log(self):
        log_file = self.mk / "watchdog.log"
        return log_file.read_text() if log_file.exists() else ""


def test_not_armed_does_nothing(tmp_path):
    w = World(tmp_path, armed=False)
    w.run()
    assert w.calls_made() == []
    assert w.log() == ""


def test_watchdog_stop_blocks_even_a_dead_loop(tmp_path):
    w = World(tmp_path, armed=True, stop=True, alive=False)
    w.run()
    assert w.calls_made() == []
    assert w.log() == ""


def test_armed_alive_and_fresh_file_does_nothing(tmp_path):
    w = World(tmp_path, armed=True, alive=True, fresh=True)
    w.run()
    assert w.calls_made() == []
    assert w.log() == ""


def test_dead_loop_gets_one_start(tmp_path):
    w = World(tmp_path, armed=True, alive=False)
    w.run()
    assert w.calls_made() == ["start --stop-qwen"]
    assert "restart: loop dead" in w.log()


def test_stalled_loop_is_paused_then_started(tmp_path):
    w = World(tmp_path, armed=True, alive=True, old=True)  # mtime 2 h ago
    w.run()
    assert w.calls_made() == ["pause", "start --stop-qwen"]
    assert "restart: no file written for 1 min" in w.log()


def test_gives_up_after_more_than_four_restarts_in_three_hours(tmp_path):
    w = World(tmp_path, armed=True, alive=False, restarts=4)  # this would be the 5th
    w.run()
    assert w.calls_made() == []
    assert "GIVING UP" in w.log()
    assert "gave up" in (w.mk / "ALERT").read_text()
    assert (w.mk / "WATCHDOG_STOP").exists()


def test_dry_mode_does_not_touch_the_pipeline(tmp_path):
    w = World(tmp_path, armed=True, alive=False)
    proc = w.run(WATCHDOG_DRY="1")
    assert w.calls_made() == []
    assert "DRY: would restart" in proc.stdout
