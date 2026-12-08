"""Pipeline v3 autopilot core: explicit start only, never waits, halts on every unmet precondition. No GPU, actions injected."""
import json

from run import v3_autopilot as A


def _actions(log, **over):
    base = {
        "armed": lambda: True,
        "text_ready": lambda: True,
        "gpu_busy": lambda: "",
        "preflight": lambda: [],
        "reset": lambda: log.append("reset") or {"deleted": 10},
        "run_chain": lambda: log.append("run") or {"ready": ["a"], "failed": [], "stopped": None},
        "verify": lambda: {"lines": 1},
    }
    base.update(over)
    return base


def _drive(ap, n=30):
    out = []
    for _ in range(n):
        out.append(ap.step())
        if out[-1] in ("done", "halted", "paused"):
            break
    return out


def test_full_run_in_order(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log))
    assert _drive(ap)[-1] == "done" and log == ["reset", "run"] and "pilot" not in A.STAGES


def test_nothing_happens_without_the_explicit_start(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, armed=lambda: False))
    assert ap.step() == "paused" and log == [] and ap.state["stage"] == "check_text"


def test_unready_text_halts_instead_of_waiting(tmp_path):
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], text_ready=lambda: False))
    assert _drive(ap)[-1] == "halted" and "text" in ap.state["halted"]


def test_busy_gpu_halts_before_anything_is_deleted(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, gpu_busy=lambda: "GPU in use: tf_linux64 3991 MiB"))
    assert _drive(ap)[-1] == "halted" and "tf_linux64" in ap.state["halted"] and log == []


def test_busy_gpu_on_continue_halts_the_run_stage(tmp_path):
    log = []
    ap = A.Autopilot(tmp_path / "ap.json", _actions(log, gpu_busy=lambda: "GPU in use: game"))
    ap.state["stage"] = "run"
    assert ap.step() == "halted" and log == []


def test_preflight_problem_halts(tmp_path):
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], preflight=lambda: ["disk 20 GiB < 60"]))
    _drive(ap)
    assert "disk" in ap.state["halted"]


def test_stop_request_during_the_run_pauses(tmp_path):
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], run_chain=lambda: {"ready": [], "failed": [], "stopped": "stop"}))
    ap.state["stage"] = "run"
    assert ap.step() == "paused" and ap.state["stage"] == "run"


def test_systematic_failures_and_failed_batches_halt(tmp_path):
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], run_chain=lambda: {"ready": [], "failed": ["a", "b", "c"], "stopped": "failures"}))
    ap.state["stage"] = "run"
    ap.step()
    assert "systematic" in ap.state["halted"]
    ap = A.Autopilot(tmp_path / "ap2.json", _actions([], run_chain=lambda: {"ready": ["a"], "failed": ["b"], "stopped": None}))
    ap.state["stage"] = "run"
    ap.step()
    assert "batches failed" in ap.state["halted"] and ap.state["stage"] == "run"


def test_state_survives_restart_and_an_old_stage_name_restarts_the_checks(tmp_path):
    p = tmp_path / "ap.json"
    ap = A.Autopilot(p, _actions([]))
    ap.step(); ap.step()
    assert A.Autopilot(p, _actions([])).state["stage"] == json.loads(p.read_text())["stage"] == "preflight"
    p.write_text(json.dumps({"stage": "stop_qwen", "errors": 0}))
    assert A.Autopilot(p, _actions([])).state["stage"] == "check_text"


def test_three_consecutive_errors_halt(tmp_path):
    def boom():
        raise RuntimeError("x")
    ap = A.Autopilot(tmp_path / "ap.json", _actions([], text_ready=boom))
    _drive(ap, 10)
    assert ap.state.get("halted") and "x" in ap.state["halted"]
