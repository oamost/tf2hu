"""Pipeline v3 autopilot core: stage machine, pilot gate, safe Qwen stop, persistence. No GPU, all actions injected."""
import json

from run import v3_autopilot as A


def _actions(log, **over):
    base = {
        "paused": lambda: False,
        "text_ready": lambda: True,
        "qwen_busy": lambda: False,
        "stop_qwen": lambda: log.append("stop_qwen"),
        "vram_used_mib": lambda: 500,
        "preflight": lambda: [],
        "run_clinic": lambda: {"kept": 3},
        "run_pilot": lambda: {"take_s": 6.0, "oom": 0, "silent_share": 0.02, "lines_ok_share": 0.93},
        "reset": lambda: log.append("reset") or {"deleted": 10},
        "run_chain": lambda: {"ready": ["a"], "failed": [], "stopped": None},
        "verify": lambda: {"ready_batches": 1},
    }
    base.update(over)
    return base


def _drive(ap, n=30):
    for _ in range(n):
        if ap.step() in ("done", "halted"):
            break


def test_full_run_in_order(tmp_path):
    log = []
    vram = {"mib": 23000}
    acts = _actions(log, vram_used_mib=lambda: vram["mib"],
                    stop_qwen=lambda: (log.append("stop_qwen"), vram.update(mib=300)))
    ap = A.Autopilot(tmp_path / "ap.json", acts)
    _drive(ap)
    assert ap.state["stage"] == "done" and log == ["stop_qwen", "reset"]


def test_waits_for_text_and_does_not_touch_qwen(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, text_ready=lambda: False))
    assert [ap.step() for _ in range(3)] == ["waiting"] * 3 and log == [] and ap.state["stage"] == "wait_text"


def test_qwen_is_stopped_only_when_no_subagent_runs(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, qwen_busy=lambda: True))
    ap.state["stage"] = "stop_qwen"
    assert ap.step() == "waiting" and log == []


def test_vram_must_be_free_before_preflight(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, vram_used_mib=lambda: 23000))
    ap.state["stage"] = "stop_qwen"
    assert ap.step() == "waiting" and ap.state["stage"] == "stop_qwen"


def test_failed_pilot_gate_halts_before_the_reset(tmp_path):
    log = []
    bad = lambda: {"take_s": 30.0, "oom": 0, "silent_share": 0.02, "lines_ok_share": 0.93}   # noqa: E731
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, run_pilot=bad))
    _drive(ap)
    assert ap.state.get("halted") and "reset" not in log


def test_preflight_problem_halts(tmp_path):
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], preflight=lambda: ["disk 20 GiB < 60"]))
    _drive(ap)
    assert "disk" in ap.state["halted"]


def test_pause_flag_keeps_the_stage(tmp_path):
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], paused=lambda: True))
    assert ap.step() == "paused" and ap.state["stage"] == "wait_text"


def test_state_survives_restart(tmp_path):
    p = tmp_path / "ap.json"
    log = []
    ap = A.Autopilot(p, _actions(log))
    ap.step(); ap.step()
    again = A.Autopilot(p, _actions(log))
    assert again.state["stage"] == ap.state["stage"] and json.loads(p.read_text())["stage"] == ap.state["stage"]


def test_three_consecutive_errors_halt(tmp_path):
    def boom():
        raise RuntimeError("x")
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], text_ready=boom))
    _drive(ap, 10)
    assert ap.state.get("halted") and "x" in ap.state["halted"]


def test_pilot_gate_thresholds():
    ok = {"take_s": 6.0, "oom": 0, "silent_share": 0.02, "lines_ok_share": 0.93}
    assert A.pilot_ok(ok)[0]
    for key, bad in (("take_s", 12.5), ("oom", 1), ("silent_share", 0.09), ("lines_ok_share", 0.80)):
        assert not A.pilot_ok({**ok, key: bad})[0]


def test_unfreed_gpu_halts_after_ten_stop_attempts(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, vram_used_mib=lambda: 23000, stop_qwen=lambda: log.append("stop")))
    ap.state["stage"] = "stop_qwen"
    _drive(ap, 20)
    assert ap.state.get("halted") and "stop attempts" in ap.state["halted"] and log.count("stop") == A.MAX_STOP_ATTEMPTS


def test_failed_batches_halt_instead_of_finishing(tmp_path):
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], run_chain=lambda: {"ready": ["a"], "failed": ["b"], "stopped": None}))
    ap.state["stage"] = "run"
    ap.step()
    assert "batches failed" in ap.state["halted"] and ap.state["stage"] == "run"


def test_gpu_used_by_a_game_waits_forever_without_halting(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, vram_used_mib=lambda: 5200, qwen_running=lambda: False, stop_qwen=lambda: log.append("stop")))
    ap.state["stage"] = "stop_qwen"
    results = [ap.step() for _ in range(30)]
    assert set(results) == {"waiting"} and not ap.state.get("halted") and log == [] and "game" in ap.state["waiting_for"]
