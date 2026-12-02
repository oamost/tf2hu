"""Tests for run.gpu_queue: file helpers, pid lookup and status shape (the state dir is mocked to tmp_path)."""

import os
import subprocess
import time

import pytest

from run import gpu_queue as gpu


@pytest.fixture
def q(tmp_path, monkeypatch):
    d = tmp_path / "gpu_queue"
    d.mkdir()
    monkeypatch.setattr(gpu, "Q", d)
    return d


# ---------------------------------------------------------------------------
# _read
# ---------------------------------------------------------------------------

def test_read_missing_file_returns_default(tmp_path):
    assert gpu._read(tmp_path / "nope.txt") == ""
    assert gpu._read(tmp_path / "nope.txt", "dflt") == "dflt"


def test_read_strips_content(tmp_path):
    p = tmp_path / "f.txt"
    p.write_text("  hello\n", encoding="utf-8")
    assert gpu._read(p) == "hello"


# ---------------------------------------------------------------------------
# queue_pid / group_pids
# ---------------------------------------------------------------------------

def test_queue_pid_missing_marker_is_none(q):
    assert gpu.queue_pid() is None


def test_queue_pid_rejects_foreign_and_garbage(q):
    (q / "queue.pid").write_text(str(os.getpid()), encoding="utf-8")
    assert gpu.queue_pid() is None            # our own cmdline has no gpu_queue.sh
    (q / "queue.pid").write_text("not-a-pid", encoding="utf-8")
    assert gpu.queue_pid() is None


def test_queue_pid_accepts_the_queue_process(q):
    proc = subprocess.Popen(["bash", "-c", "exec -a gpu_queue.sh sleep 5"])
    try:
        time.sleep(0.3)                       # let bash exec
        (q / "queue.pid").write_text(str(proc.pid), encoding="utf-8")
        assert gpu.queue_pid() == proc.pid
    finally:
        proc.kill()
        proc.wait()


def test_group_pids_contains_self_and_not_other_groups():
    mine = os.getpgrp()
    assert os.getpid() in gpu.group_pids(mine)
    assert os.getpid() not in gpu.group_pids(mine + 1)


# ---------------------------------------------------------------------------
# status()
# ---------------------------------------------------------------------------

def test_status_shape_and_dead_queue(q):
    st = gpu.status()
    for key in ("time", "step", "step_minutes", "running", "pid", "paused", "failed", "finished",
                "done_steps", "health", "message"):
        assert key in st
    assert st["step"] == "" and st["running"] is False and st["pid"] is None
    assert st["paused"] is False and st["failed"] is None and st["finished"] is False
    assert st["done_steps"] == [] and st["step_minutes"] is None
    assert st["health"] == "dead"


def test_status_done_steps_and_step_minutes(q):
    (q / "bulk1.done").write_text("", encoding="utf-8")
    (q / "train.done").write_text("", encoding="utf-8")
    (q / "current").write_text("rvc\n", encoding="utf-8")
    (q / "current.since").write_text(str(int(time.time()) - 120), encoding="utf-8")
    st = gpu.status()
    assert st["done_steps"] == ["bulk1", "train"]
    assert st["step"] == "rvc"
    assert st["step_minutes"] == 2


def test_status_paused_and_pausing(q, monkeypatch):
    (q / "PAUSED").write_text("", encoding="utf-8")
    st = gpu.status()
    assert st["paused"] is True and st["health"] == "paused" and "resume" in st["message"]
    monkeypatch.setattr(gpu, "queue_pid", lambda: 1234)
    st = gpu.status()
    assert st["running"] is True and st["health"] == "pausing"


def test_status_failed_then_finished_wins(q):
    (q / "FAILED").write_text("boom\n", encoding="utf-8")
    st = gpu.status()
    assert st["failed"] == "boom" and st["health"] == "failed" and "boom" in st["message"]
    (q / "ALL_DONE").write_text("", encoding="utf-8")
    st = gpu.status()
    assert st["finished"] is True and st["health"] == "finished"


def test_status_running_ok_and_stalled(q, monkeypatch):
    (q / "current").write_text("rvc\n", encoding="utf-8")
    (q / "current.since").write_text(str(int(time.time())), encoding="utf-8")
    monkeypatch.setattr(gpu, "queue_pid", lambda: 1234)
    monkeypatch.setattr(gpu, "last_activity_min", lambda: 2.0)
    st = gpu.status()
    assert st["health"] == "ok" and "rvc" in st["message"] and st["idle_minutes"] == 2
    monkeypatch.setattr(gpu, "last_activity_min", lambda: 100.0)
    st = gpu.status()
    assert st["health"] == "stalled" and "100" in st["message"]


def test_status_wait_review_is_ok(q, monkeypatch):
    (q / "current").write_text("wait_review\n", encoding="utf-8")
    monkeypatch.setattr(gpu, "queue_pid", lambda: 1234)
    st = gpu.status()
    assert st["step"] == "wait_review" and st["health"] == "ok"
