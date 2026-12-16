"""run.repair_main: prepare (backup, eq link, frozen plan), the after-v3 gate and the progress report (hermetic)."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_main as rm  # noqa: E402


def env_for(tmp_path) -> rm.Env:
    db = tmp_path / "review.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE verdicts(clip_id TEXT PRIMARY KEY)")
    cand = tmp_path / "candidates.json"
    cand.write_text("{}", encoding="utf-8")
    (tmp_path / "v3" / "eq").mkdir(parents=True)
    return rm.Env(rstate=tmp_path / "r1", active_dir=tmp_path, root=tmp_path / "v3r1", v3_root=tmp_path / "v3", v3_mk=tmp_path / "mk",
                  db=db, candidates=cand, authored_dir=tmp_path / "auth")


LINES = {f"E-{n}": {"id": f"E-{n}", "speaker": "engineer", "path": "sound/vo/e.mp3"} for n in range(1, 4)}


def test_prepare_is_idempotent_and_appends_later_ids(tmp_path):
    env = env_for(tmp_path)
    out = rm.prepare(env, LINES, {"E-1": {}, "E-2": {}})
    assert out["batches"] == 1 and out["clips"] == 2 and sorted(out["backup"]) == ["candidates.json", "review.db"]
    assert (env.root / "eq").is_symlink() and (env.rstate / "backup" / "review.db").is_file()
    again = rm.prepare(env, LINES, {"E-1": {}, "E-2": {}})
    assert again["batches"] == 1 and again["backup"] == []                                # nothing new, nothing re-copied
    later = rm.prepare(env, LINES, {"E-1": {}, "E-2": {}, "E-3": {}})
    assert later["batches"] == 2 and later["clips"] == 3
    plan = json.loads((env.rstate / "plan.json").read_text(encoding="utf-8"))
    assert [b["id"] for b in plan["batches"]] == ["r1-engineer-000", "r1-engineer-001"]


def test_v3_finished_only_at_stage_done(tmp_path):
    mk = tmp_path / "mk"
    assert "not finished" in rm.v3_finished(mk)
    mk.mkdir()
    (mk / "autopilot.json").write_text(json.dumps({"stage": "run"}), encoding="utf-8")
    assert "stage run" in rm.v3_finished(mk)
    (mk / "autopilot.json").write_text(json.dumps({"stage": "done"}), encoding="utf-8")
    assert rm.v3_finished(mk) == ""


def test_after_v3_waits_while_the_v3_loop_lives_then_checks_it_finished(tmp_path, monkeypatch):
    env = env_for(tmp_path)
    env.rstate.mkdir(parents=True)
    (env.rstate / "ARMED").write_text("x")
    alive = iter([123, 123, 0])
    monkeypatch.setattr(rm, "loop_pid", lambda d, n: next(alive))
    slept = []
    assert "not finished" in rm._wait_for_v3(env, sleep=slept.append) and len(slept) == 2
    (env.rstate / "ARMED").unlink()
    assert rm._wait_for_v3(env, sleep=slept.append) == "stopped"                      # a pause during the wait ends it


def test_progress_counts_ready_batches(tmp_path):
    env = env_for(tmp_path)
    from run.v3_plan import Batch
    plan = [Batch("r1-engineer-000", "engineer", ("E-1", "E-2")), Batch("r1-engineer-001", "engineer", ("E-3",))]
    (env.root / "batches" / "r1-engineer-000").mkdir(parents=True)
    (env.root / "batches" / "r1-engineer-000" / "ready.done").write_text("")
    (env.root / "batches" / "r1-engineer-001").mkdir(parents=True)
    (env.root / "batches" / "r1-engineer-001" / "tts.failed").write_text("boom")
    assert rm.progress(env, plan) == {"batches": 2, "ready": 1, "clips": 3, "clips_ready": 2, "failed": ["r1-engineer-001"]}


def test_after_v3_waits_for_the_authoring_to_finish(tmp_path):
    env = env_for(tmp_path)
    env.rstate.mkdir(parents=True)
    (env.rstate / "ARMED").write_text("x")
    answers = iter([False, False, True])
    slept = []
    assert rm._wait_for_text(env, lambda: next(answers), sleep=slept.append) is True and len(slept) == 2
    (env.rstate / "ARMED").unlink()
    assert rm._wait_for_text(env, lambda: False, sleep=slept.append) is False


def test_pending_counts_new_authored_and_unauthored_open_rejects(tmp_path):
    env = env_for(tmp_path)
    from run.v3_plan import Batch
    plan = [Batch("r1-engineer-000", "engineer", ("E-1",))]
    (env.root / "batches" / "r1-engineer-000").mkdir(parents=True)
    (env.root / "batches" / "r1-engineer-000" / "ready.done").write_text("")
    assert rm.pending(env, plan, {"E-1": {}, "E-2": {}}, ["E-1", "E-2", "E-3"]) == (1, 1)       # E-2 authored but not run, E-3 not authored
    assert rm.pending(env, plan, {"E-1": {}}, ["E-1"]) == (0, 0)


def test_clean_files_ignores_uncommitted_and_modified_authoring_files(tmp_path):
    import subprocess
    repo = tmp_path / "repo"
    (repo / "translation" / "repair_r1").mkdir(parents=True)
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    git("init", "-q"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
    (repo / "translation" / "repair_r1" / "a.tsv").write_text("x\n"); (repo / "translation" / "repair_r1" / "b.tsv").write_text("x\n")
    git("add", "."); git("commit", "-qm", "init")
    (repo / "translation" / "repair_r1" / "b.tsv").write_text("changed\n")             # modified: a worker is editing it
    (repo / "translation" / "repair_r1" / "c.tsv").write_text("new\n")                 # untracked: not committed yet
    env = rm.Env(rstate=tmp_path / "r1", active_dir=tmp_path, root=tmp_path / "v3r1", v3_root=tmp_path / "v3", v3_mk=tmp_path / "mk",
                 db=tmp_path / "db", candidates=tmp_path / "c.json", authored_dir=repo / "translation" / "repair_r1")
    assert [f.name for f in rm.clean_files(env)] == ["a.tsv"]


def test_text_ready_passes_the_authoring_dictionary(tmp_path, monkeypatch):
    env = env_for(tmp_path)
    calls = []

    class Done:
        returncode = 0
        stdout = ""

    monkeypatch.setattr(rm.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or Done())
    assert rm.build_actions(env)["text_ready"]() is True
    cmd = calls[-1][0]
    assert "--dict" in cmd and cmd[cmd.index("--dict") + 1].endswith("mapping/pron_dictionary.r1_authoring.tsv")
    assert "--dossier" not in cmd                                                  # R1 keeps the default dossier
    assert calls[-1][1]["cwd"]                                                     # still runs from the repo root


def test_check_command_uses_the_frozen_dictionary_only_when_it_exists(tmp_path):
    files = ["a.tsv"]
    env = env_for(tmp_path)
    frozen = tmp_path / "mapping" / "pron_dictionary.r1_authoring.tsv"
    frozen.parent.mkdir(parents=True)
    frozen.write_text("word\tSWAP\n", encoding="utf-8")
    assert rm.check_command(env, files, tmp_path)[-2:] == ["--dict", str(frozen)]
    frozen.unlink()
    assert rm.check_command(env, files, tmp_path)[-1] == "a.tsv"                    # no dict: repair_check's live default


def test_check_command_passes_the_owner_mandated_words(tmp_path):
    env = env_for(tmp_path)
    assert "--allow" not in rm.check_command(env, ["a.tsv"], tmp_path)             # no allowed_words.txt: nothing appended
    env.rstate.mkdir(parents=True, exist_ok=True)
    (env.rstate / "allowed_words.txt").write_text("őrgépágyú, adagoló\nteleport\n", encoding="utf-8")
    cmd = rm.check_command(env, ["a.tsv"], tmp_path)
    assert cmd[-2:] == ["--allow", "őrgépágyú,adagoló,teleport"]
    env.round_id = "r2"                                                           # every round passes it through
    assert rm.check_command(env, ["a.tsv"], tmp_path)[-2:] == ["--allow", "őrgépágyú,adagoló,teleport"]


def test_check_command_passes_the_owner_max_rate(tmp_path):
    env = env_for(tmp_path)
    assert "--max-rate" not in rm.check_command(env, ["a.tsv"], tmp_path)          # no max_rate.txt: nothing appended
    env.rstate.mkdir(parents=True, exist_ok=True)
    (env.rstate / "max_rate.txt").write_text("7\n", encoding="utf-8")
    cmd = rm.check_command(env, ["a.tsv"], tmp_path)
    assert cmd[-2:] == ["--max-rate", "7.0"]
    env.round_id = "r2"                                                           # every round passes it through
    assert rm.check_command(env, ["a.tsv"], tmp_path)[-2:] == ["--max-rate", "7.0"]
    (env.rstate / "max_rate.txt").write_text("not a number\n", encoding="utf-8")
    assert "--max-rate" not in rm.check_command(env, ["a.tsv"], tmp_path)


def test_text_ready_of_a_staged_round_uses_its_own_dossier_and_the_live_dictionary(tmp_path, monkeypatch):
    staged = tmp_path / "u1" / "candidates.json"
    env = rm.Env(rstate=tmp_path / "u1", active_dir=tmp_path, root=tmp_path / "v3u1", v3_root=tmp_path / "v3", v3_mk=tmp_path / "mk",
                 db=tmp_path / "db", candidates=staged, authored_dir=tmp_path / "auth" / "repair_u1", round_id="u1", staged=staged)
    calls = []

    class Done:
        returncode = 0
        stdout = ""

    monkeypatch.setattr(rm, "clean_files", lambda e: [tmp_path / "auth" / "repair_u1" / "a.tsv"])
    monkeypatch.setattr(rm.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or Done())
    assert rm.build_actions(env)["text_ready"]() is True
    cmd = calls[-1][0]
    assert cmd[cmd.index("--dossier") + 1] == str(env.rstate / "dossier")          # the U1 ids are in the U1 dossier
    assert "--dict" not in cmd                                                    # U1 was authored against the live dictionary
    assert str(tmp_path / "auth" / "repair_u1" / "a.tsv") in cmd


def test_the_r2_round_checks_against_its_own_dossier(tmp_path):
    env = env_for(tmp_path)
    env.round_id = "r2"
    cmd = rm.check_command(env, ["f.tsv"], tmp_path)
    assert "--dossier" in cmd and cmd[cmd.index("--dossier") + 1] == str(env.rstate / "dossier") and "--dict" not in cmd
