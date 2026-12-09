"""Tests for pipeline.rvc_batch (README IV.1/IV.2). No GPU, no RVC.

Every test injects the data roots through ``paths`` and a fake converter, so
nothing here loads an RVC model or touches the real data tree.  The fake converter
writes a 40 kHz stereo WAV per staged clip, which exercises the mono downmix and
the resampling to the required 48 kHz 16-bit output.
"""

from __future__ import annotations

import csv
import json
import math
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from pipeline import rvc_batch, rvc_convert  # noqa: E402

HEADER = ("speaker", "path", "id", "hungarian", "tags", "original_duration_sec",
          "timing_risk", "tts_text", "category", "rule")


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Isolated roots plus the real 48 kHz output contract."""
    state, tts = tmp_path / "state", tmp_path / "tts"
    input_root, converted = tmp_path / "input", tmp_path / "converted"
    tmp, models = tmp_path / "tmp", tmp_path / "models"
    for directory in (state, tts, input_root, converted, tmp, models):
        directory.mkdir()
    monkeypatch.setattr(paths, "STATE", state)
    monkeypatch.setattr(paths, "TTS", tts)
    monkeypatch.setattr(paths, "INPUT", input_root)
    monkeypatch.setattr(paths, "CONVERTED", converted)
    monkeypatch.setattr(paths, "TMP", tmp)
    monkeypatch.setattr(paths, "RVC_MODELS", models)
    return SimpleNamespace(state=state, tts=tts, input=input_root,
                           converted=converted, tmp=tmp, models=models)


def write_wav(path: Path, *, rate: int = 40000, channels: int = 2,
              seconds: float = 0.05, freq: float = 440.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = int(rate * seconds)
    frames = bytearray()
    for index in range(count):
        value = int(12000 * math.sin(2 * math.pi * freq * index / rate))
        for _ in range(channels):
            frames.extend(int(value).to_bytes(2, "little", signed=True))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(frames))
    return path


def row(name, *, speaker="heavy", category="speech", rule="tts",
        line_id=None, path=None) -> dict:
    return {"speaker": speaker, "path": path or f"sound/vo/{name}.mp3",
            "id": line_id or f"HEAVY-{name.upper()}", "hungarian": "Szia!",
            "tags": "[excited]", "original_duration_sec": "1.000",
            "timing_risk": "LOW", "tts_text": "Szia!", "category": category,
            "rule": rule}


def write_table(env, rows, name="lines.tsv") -> Path:
    target = env.state / name
    with target.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, HEADER, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return target


def make_sources(env, rows) -> None:
    """Create the source file each row points at (TTS take or original clip)."""
    for item in rows:
        if (item.get("category") or "speech").strip() == "speech":
            write_wav(env.tts / "heavy" /
                      (item["path"].replace("sound/vo/", "").rsplit(".", 1)[0] + ".wav"))
        else:
            write_wav(env.input / item["path"])


class FakeConverter:
    """Writes one 40 kHz stereo WAV per staged clip and records every call."""

    def __init__(self, *, fail_calls=(), skip_stems=()):
        self.calls: list[dict] = []
        self.fail_calls = set(fail_calls)
        self.skip_stems = set(skip_stems)

    def __call__(self, stage, out, *, params, model_dir, seed):
        stems = sorted(path.stem for path in Path(stage).iterdir() if path.is_file())
        self.calls.append({"stems": stems, "params": params, "model_dir": Path(model_dir),
                           "seed": seed, "index": len(self.calls)})
        if len(self.calls) - 1 in self.fail_calls:
            raise RuntimeError("boom")
        for stem in stems:
            if stem in self.skip_stems:
                continue
            write_wav(Path(out) / f"{stem}.wav")

    @property
    def converted_stems(self) -> list[str]:
        return [stem for call in self.calls for stem in call["stems"]]


def sidecar_rows(env, speaker="heavy") -> list[dict]:
    path = rvc_batch.sidecar_path(speaker, env.state)
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


# ---------------------------------------------------------------------------
# Row selection and output mapping
# ---------------------------------------------------------------------------

def test_select_clips_reads_tts_and_rvc_only_rows(env):
    rows = [
        row("speech_a"),
        row("laugh_b", category="nonspeech", rule="rvc_only",
            path="sound/vo/heavy_laugh.mp3"),
        row("beep_c", category="nonspeech", rule="copy"),
        row("other_d", speaker="scout"),
    ]
    make_sources(env, [rows[0], rows[1]])
    clips, missing = rvc_batch.select_clips(rows, "heavy")

    assert missing == []
    assert [clip.row_id for clip in clips] == ["HEAVY-LAUGH_B", "HEAVY-SPEECH_A"]
    by_id = {clip.row_id: clip for clip in clips}
    assert by_id["HEAVY-SPEECH_A"].source == env.tts / "heavy" / "speech_a.wav"
    assert by_id["HEAVY-SPEECH_A"].target == env.converted / "heavy" / "speech_a.wav"
    assert by_id["HEAVY-LAUGH_B"].source == env.input / "sound/vo/heavy_laugh.mp3"
    assert by_id["HEAVY-LAUGH_B"].target == env.converted / "heavy" / "heavy_laugh.wav"


def test_table_without_category_columns_is_speech_tts(env):
    pilot = [{"speaker": "heavy", "path": "sound/vo/heavy_nice_shot.mp3",
              "id": "HEAVY-0001", "hungarian": "Szep loves!", "tags": "",
              "original_duration_sec": "1.0", "timing_risk": "LOW",
              "tts_text": "Szep loves!"}]
    make_sources(env, pilot)

    clips, missing = rvc_batch.select_clips(pilot, "heavy")

    assert missing == []
    assert [clip.row_id for clip in clips] == ["HEAVY-0001"]
    assert clips[0].source == env.tts / "heavy" / "heavy_nice_shot.wav"


def test_missing_source_is_counted_and_not_fatal(env, capsys):
    rows = [row("present"), row("gone"),
            row("gone_clip", category="nonspeech", rule="rvc_only")]
    make_sources(env, [rows[0]])
    write_table(env, rows)
    converter = FakeConverter()

    assert rvc_batch.run(speaker="heavy", converter=converter,
                         vram_sampler=lambda: None) == 0
    out = capsys.readouterr().out
    assert "missing=2" in out
    assert "converted=1" in out
    assert len(converter.calls) == 1
    assert [item["id"] for item in sidecar_rows(env)] == ["HEAVY-PRESENT"]


def test_limit_applies_after_sorting_by_id(env):
    rows = [row("c"), row("a"), row("b")]
    make_sources(env, rows)
    write_table(env, rows)
    converter = FakeConverter()

    assert rvc_batch.run(speaker="heavy", limit=2, converter=converter,
                         vram_sampler=lambda: None) == 0
    assert [item["id"] for item in sidecar_rows(env)] == ["HEAVY-A", "HEAVY-B"]


def test_dry_run_prints_counts_without_converting(env, capsys):
    rows = [row("a"), row("b"), row("gone")]
    make_sources(env, rows[:2])
    write_table(env, rows)

    def no_converter(*args, **kwargs):  # pragma: no cover - must not be called
        raise AssertionError("dry run must not convert")

    assert rvc_batch.run(speaker="heavy", dry_run=True,
                         converter=no_converter) == 0
    out = capsys.readouterr().out
    assert "pending=2" in out and "missing=1" in out and "dry_run=1" in out
    assert len(out.strip().splitlines()) == 1  # counts only, no per-row lines
    assert not (env.converted / "heavy").exists()
    assert not rvc_batch.sidecar_path("heavy", env.state).exists()


# ---------------------------------------------------------------------------
# Conversion output
# ---------------------------------------------------------------------------

def test_conversion_writes_48k_mono_s16_and_sidecar(env, capsys):
    rows = [row("a"), row("b", category="nonspeech", rule="rvc_only",
                         path="sound/vo/heavy_pain.mp3")]
    make_sources(env, rows)
    write_table(env, rows)
    converter = FakeConverter()

    assert rvc_batch.run(speaker="heavy", converter=converter,
                         vram_sampler=lambda: None) == 0
    assert "converted=2" in capsys.readouterr().out
    for target in (env.converted / "heavy" / "a.wav",
                   env.converted / "heavy" / "heavy_pain.wav"):
        with wave.open(str(target), "rb") as clip:
            assert (clip.getnchannels(), clip.getsampwidth(),
                    clip.getframerate()) == (1, 2, 48000)
            assert clip.getnframes() == pytest.approx(2400, abs=2)
    assert list(env.converted.rglob("*.tmp")) == []

    records = sidecar_rows(env)
    assert set(records[0]) == set(rvc_batch.SIDECAR_HEADER)
    assert [item["id"] for item in records] == ["HEAVY-A", "HEAVY-B"]
    for item in records:
        assert len(item["source_sha256"]) == 64
        assert item["params_hash"] == rvc_batch.params_hash(rvc_batch.DEFAULT_PARAMS)
        assert float(item["seconds"]) > 0
    # staging is cleaned up after every chunk
    assert list(env.tmp.rglob("chunk-*")) == []


def test_converter_gets_one_call_per_chunk_with_sorted_ids(env):
    rows = [row(name) for name in ("e", "a", "d", "b", "c")]
    make_sources(env, rows)
    write_table(env, rows)
    converter = FakeConverter()

    assert rvc_batch.run(speaker="heavy", chunk_size=2, converter=converter,
                         vram_sampler=lambda: None) == 0
    assert [len(call["stems"]) for call in converter.calls] == [2, 2, 1]
    assert converter.converted_stems == sorted(converter.converted_stems)
    first = rvc_batch._safe_stem("HEAVY-A")
    assert converter.calls[0]["stems"][0] == first
    # one seed per chunk, derived from the chunk's first id
    from pipeline import rvc_seed
    assert converter.calls[0]["seed"] == rvc_seed.derive_line_seed(
        "HEAVY-A", rvc_batch.DEFAULT_PARAMS.seed)


def test_converter_failure_keeps_other_chunks_and_returns_one(env, capsys):
    rows = [row("a"), row("b")]
    make_sources(env, rows)
    write_table(env, rows)
    converter = FakeConverter(fail_calls={0})

    assert rvc_batch.run(speaker="heavy", chunk_size=1, converter=converter,
                         vram_sampler=lambda: None) == 1
    out = capsys.readouterr().out
    assert "failed=1" in out
    assert [item["id"] for item in sidecar_rows(env)] == ["HEAVY-B"]


def test_missing_converter_output_counts_as_failure(env, capsys):
    rows = [row("a"), row("b")]
    make_sources(env, rows)
    write_table(env, rows)
    converter = FakeConverter(skip_stems={rvc_batch._safe_stem("HEAVY-A")})

    assert rvc_batch.run(speaker="heavy", converter=converter,
                         vram_sampler=lambda: None) == 1
    assert "failed=1" in capsys.readouterr().out
    assert [item["id"] for item in sidecar_rows(env)] == ["HEAVY-B"]


# ---------------------------------------------------------------------------
# Resume
# ---------------------------------------------------------------------------

def test_second_run_converts_nothing(env, capsys):
    rows = [row("a"), row("b")]
    make_sources(env, rows)
    write_table(env, rows)
    assert rvc_batch.run(speaker="heavy", converter=FakeConverter(),
                         vram_sampler=lambda: None) == 0
    capsys.readouterr()
    again = FakeConverter()

    assert rvc_batch.run(speaker="heavy", converter=again,
                         vram_sampler=lambda: None) == 0
    assert again.calls == []
    assert "converted=0" in capsys.readouterr().out


def test_changed_source_invalidates_resume(env):
    rows = [row("a")]
    make_sources(env, rows)
    write_table(env, rows)
    assert rvc_batch.run(speaker="heavy", converter=FakeConverter(),
                         vram_sampler=lambda: None) == 0
    before = sidecar_rows(env)[0]["source_sha256"]

    write_wav(env.tts / "heavy" / "a.wav", freq=880.0)
    again = FakeConverter()
    assert rvc_batch.run(speaker="heavy", converter=again,
                         vram_sampler=lambda: None) == 0
    assert len(again.calls) == 1
    assert sidecar_rows(env)[0]["source_sha256"] != before


def test_changed_params_invalidate_resume(env):
    rows = [row("a")]
    make_sources(env, rows)
    write_table(env, rows)
    assert rvc_batch.run(speaker="heavy", converter=FakeConverter(),
                         vram_sampler=lambda: None) == 0

    params_file = env.state / "custom.json"
    params_file.write_text(json.dumps({"index_rate": 0.5}), encoding="utf-8")
    again = FakeConverter()
    assert rvc_batch.run(speaker="heavy", params_file=params_file,
                         converter=again, vram_sampler=lambda: None) == 0
    assert len(again.calls) == 1
    assert again.calls[0]["params"].index_rate == 0.5
    assert sidecar_rows(env)[0]["params_hash"] == rvc_batch.params_hash(
        rvc_convert.RvcParams(rms_mix_rate=0.25, seed=0, index_rate=0.5))


def test_deleted_output_is_reconverted(env):
    rows = [row("a")]
    make_sources(env, rows)
    write_table(env, rows)
    assert rvc_batch.run(speaker="heavy", converter=FakeConverter(),
                         vram_sampler=lambda: None) == 0
    (env.converted / "heavy" / "a.wav").unlink()
    again = FakeConverter()

    assert rvc_batch.run(speaker="heavy", converter=again,
                         vram_sampler=lambda: None) == 0
    assert len(again.calls) == 1


# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------

def test_defaults_are_the_official_rvc_values():
    params = rvc_batch.DEFAULT_PARAMS
    assert (params.f0_method, params.index_rate, params.protect,
            params.rms_mix_rate, params.resample_sr, params.pitch,
            params.seed) == ("rmvpe", 0.75, 0.33, 0.25, 0, 0, 0)


def test_params_file_merges_with_defaults(env):
    path = env.state / "heavy.json"
    path.write_text(json.dumps({"pitch": -2, "filter_radius": 3}), encoding="utf-8")

    params = rvc_batch.load_params("heavy", path)

    assert params.pitch == -2
    assert params.rms_mix_rate == 0.25 and params.f0_method == "rmvpe"
    assert params.seed == 0


def test_params_file_rejects_unknown_keys_and_bad_values(env):
    path = env.state / "heavy.json"
    path.write_text(json.dumps({"warmup": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown RVC parameter"):
        rvc_batch.load_params("heavy", path)

    path.write_text(json.dumps({"filter_radius": 5}), encoding="utf-8")
    with pytest.raises(ValueError, match="filter_radius is fixed"):
        rvc_batch.load_params("heavy", path)

    path.write_text(json.dumps({"index_rate": 2.0}), encoding="utf-8")
    with pytest.raises(ValueError, match="index_rate"):
        rvc_batch.load_params("heavy", path)


def test_params_hash_follows_the_parameters(tmp_path):
    base = rvc_batch.params_hash(rvc_batch.DEFAULT_PARAMS)
    # an empty params root: the real state/rvc_params/heavy.json (written by the sweep) must not leak into the test
    assert base == rvc_batch.params_hash(rvc_batch.load_params("heavy", params_root=tmp_path))
    changed = rvc_convert.RvcParams(rms_mix_rate=0.25, seed=0, pitch=3)
    assert rvc_batch.params_hash(changed) != base


# ---------------------------------------------------------------------------
# Staging and audio helpers
# ---------------------------------------------------------------------------

def test_stage_chunk_symlinks_sources_and_maps_back(env):
    rows = [row("a")]
    make_sources(env, rows)
    clips, _missing = rvc_batch.select_clips(rows, "heavy")
    stage = env.tmp / "stage"

    staged = rvc_batch.stage_chunk(clips, stage)

    assert list(staged) == [rvc_batch._safe_stem("HEAVY-A")]
    link = stage / (rvc_batch._safe_stem("HEAVY-A") + ".wav")
    assert link.is_symlink() and link.is_file()
    assert staged[rvc_batch._safe_stem("HEAVY-A")].row_id == "HEAVY-A"

    rvc_batch.stage_chunk(clips, stage)  # re-staging an existing dir is safe
    assert sorted(path.name for path in stage.iterdir()) == [link.name]


def test_write_final_downmixes_and_resamples(tmp_path):
    source = write_wav(tmp_path / "in.wav", rate=40000, channels=2, seconds=0.1)
    target = tmp_path / "deep" / "out.wav"

    rvc_batch.write_final(source, target)

    samples, rate = rvc_batch.read_mono_16(target)
    assert rate == 48000
    assert len(samples) == pytest.approx(4800, abs=2)
    assert int(samples.max()) > 1000
    assert list(tmp_path.rglob("*.tmp")) == []


# ---------------------------------------------------------------------------
# Multi-job mode (pipeline v3: all take labels of a batch in one model load)
# ---------------------------------------------------------------------------
def make_jobs(env, rows, names=("A", "B")) -> list[dict]:
    """One TTS root per job with a distinct tone per job, so a mixed-up output is detectable."""
    jobs = []
    for k, name in enumerate(names):
        root = env.tts / name
        for item in rows:
            write_wav(root / "heavy" / (item["path"].replace("sound/vo/", "").rsplit(".", 1)[0] + ".wav"), freq=200.0 + 400.0 * k)
        jobs.append({"name": name, "lines": str(write_table(env, rows, f"lines_{name}.tsv")), "tts_root": str(root),
                     "out_root": str(env.converted / name)})
    return jobs


class CopyConverter(FakeConverter):
    """The output of a staged clip is a copy of its input: the target must hold ITS job's source."""

    def __call__(self, stage, out, *, params, model_dir, seed):
        files = sorted(path for path in Path(stage).iterdir() if path.is_file())
        self.calls.append({"stems": [p.stem for p in files], "model_dir": Path(model_dir), "seed": seed, "params": params, "index": len(self.calls)})
        if len(self.calls) - 1 in self.fail_calls:
            raise RuntimeError("boom")
        for source in files:
            (Path(out) / (source.stem + ".wav")).write_bytes(source.read_bytes())


def _crossings(path: Path) -> int:
    with wave.open(str(path), "rb") as stream:
        data = stream.readframes(stream.getnframes())
    samples = [int.from_bytes(data[i:i + 2], "little", signed=True) for i in range(0, len(data), 2)]
    return sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))


def test_jobs_share_one_converter_call_and_every_output_lands_in_its_own_root(env):
    rows = [row("a"), row("b")]
    jobs = make_jobs(env, rows)
    converter = CopyConverter()

    assert rvc_batch.run(speaker="heavy", jobs=jobs, converter=converter, vram_sampler=lambda: None) == 0
    assert len(converter.calls) == 1 and len(set(converter.calls[0]["stems"])) == 4          # one load, the same row ids do not collide
    for name in ("a", "b"):
        low, high = env.converted / "A" / "heavy" / f"{name}.wav", env.converted / "B" / "heavy" / f"{name}.wav"
        assert _crossings(low) < _crossings(high)                                            # job A holds the low tone, job B the high one
    assert {r["id"] for r in sidecar_rows(env)} == {"HEAVY-A~A", "HEAVY-B~A", "HEAVY-A~B", "HEAVY-B~B"}


def test_second_jobs_run_converts_nothing(env):
    jobs = make_jobs(env, [row("a")])
    assert rvc_batch.run(speaker="heavy", jobs=jobs, converter=CopyConverter(), vram_sampler=lambda: None) == 0
    again = CopyConverter()
    assert rvc_batch.run(speaker="heavy", jobs=jobs, converter=again, vram_sampler=lambda: None) == 0
    assert again.calls == []


def test_jobs_file_reaches_run_from_the_command_line(env, monkeypatch):
    jobs = make_jobs(env, [row("a")])
    target = env.tmp / "jobs.json"
    target.write_text(json.dumps(jobs), encoding="utf-8")
    seen = {}
    monkeypatch.setattr(rvc_batch, "run", lambda **kw: seen.update(kw) or 0)
    assert rvc_batch.main(["--speaker", "heavy", "--jobs", str(target)]) == 0
    assert seen["jobs"] == jobs
