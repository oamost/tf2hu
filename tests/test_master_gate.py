"""Tests for pipeline.master_gate (no torch: the transcriber is injected)."""

import wave

import numpy as np

from pipeline import master_gate, mastering
from run import tts_verify


def write_wav(path, seconds=0.1, rate=mastering.SAMPLE_RATE):
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = (0.05 * np.sin(2 * np.pi * 220.0 * np.arange(int(seconds * rate)) / rate)).astype(np.float32)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((samples * 32767).astype("<i2").tobytes())


def write_mastering_table(state, rows):
    path = mastering.table_path("heavy", state)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(mastering.TABLE_HEADER)]
    lines += ["\t".join(row.get(column, "") for column in mastering.TABLE_HEADER)
              for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_verify_table(state, rows):
    path = state / "tts_verify" / "heavy.tsv"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(tts_verify.COLUMNS)]
    lines += ["\t".join(row.get(column, "") for column in tts_verify.COLUMNS) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def verify_row(line_id, ref_text, verdict, attempt="0"):
    return {"id": line_id, "path": "x", "ref_text": ref_text, "hyp_text": ref_text,
            "wer": "0.0000", "metric": "wer", "verdict": verdict,
            "attempt": attempt, "limit": "0.34", "swapped": "0"}


def build_tree(tmp_path):
    state, mastered = tmp_path / "state", tmp_path / "mastered"
    for rel in ("a", "b", "c", "d", "e"):
        write_wav(mastered / "heavy" / f"{rel}.wav")
    write_mastering_table(state, [
        {"id": "SPEED-1", "path": "sound/vo/a.mp3", "stretch_class": "speedup",
         "speed": "1.150", "needs_retake": "0"},
        {"id": "SPEED-2", "path": "sound/vo/b.mp3", "stretch_class": "speedup",
         "speed": "1.100", "needs_retake": "0"},
        {"id": "SPEED-3", "path": "sound/vo/c.mp3", "stretch_class": "capped",
         "speed": "1.200", "needs_retake": "1"},
        {"id": "KEEP-1", "path": "sound/vo/d.mp3", "stretch_class": "fit",
         "speed": "1.000", "needs_retake": "0"},
        {"id": "OLD-1", "path": "sound/vo/e.mp3", "stretch_class": "fit",
         "speed": "", "needs_retake": "0"},
    ])
    write_verify_table(state, [
        verify_row("SPEED-1", "régi szöveg", "bad", "0"),        # an older take, must be ignored
        verify_row("SPEED-1", "Riadó, figyelem!", "ok", "1"),
        verify_row("SPEED-2", "Támadás!", "ok", "0"),
        verify_row("SPEED-3", "Gyorsan!", "bad", "0"),           # the source take already failed
    ])
    return dict(speaker="heavy", state_root=state, mastered_root=mastered)


def test_gate_reverts_only_sped_clips_whose_source_passed(tmp_path, capsys):
    kwargs = build_tree(tmp_path)
    verify_file = kwargs["state_root"] / "tts_verify" / "heavy.tsv"
    before = verify_file.read_bytes()
    seen = []

    def transcribe(clips):
        seen.extend(str(clip) for clip in clips)
        return ["Riadó, figyelem!", "kutyafülű kutya", "kutyafülű kutya"]

    assert master_gate.run(**kwargs, transcribe=transcribe) == 0
    assert [path.rsplit("/", 1)[-1] for path in seen] == ["a.wav", "b.wav", "c.wav"]
    table = (kwargs["state_root"] / "master_gate" / "heavy.tsv").read_text(encoding="utf-8")
    lines = table.splitlines()
    assert lines[0] == "id\tspeed\twer\tverdict"
    assert [line.split("\t")[0] for line in lines[1:]] == ["SPEED-1", "SPEED-2", "SPEED-3"]
    rows = {line.split("\t")[0]: line.split("\t") for line in lines[1:]}
    assert rows["SPEED-1"][1] == "1.150" and rows["SPEED-1"][3] == "keep"
    assert float(rows["SPEED-1"][2]) == 0.0
    assert rows["SPEED-2"][3] == "revert" and float(rows["SPEED-2"][2]) > 0.34
    assert rows["SPEED-3"][3] == "keep"                     # the source take was bad already
    revert = (kwargs["state_root"] / "master_gate" / "heavy.revert.txt").read_text()
    assert revert.split() == ["SPEED-2"]
    assert verify_file.read_bytes() == before              # state/tts_verify is read only
    out = capsys.readouterr().out
    assert "checked=3 keep=2 revert=1" in out


def test_only_sped_requires_a_speed_class(tmp_path, capsys):
    kwargs = build_tree(tmp_path)
    assert master_gate.run(**kwargs, transcribe=lambda clips: ["Riadó, figyelem!"] * len(clips)) == 0
    table = mastering.read_table(kwargs["state_root"] / "master_gate" / "heavy.tsv")
    assert sorted(table) == ["SPEED-1", "SPEED-2", "SPEED-3"]

    rows = [dict(row, stretch_class="fit") for row in
            mastering.read_table(mastering.table_path("heavy", kwargs["state_root"])).values()
            if row["id"] == "SPEED-1"]
    assert master_gate.select_rows(rows, only_sped=True) == []      # no speed class: skipped
    assert master_gate.select_rows(rows, only_sped=False) == rows


def test_missing_clip_and_missing_reference_are_skipped(tmp_path, capsys):
    kwargs = build_tree(tmp_path)
    (kwargs["mastered_root"] / "heavy" / "c.wav").unlink()
    verify = kwargs["state_root"] / "tts_verify" / "heavy.tsv"
    text = verify.read_text(encoding="utf-8").replace("Támadás!", "")
    verify.write_text(text, encoding="utf-8")
    assert master_gate.run(**kwargs, transcribe=lambda clips: ["Riadó, figyelem!"] * len(clips)) == 0
    out = capsys.readouterr().out
    assert "checked=1" in out and "missing=1" in out and "no_ref=1" in out
    table = mastering.read_table(kwargs["state_root"] / "master_gate" / "heavy.tsv")
    assert sorted(table) == ["SPEED-1"]


def test_empty_selection_writes_an_empty_table(tmp_path):
    kwargs = build_tree(tmp_path)
    write_mastering_table(kwargs["state_root"], [])
    assert master_gate.run(**kwargs, transcribe=lambda clips: []) == 0
    folder = kwargs["state_root"] / "master_gate"
    assert (folder / "heavy.tsv").read_text(encoding="utf-8") == "id\tspeed\twer\tverdict\n"
    assert (folder / "heavy.revert.txt").read_text(encoding="utf-8") == ""


def test_speed_and_class_helpers(tmp_path):
    assert master_gate.speed_of({"speed": "1.150"}) == 1.15
    assert master_gate.speed_of({"speed": ""}) == 0.0
    assert master_gate.speed_of({}) == 0.0
    assert master_gate.speed_of({"speed": "junk"}) == 0.0
    assert master_gate.base_class({"stretch_class": "capped+plain"}) == "capped"
    assert master_gate.base_class({"stretch_class": "speedup+atempo"}) == "speedup"
    assert master_gate.verdict_of("Támadás!", "kutyafülű kutya", True)["verdict"] == "revert"
    assert master_gate.verdict_of("Támadás!", "Támadás!", True)["verdict"] == "keep"
    assert master_gate.verdict_of("Támadás!", "kutyafülű kutya", False)["verdict"] == "keep"
