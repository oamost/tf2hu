"""Tests for run.pitch_tune: robot classification, trial selection, offset math, pitch roundtrip (no RMVPE)."""

import json
import math

import numpy as np
import pytest

from run import pitch_tune as pt


def make_row(speaker, path, rule="tts", row_id=None):
    row = {"speaker": speaker, "path": path, "rule": rule}
    if row_id is not None:
        row["id"] = row_id
    return row


# ---------------------------------------------------------------------------
# is_robot
# ---------------------------------------------------------------------------

def test_is_robot_flags_mvm_paths():
    assert pt.is_robot(make_row("heavy", "sound/vo/mvm/norm/heavy_m1.wav"))
    assert pt.is_robot(make_row("heavy", "sound/vo/mvm/mght/heavy_m2.wav"))
    assert not pt.is_robot(make_row("heavy", "sound/vo/heavy_a.wav"))
    assert not pt.is_robot(make_row("heavy", "sound/vo/mvmx/heavy_a.wav"))


# ---------------------------------------------------------------------------
# trial_rows
# ---------------------------------------------------------------------------

NAMES = ("a", "b", "c", "d", "e")


@pytest.fixture
def trial_env(tmp_path, monkeypatch):
    inp = tmp_path / "input"
    outputs = tmp_path / "outputs"
    files = {}
    for name in NAMES:
        p = inp / f"sound/vo/heavy_{name}.wav"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        files[name] = f"sound/vo/heavy_{name}.wav"
    for name, robot_path in (("r1", "sound/vo/mvm/norm/heavy_r1.wav"), ("r2", "sound/vo/mvm/mght/heavy_r2.wav")):
        (inp / robot_path).parent.mkdir(parents=True, exist_ok=True)
        (inp / robot_path).write_bytes(b"x")
        files[name] = robot_path

    def output_path(speaker, source, tts_root=None):
        return outputs / speaker / (source.rsplit("/", 1)[-1].rsplit(".", 1)[0] + ".wav")

    monkeypatch.setattr(pt, "output_path", output_path)
    monkeypatch.setattr(pt.paths, "INPUT", inp)

    table = [make_row("heavy", files[name], row_id=f"H{i}") for i, name in enumerate(NAMES[:4])]
    table.append(make_row("heavy", files["e"]))                    # a row without an id (NS-<sha1>)
    table.append(make_row("heavy", "sound/vo/heavy_gone.wav", row_id="H6"))   # missing input file
    table.append(make_row("heavy", files["a"], rule="copy", row_id="H7"))     # not a tts rule
    table.append(make_row("scout", files["b"], row_id="S1"))                       # other speaker
    table.append(make_row("heavy", files["r1"], row_id="R1"))
    table.append(make_row("heavy", files["r2"], row_id="R2"))
    for name in NAMES + ("r1", "r2"):
        (outputs / "heavy" / (files[name].rsplit("/", 1)[-1].rsplit(".", 1)[0] + ".wav")).parent.mkdir(
            parents=True, exist_ok=True)
        (outputs / "heavy" / (files[name].rsplit("/", 1)[-1].rsplit(".", 1)[0] + ".wav")).write_bytes(b"x")
    return outputs, table


def test_trial_rows_picks_at_most_n_rows_of_the_speaker(trial_env):
    outputs, table = trial_env
    got = pt.trial_rows(table, "heavy", robot=False, n=3)
    assert len(got) == 3
    assert all(r["speaker"] == "heavy" and r["rule"] == "tts" for r in got)
    assert all("/mvm/" not in r["path"] for r in got)

    all_rows = pt.trial_rows(table, "heavy", robot=False, n=100)
    assert len(all_rows) == len(NAMES)
    assert {r["path"] for r in all_rows} == {f"sound/vo/heavy_{name}.wav" for name in NAMES}


def test_trial_rows_respects_the_robot_flag(trial_env):
    outputs, table = trial_env
    robots = pt.trial_rows(table, "heavy", robot=True, n=100)
    assert [r["id"] for r in robots] == ["R1", "R2"]
    non_robots = pt.trial_rows(table, "heavy", robot=False, n=100)
    assert all("/mvm/" not in r["path"] for r in non_robots) and len(non_robots) == 5


def test_trial_rows_skips_rows_without_files(trial_env):
    outputs, table = trial_env
    (outputs / "heavy" / "heavy_d.wav").unlink()
    got = pt.trial_rows(table, "heavy", robot=False, n=100)
    assert {r["path"] for r in got} == {f"sound/vo/heavy_{name}.wav" for name in ("a", "b", "c", "e")}


# ---------------------------------------------------------------------------
# offset
# ---------------------------------------------------------------------------

class FakePool:
    def map(self, fn, files):
        return [fn(f) for f in files]


def f0_values(n, median):
    vals = np.full(n, float(median))
    vals[0] = median * 2                                   # outlier the median must ignore
    return vals


def test_offset_is_median_of_semitone_deltas(monkeypatch):
    f0 = {
        "en1": f0_values(20, 100.0), "cv1": f0_values(20, 200.0),
        "en2": f0_values(20, 300.0), "cv2": f0_values(20, 150.0),
        "en3": f0_values(5, 100.0),  "cv3": f0_values(20, 100.0),    # too few voiced frames
    }
    monkeypatch.setattr(pt, "_f0", lambda path: f0[path])
    pairs = [("en1", "cv1"), ("en2", "cv2"), ("en3", "cv3")]
    offset, n = pt.offset(FakePool(), pairs)
    assert n == 2
    expected = float(np.median([12 * math.log2(100.0 / 200.0), 12 * math.log2(300.0 / 150.0)]))
    assert offset == pytest.approx(expected, abs=1e-9)


def test_offset_no_valid_pairs_gives_none(monkeypatch):
    monkeypatch.setattr(pt, "_f0", lambda path: np.zeros(3))
    offset, n = pt.offset(FakePool(), [("en1", "cv1"), ("en2", "cv2")])
    assert offset is None and n == 0
    offset, n = pt.offset(FakePool(), [])
    assert offset is None and n == 0


# ---------------------------------------------------------------------------
# get_pitch / set_pitch roundtrip
# ---------------------------------------------------------------------------

def test_get_set_pitch_roundtrip_and_first_backup_wins(tmp_path, monkeypatch):
    state = tmp_path / "state"
    params = state / "rvc_params"
    params.mkdir(parents=True)
    voice = params / "heavy.json"
    voice.write_text(json.dumps({"pitch": 3, "index": 7, "other": "x"}), encoding="utf-8")
    monkeypatch.setattr(pt.paths, "STATE", state)

    assert pt.get_pitch("heavy") == 3
    assert pt.get_pitch("missing") == 0                    # no file -> default 0

    pt.set_pitch("heavy", 5)
    data = json.loads(voice.read_text(encoding="utf-8"))
    assert data == {"pitch": 5, "index": 7, "other": "x"}
    backup = params / "heavy.json.pretune"
    assert json.loads(backup.read_text(encoding="utf-8"))["pitch"] == 3

    pt.set_pitch("heavy", -2)
    assert pt.get_pitch("heavy") == -2
    assert json.loads(backup.read_text(encoding="utf-8"))["pitch"] == 3   # the first backup is kept
