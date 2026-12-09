"""Tests for pipeline.rvc_convert process setup (no GPU, no RVC).

The RVC CLI enables its per-input-shape CUDA Graph cache by default
(``configs/config.py`` calls ``configure_cuda_graph``, which probes and sets
``RVC_CUDA_GRAPH=1``).  Every captured graph keeps its own private memory pool
alive, so a multi-clip ``--jobs`` call grows to ~19 GiB of private pools and
OOMs on 40 s lines.  The pipeline therefore forces eager execution; these tests
pin that contract down without touching a GPU.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pipeline import rvc_batch, rvc_convert  # noqa: E402


def test_build_rvc_env_disables_the_cuda_graph_cache():
    env = rvc_convert.build_rvc_env(base_env={})
    assert env["RVC_CUDA_GRAPH"] == "0"


def test_build_rvc_env_forces_eager_over_an_inherited_opt_in():
    base = {"RVC_CUDA_GRAPH": "1", "KEEP_ME": "yes"}
    env = rvc_convert.build_rvc_env(base_env=base)
    assert env["RVC_CUDA_GRAPH"] == "0"
    assert env["KEEP_ME"] == "yes"
    assert base["RVC_CUDA_GRAPH"] == "1", "the caller's env must not be mutated"


def test_build_rvc_env_keeps_the_existing_process_settings(tmp_path):
    env = rvc_convert.build_rvc_env(tmp_dir=tmp_path, base_env={"PYTHONPATH": "/x"})
    assert env["TMPDIR"] == str(tmp_path.resolve())
    assert env["HF_HOME"].endswith("hf")
    assert env["OPENBLAS_NUM_THREADS"] == "1"
    assert env["PYTHONPATH"].endswith("/x")


def test_cli_converter_runs_the_rvc_process_eager(tmp_path, monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"], seen["env"] = command, kwargs["env"]
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(rvc_batch.subprocess, "run", fake_run)
    monkeypatch.setattr(rvc_convert, "verify_rvc_model", lambda *_a, **_k: {
        "model_path": tmp_path / "model.pth", "index_path": None})
    rvc_batch.rvc_cli_converter(tmp_path / "stage", tmp_path / "out",
                                params=rvc_convert.RvcParams(), model_dir=tmp_path)
    assert seen["env"]["RVC_CUDA_GRAPH"] == "0"
    assert "infer/cli.py" in seen["command"][1]
