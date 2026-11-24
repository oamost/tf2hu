"""Tests for mapping.rvc_dataset (per-speaker RVC training data, README II.1).

Synthetic corpus only: tiny sine WAVs written with the standard library (distinct
bytes per clip, so deduplication is not accidental) and one real MP3 made with
ffmpeg.  Every test injects its roots, so nothing touches the real data tree.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
import wave
from array import array
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import mapping.rvc_dataset as rvc  # noqa: E402
from mapping.rvc_dataset import (HEADER, assign_splits, build,  # noqa: E402
                                 check, clip_name, wav_duration)

LINES_HEADER = ("speaker\tpath\tid\thungarian\ttags\toriginal_duration_sec\t"
                "timing_risk\ttts_text\tcategory\trule\n")


# ---------------------------------------------------------------------------
# Synthetic corpus
# ---------------------------------------------------------------------------

def write_wav(path: Path, seconds: float, *, rate: int = 24000,
              freq: float = 440.0, amp: int = 6000, channels: int = 1) -> Path:
    """Write a real sine WAV; different freq/rate means different bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(rate * seconds)
    samples = array("h", (int(amp * math.sin(2 * math.pi * freq * i / rate))
                          for i in range(frames)))
    if channels == 2:
        samples = array("h", (value for value in samples
                              for _ in range(2)))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples.tobytes())
    return path


def write_lines(root: Path, rows) -> Path:
    """rows: (speaker, path, id, category, seconds)."""
    path = root / "lines.tsv"
    lines = [LINES_HEADER]
    for speaker, source, lines_id, category, seconds in rows:
        lines.append("\t".join((speaker, source, lines_id, "Szia!", "[greet]",
                                f"{seconds:.3f}", "LOW", "Szia!", category,
                                "tts")) + "\n")
    path.write_text("".join(lines), encoding="utf-8")
    return path


def corpus(root: Path, speaker: str = "scout", count: int = 8, *,
           seconds: float = 1.0, category: str = "speech",
           rate: int = 24000, channels: int = 1):
    """Create ``count`` distinct sine clips plus their lines.tsv rows."""
    rows = []
    for index in range(count):
        source = f"sound/vo/taunts/{speaker}/{speaker}_line{index:04d}.wav"
        write_wav(root / "input" / source, seconds, freq=200.0 + index,
                  rate=rate, channels=channels)
        rows.append((speaker, source, f"{speaker.upper()}-{index:04d}",
                     category, seconds))
    write_lines(root, rows)
    return rows


def run_build(root: Path, speakers=None, jobs: int = 4) -> dict:
    return build(lines=root / "lines.tsv", input_root=root / "input",
                 dataset_root=root / "dataset",
                 report_path=root / "report.json", speakers=speakers,
                 jobs=jobs, log=lambda *_: None)


def index_rows(root: Path, speaker: str = "scout"):
    path = root / "dataset" / speaker / "index.tsv"
    with open(path, encoding="utf-8") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        assert header == list(HEADER)
        return [dict(zip(HEADER, line.rstrip("\n").split("\t")))
                for line in fh if line.strip()]


# ---------------------------------------------------------------------------
# The split rule, tested as a pure function
# ---------------------------------------------------------------------------

def rule_hash(speaker: str, source: str) -> int:
    digest = hashlib.sha256(speaker.encode() + b"\0"
                            + source.encode()).hexdigest()
    return int(digest[:8], 16)


def expected_val(speaker: str, paths) -> set[str]:
    """The documented rule, implemented independently of the module."""
    ordered = sorted(paths)
    keys = {p: rule_hash(speaker, p) for p in ordered}
    count = len(ordered)

    def by_hash(items):
        return sorted(items, key=lambda p: (keys[p], p))

    if count < 100:
        return set(by_hash(ordered)[:min(3, count - 1)])
    natural = {p for p in ordered if keys[p] % 100 < 3}
    cap = int(count * 0.05)
    if len(natural) < 5:
        natural |= set(by_hash(p for p in ordered if p not in natural)
                       [:5 - len(natural)])
    elif len(natural) > cap:
        natural = set(by_hash(natural)[:cap])
    return natural


def paths_where(speaker: str, count: int, want_val: bool) -> list[str]:
    """Paths whose natural hash verdict is val (or train), for branch tests."""
    found: list[str] = []
    index = 0
    while len(found) < count:
        source = f"sound/vo/taunts/{speaker}/line{index:05d}.wav"
        if (rule_hash(speaker, source) % 100 < 3) == want_val:
            found.append(source)
        index += 1
    return found


@pytest.mark.parametrize("count", [1, 2, 3, 4, 99, 100])
def test_split_matches_rule_for_small_speakers(count):
    paths = [f"sound/vo/x/line{i:03d}.wav" for i in range(count)]
    assignment = assign_splits("scout", paths)
    assert set(assignment) == set(paths)
    assert set(assignment.values()) <= {"train", "val"}
    val = {p for p, split in assignment.items() if split == "val"}
    assert val == expected_val("scout", paths)
    if count < 100:
        assert len(val) == min(3, count - 1)


def test_split_is_order_independent():
    paths = [f"sound/vo/x/line{i:03d}.wav" for i in range(40)]
    first = assign_splits("heavy", paths)
    second = assign_splits("heavy", list(reversed(paths)))
    assert first == second


def test_top_up_when_natural_val_is_empty():
    paths = paths_where("heavy", 120, want_val=False)  # natural val = 0
    assignment = assign_splits("heavy", paths)
    val = {p for p, split in assignment.items() if split == "val"}
    assert len(val) == 5
    assert val == expected_val("heavy", paths)
    assert all(split == "val" for p, split in assignment.items()
               if p in val)


def test_cap_when_natural_val_is_large():
    paths = paths_where("heavy", 120, want_val=True)  # natural val = 120
    assignment = assign_splits("heavy", paths)
    val = {p for p, split in assignment.items() if split == "val"}
    assert len(val) == int(120 * 0.05)
    assert val == expected_val("heavy", paths)


@pytest.mark.parametrize("count", [100, 137, 500])
def test_large_speaker_invariants(count):
    paths = [f"sound/vo/y/line{i:04d}.wav" for i in range(count)]
    assignment = assign_splits("soldier", paths)
    val = {p for p, split in assignment.items() if split == "val"}
    assert val == expected_val("soldier", paths)
    assert 5 <= len(val) <= int(count * 0.05)
    assert len(assignment) == count  # every clip in exactly one split


def test_split_rejects_duplicate_paths():
    with pytest.raises(ValueError):
        assign_splits("scout", ["a.wav", "a.wav"])


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------

def test_build_writes_48k_mono_index_and_report(tmp_path):
    corpus(tmp_path, count=8, rate=22050, channels=2)
    report = run_build(tmp_path)
    rows = index_rows(tmp_path)
    assert len(rows) == 8
    assert report["speakers"]["scout"]["train_clips"] == 5
    assert report["speakers"]["scout"]["val_clips"] == 3
    assert [row["file"] for row in rows] == sorted(row["file"] for row in rows)
    for row in rows:
        assert row["source_path"].startswith("sound/vo/")
        assert row["file"] == clip_name("scout", row["source_path"])
        assert len(row["source_sha256"]) == 64
        assert row["lines_id"].startswith("SCOUT-")
        target = tmp_path / "dataset" / "scout" / row["split"] / row["file"]
        assert target.is_file()
        with wave.open(str(target), "rb") as handle:
            assert (handle.getframerate(), handle.getnchannels(),
                    handle.getsampwidth()) == (48000, 1, 2)
        assert abs(wav_duration(target) - 1.0) < 0.01
        assert row["duration_sec"] == f"{wav_duration(target):.3f}"
    # the split matches the rule: no leak by slice, exclusivity by source
    paths = [row["source_path"] for row in rows]
    val = {row["source_path"] for row in rows if row["split"] == "val"}
    assert val == expected_val("scout", paths)
    assert (tmp_path / "report.json").is_file()


def test_build_is_deterministic(tmp_path):
    corpus(tmp_path, count=10)
    run_build(tmp_path)
    first = (tmp_path / "dataset" / "scout" / "index.tsv").read_bytes()
    run_build(tmp_path)
    second = (tmp_path / "dataset" / "scout" / "index.tsv").read_bytes()
    assert first == second


def test_rerun_converts_nothing_and_keeps_files(tmp_path):
    corpus(tmp_path, count=6)
    report = run_build(tmp_path)
    assert report["speakers"]["scout"]["converted"] == 6
    rows = index_rows(tmp_path)
    target = (tmp_path / "dataset" / "scout" / rows[0]["split"]
              / rows[0]["file"])
    mtime = target.stat().st_mtime_ns
    report = run_build(tmp_path)
    assert report["speakers"]["scout"]["converted"] == 0
    assert target.stat().st_mtime_ns == mtime
    assert index_rows(tmp_path) == rows


def test_dedupe_keeps_first_by_sorted_path(tmp_path):
    rows = corpus(tmp_path, count=2)
    # identical bytes under a second path: the earlier path must win
    source = tmp_path / "input" / rows[0][1]
    duplicate = "sound/vo/taunts/scout/scout_zz_duplicate.wav"
    (tmp_path / "input" / duplicate).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "input" / duplicate).write_bytes(source.read_bytes())
    write_lines(tmp_path, rows + [("scout", duplicate, "SCOUT-9999",
                                   "speech", 1.0)])
    report = run_build(tmp_path)
    data = report["speakers"]["scout"]
    assert data["duplicates"] == [{"source_path": duplicate,
                                   "duplicate_of": rows[0][1]}]
    kept = {row["source_path"] for row in index_rows(tmp_path)}
    assert duplicate not in kept
    assert rows[0][1] in kept
    assert len(kept) == 2


def test_short_clips_are_skipped_and_reported(tmp_path):
    rows = [
        ("scout", "sound/vo/taunts/scout/scout_short.wav", "SCOUT-0001",
         "speech", 0.3),
        ("scout", "sound/vo/taunts/scout/scout_ok.wav", "SCOUT-0002",
         "speech", 0.9),
    ]
    for index, row in enumerate(rows):
        write_wav(tmp_path / "input" / row[1], row[4], freq=300.0 + index)
    write_lines(tmp_path, rows)
    report = run_build(tmp_path)
    data = report["speakers"]["scout"]
    assert [(short["source_path"], short["duration_sec"])
            for short in data["skipped_short"]] == [(rows[0][1], 0.3)]
    assert data["converted"] == 2
    assert [row["source_path"] for row in index_rows(tmp_path)] == [rows[1][1]]
    name = clip_name("scout", rows[0][1])
    assert not list((tmp_path / "dataset").rglob(name))
    # a rerun trusts the recorded short verdict: nothing is converted again
    report = run_build(tmp_path)
    assert report["speakers"]["scout"]["converted"] == 0
    assert (report["speakers"]["scout"]["skipped_short"]
            == data["skipped_short"])


def test_names_collision_is_an_error(tmp_path, monkeypatch):
    corpus(tmp_path, count=2)
    monkeypatch.setattr(rvc, "clip_name", lambda speaker, source: "same.wav")
    with pytest.raises(SystemExit, match="collision"):
        run_build(tmp_path)


def test_separate_speakers_are_separate_directories(tmp_path):
    rows = []
    for speaker in ("scout", "heavy"):
        for index in range(3):
            source = f"sound/vo/taunts/{speaker}/{speaker}_line{index}.wav"
            write_wav(tmp_path / "input" / source, 1.0, freq=250.0 + index)
            rows.append((speaker, source, f"{speaker}-{index}", "speech", 1.0))
    write_lines(tmp_path, rows)
    report = run_build(tmp_path)
    assert set(report["speakers"]) == {"scout", "heavy"}
    for speaker in ("scout", "heavy"):
        assert (tmp_path / "dataset" / speaker / "index.tsv").is_file()
        assert len(index_rows(tmp_path, speaker)) == 3


def test_speakers_without_speech_rows_are_skipped(tmp_path):
    rows = [
        ("scout", "sound/vo/taunts/scout/scout_line.wav", "SCOUT-0001",
         "speech", 1.0),
        ("sfx", "sound/vo/puff.wav", "SFX-0001", "nonspeech", 0.5),
        ("hhh", "sound/vo/taunts/hhh/hhh_sword.wav", "HHH-0001",
         "nonspeech", 0.5),
    ]
    for index, row in enumerate(rows):
        write_wav(tmp_path / "input" / row[1], row[4], freq=220.0 + index)
    write_lines(tmp_path, rows)
    report = run_build(tmp_path)
    assert report["skipped_speakers"] == ["hhh", "sfx"]
    assert not (tmp_path / "dataset" / "sfx").exists()
    assert report["totals"]["train_clips"] + report["totals"]["val_clips"] == 1


def test_subset_build_keeps_the_other_speakers_entries(tmp_path):
    rows = []
    for speaker in ("scout", "heavy"):
        for index in range(3):
            source = f"sound/vo/taunts/{speaker}/{speaker}_line{index}.wav"
            write_wav(tmp_path / "input" / source, 1.0, freq=250.0 + index)
            rows.append((speaker, source, f"{speaker}-{index}", "speech", 1.0))
    short = "sound/vo/taunts/heavy/heavy_short.wav"
    write_wav(tmp_path / "input" / short, 0.3, freq=900.0)
    rows.append(("heavy", short, "heavy-short", "speech", 0.3))
    write_lines(tmp_path, rows)
    run_build(tmp_path)
    run_build(tmp_path, speakers=["scout"])
    data = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert set(data["speakers"]) == {"scout", "heavy"}
    assert data["built_speakers"] == ["scout"]
    assert data["run_totals"]["converted"] == 0
    # heavy keeps the entry of the first run, including its conversion count
    assert data["speakers"]["heavy"]["converted"] == 4
    # the remembered short verdict survives, so a full rerun converts nothing
    report = run_build(tmp_path)
    assert report["run_totals"]["converted"] == 0
    assert report["speakers"]["heavy"]["converted"] == 0
    assert len(report["speakers"]["heavy"]["skipped_short"]) == 1


def test_mp3_source_is_converted(tmp_path):
    source = tmp_path / "input" / "sound/vo/taunts/scout/scout_mp3.mp3"
    source.parent.mkdir(parents=True)
    made = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "sine=frequency=330:duration=1.0", "-ac", "1",
         "-b:a", "64k", str(source)], capture_output=True, text=True)
    if made.returncode != 0:
        pytest.skip(f"ffmpeg cannot encode mp3: {made.stderr.strip()[:120]}")
    path = "sound/vo/taunts/scout/scout_mp3.mp3"
    write_lines(tmp_path, [("scout", path, "SCOUT-0001", "speech", 1.0)])
    run_build(tmp_path)
    rows = index_rows(tmp_path)
    assert [row["source_path"] for row in rows] == [path]
    target = (tmp_path / "dataset" / "scout" / rows[0]["split"]
              / rows[0]["file"])
    with wave.open(str(target), "rb") as handle:
        assert (handle.getframerate(), handle.getnchannels()) == (48000, 1)
    assert rows[0]["duration_sec"] == "1.000"


def test_unknown_speaker_is_an_error(tmp_path):
    corpus(tmp_path, count=2)
    with pytest.raises(SystemExit, match="unknown speaker"):
        run_build(tmp_path, speakers=["nobody"])


# ---------------------------------------------------------------------------
# Check
# ---------------------------------------------------------------------------

def run_check(root: Path):
    return check(dataset_root=root / "dataset", jobs=4)


def test_check_passes_after_build(tmp_path):
    corpus(tmp_path, count=6)
    run_build(tmp_path)
    ok, out, problems = run_check(tmp_path)
    assert ok, problems
    assert any("scout: 3 train, 3 val clips" in line for line in out)


def test_check_fails_on_deleted_wav(tmp_path):
    corpus(tmp_path, count=6)
    run_build(tmp_path)
    rows = index_rows(tmp_path)
    victim = tmp_path / "dataset" / "scout" / rows[0]["split"] / rows[0]["file"]
    victim.unlink()
    ok, _out, problems = run_check(tmp_path)
    assert not ok
    assert any("missing wav" in problem for problem in problems)


def test_check_fails_on_wav_without_index_row(tmp_path):
    corpus(tmp_path, count=6)
    run_build(tmp_path)
    rows = index_rows(tmp_path)
    folder = tmp_path / "dataset" / "scout" / rows[0]["split"]
    (folder / "scout__strayfile.wav").write_bytes(
        (folder / rows[0]["file"]).read_bytes())
    ok, _out, problems = run_check(tmp_path)
    assert not ok
    assert any("without index row" in problem for problem in problems)


def test_check_fails_on_wrong_sample_rate(tmp_path):
    corpus(tmp_path, count=6)
    run_build(tmp_path)
    rows = index_rows(tmp_path)
    victim = tmp_path / "dataset" / "scout" / rows[0]["split"] / rows[0]["file"]
    write_wav(victim, 0.9, rate=44100)
    ok, _out, problems = run_check(tmp_path)
    assert not ok
    assert any("44100" in problem for problem in problems)


def test_check_fails_on_split_mismatch(tmp_path):
    corpus(tmp_path, count=6)
    run_build(tmp_path)
    rows = index_rows(tmp_path)
    row = next(row for row in rows if row["split"] == "val")
    source = tmp_path / "dataset" / "scout" / "val" / row["file"]
    source.parent.mkdir(exist_ok=True)
    (tmp_path / "dataset" / "scout" / "train").mkdir(exist_ok=True)
    source.replace(tmp_path / "dataset" / "scout" / "train" / row["file"])
    index = tmp_path / "dataset" / "scout" / "index.tsv"
    index.write_text(index.read_text(encoding="utf-8").replace(
        "\t".join(("val", row["file"])), "\t".join(("train", row["file"])),
        1), encoding="utf-8")
    ok, _out, problems = run_check(tmp_path)
    assert not ok
    assert any("deterministic assignment" in problem for problem in problems)


def test_cli_check_exit_code(tmp_path, monkeypatch):
    corpus(tmp_path, count=6)
    run_build(tmp_path)
    monkeypatch.setattr(rvc, "DATASET_ROOT", tmp_path / "dataset")
    assert rvc.main(["--check"]) == 0
    rows = index_rows(tmp_path)
    (tmp_path / "dataset" / "scout" / rows[0]["split"] / rows[0]["file"]).unlink()
    assert rvc.main(["--check"]) == 1


def test_report_json_is_written(tmp_path):
    corpus(tmp_path, count=4)
    run_build(tmp_path)
    data = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    scout = data["speakers"]["scout"]
    assert scout["train_clips"] + scout["val_clips"] == 4
    assert scout["total_minutes"] == pytest.approx(
        sum(float(row["duration_sec"]) for row in index_rows(tmp_path)) / 60.0,
        abs=1e-3)
    assert data["totals"]["train_clips"] == scout["train_clips"]
