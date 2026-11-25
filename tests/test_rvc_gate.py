"""Tests for pipeline.rvc_gate and pipeline.rvc_sweep (README IV.3). No GPU, no models.

Every measurement (ECAPA scores, Whisper, f0, durations, the RVC conversion) is an
injected fake; the data roots are temporary directories.
"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pipeline import rvc_batch, rvc_gate, rvc_sweep  # noqa: E402
from run.tts_batch import output_path  # noqa: E402

HEADER = ("speaker", "path", "id", "hungarian", "tags", "original_duration_sec",
          "timing_risk", "tts_text", "category", "rule")


# ---------------------------------------------------------------------------
# pure logic
# ---------------------------------------------------------------------------

def test_percentile_ignores_none_and_is_none_when_empty():
    assert rvc_gate.percentile([None, 1.0, 2.0, 3.0, 4.0, 5.0], 50) == 3.0
    assert rvc_gate.percentile([], 5) is None
    assert rvc_gate.percentile([None], 5) is None


def test_sim_verdict_is_low_only_below_the_percentile():
    assert rvc_gate.sim_verdict(None, -1.0) == "short"
    assert rvc_gate.sim_verdict(-1.01, -1.0) == "low"
    assert rvc_gate.sim_verdict(-1.0, -1.0) == "ok"     # on the percentile: ok
    assert rvc_gate.sim_verdict(0.1, -1.0) == "ok"      # under threshold_z but not low
    assert rvc_gate.sim_verdict(-9.0, None) == "ok"     # no baseline: never fails


@pytest.mark.parametrize("ratio, expected", [
    (0.97, True), (1.03, True), (1.0, True), (0.9699, False), (1.0301, False),
    (None, False)])
def test_duration_ok_boundaries(ratio, expected):
    assert rvc_gate.duration_ok(ratio) is expected


def test_duration_ratio():
    assert rvc_gate.duration_ratio(2.04, 2.0) == pytest.approx(1.02)
    assert rvc_gate.duration_ratio(1.0, 0) is None
    assert rvc_gate.duration_ratio(None, 2.0) is None


def test_f0_correlation_identical_shifted_and_unrelated():
    base = 120 + 40 * np.sin(np.linspace(0, 6, 80))
    assert rvc_gate.f0_correlation(base, base) == pytest.approx(1.0)
    # a transposed contour (new voice) keeps its shape: log-f0 correlation stays 1
    assert rvc_gate.f0_correlation(base, base * 1.5) == pytest.approx(1.0)
    rng = np.random.default_rng(1)
    assert rvc_gate.f0_correlation(base, rng.uniform(80, 300, 80)) < 0.5
    # inverted contour
    assert rvc_gate.f0_correlation(base, 24000 / base) < -0.9


def test_f0_correlation_handles_unvoiced_length_and_edge_cases():
    base = 120 + 40 * np.sin(np.linspace(0, 6, 80))
    with_gaps = base.copy()
    with_gaps[::7] = 0.0
    assert rvc_gate.f0_correlation(with_gaps, base) == pytest.approx(1.0, abs=0.02)
    # different frame count: resampled onto the source grid
    assert rvc_gate.f0_correlation(base, np.interp(
        np.linspace(0, 79, 100), np.arange(80), base)) > 0.99
    assert rvc_gate.f0_correlation(np.zeros(50), base) is None          # source unvoiced
    assert rvc_gate.f0_correlation(base, np.zeros(80)) == 0.0           # converted unvoiced
    assert rvc_gate.f0_correlation(base, []) == 0.0
    assert rvc_gate.f0_correlation(np.full(40, 100.0), np.full(40, 150.0)) == 1.0
    assert rvc_gate.f0_correlation(np.full(40, 100.0), base[:40]) == 0.0


def test_combine_verdict_speech_needs_every_check():
    good = dict(speech=True, sim="ok", wer_verdict="ok", dur_ratio=1.0, f0_corr=0.95)
    assert rvc_gate.combine_verdict(**good) == ("ok", [])
    assert rvc_gate.combine_verdict(**{**good, "sim": "short"}) == ("ok", [])
    assert rvc_gate.combine_verdict(**{**good, "f0_corr": None}) == ("ok", [])
    assert rvc_gate.combine_verdict(**{**good, "f0_corr": 0.8}) == ("ok", [])
    assert rvc_gate.combine_verdict(**{**good, "sim": "low"}) == ("bad", ["sim_low"])
    assert rvc_gate.combine_verdict(**{**good, "wer_verdict": "bad"}) == ("bad", ["wer"])
    assert rvc_gate.combine_verdict(**{**good, "dur_ratio": 1.05}) == ("bad", ["dur_ratio"])
    assert rvc_gate.combine_verdict(**{**good, "dur_ratio": None}) == ("bad", ["dur_ratio"])
    assert rvc_gate.combine_verdict(**{**good, "f0_corr": 0.79}) == ("bad", ["f0_corr"])
    verdict, reasons = rvc_gate.combine_verdict(
        speech=True, sim="low", wer_verdict="bad", dur_ratio=0.5, f0_corr=0.1)
    assert verdict == "bad" and reasons == ["sim_low", "wer", "dur_ratio", "f0_corr"]


def test_combine_verdict_nonspeech_scores_only_sim_and_duration():
    assert rvc_gate.combine_verdict(speech=False, sim="ok", wer_verdict=None,
                                    dur_ratio=1.0, f0_corr=None) == ("ok", [])
    # no text, no f0 judgement even with garbage values
    assert rvc_gate.combine_verdict(speech=False, sim="ok", wer_verdict="bad",
                                    dur_ratio=1.0, f0_corr=0.0) == ("ok", [])
    assert rvc_gate.combine_verdict(speech=False, sim="low", wer_verdict=None,
                                    dur_ratio=1.0, f0_corr=None) == ("bad", ["sim_low"])
    assert rvc_gate.combine_verdict(speech=False, sim="ok", wer_verdict=None,
                                    dur_ratio=0.9, f0_corr=None) == ("bad", ["dur_ratio"])


def test_speaker_gate_needs_threshold_and_raw_margin():
    assert rvc_gate.speaker_gate(2.0, 2.4, 0.47) == (True, [])
    assert rvc_gate.speaker_gate(2.0, 2.5, 0.47) == (True, [])          # exactly raw - 0.5
    ok, why = rvc_gate.speaker_gate(1.9, 2.5, 0.47)
    assert not ok and "raw TTS" in why[0]
    ok, why = rvc_gate.speaker_gate(0.4, 0.5, 0.47)
    assert not ok and "threshold_z" in why[0]
    assert rvc_gate.speaker_gate(0.47, None, 0.47)[0] is False          # must be above
    assert rvc_gate.speaker_gate(0.5, None, 0.47) == (True, [])
    assert rvc_gate.speaker_gate(None, 1.0, 0.47) == (False, ["no scored clips"])


# ---------------------------------------------------------------------------
# gate run with fakes
# ---------------------------------------------------------------------------

@pytest.fixture
def world(tmp_path):
    """Roots, a lines table with 3 speech rows and 1 nonspeech row, files on disk."""
    roots = {name: tmp_path / name for name in ("state", "tts", "input", "conv", "tmp")}
    for root in roots.values():
        root.mkdir()
    rows = [
        ("heavy", "sound/vo/heavy_a.mp3", "H-1", "Nem tudom mit mondjak", "", "3.0", "LOW",
         "Nem tudom mit mondjak", "speech", "tts"),
        ("heavy", "sound/vo/heavy_b.mp3", "H-2", "Gyere ide most azonnal", "", "4.0", "LOW",
         "Gyere ide most azonnal", "speech", "tts"),
        ("heavy", "sound/vo/heavy_c.mp3", "H-3", "Igen", "", "2.5", "LOW", "Igen",
         "speech", "tts"),
        ("heavy", "sound/vo/heavy_laugh.mp3", "H-4", "", "", "1.5", "LOW", "",
         "nonspeech", "rvc_only"),
        ("heavy", "sound/vo/heavy_copy.mp3", "H-5", "", "", "1.0", "LOW", "",
         "nonspeech", "copy"),
    ]
    table = roots["state"] / "lines.tsv"
    with table.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)
    for row in rows[:3]:
        raw = output_path("heavy", row[1], roots["tts"])
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(b"raw-" + row[2].encode())
    laugh = roots["input"] / rows[3][1]
    laugh.parent.mkdir(parents=True, exist_ok=True)
    laugh.write_bytes(b"orig-laugh")
    for row in rows[:4]:
        (roots["conv"] / "heavy").mkdir(exist_ok=True)
        (roots["conv"] / "heavy" / (Path(row[1]).stem + ".wav")).write_bytes(b"conv-" + row[2].encode())
    roots["table"] = table
    return roots


def fake_gate(world, *, z=None, hyps=None, f0=None, durations=None, raw_z=None,
              p5=-0.5, threshold=0.4, **extra):
    z = z or {}
    raw_z = raw_z or {}
    hyps = hyps or {}
    durations = durations or {}

    def scorer(speaker, files):
        out = {}
        for path in files:
            name = Path(path).stem
            table = raw_z if "/tts/" in str(path) else z
            out[rvc_gate._key(path)] = (table.get(name, 2.0), "ok")
        return out

    def transcribe(clips):
        return [hyps.get(Path(c).stem, "") for c in clips]

    def f0_fn(path):
        # overrides apply to the CONVERTED clip only (the source keeps the sine contour)
        default = 120 + 30 * np.sin(np.linspace(0, 5, 60))
        return (f0 or {}).get(Path(path).stem, default) if "/conv/" in str(path) else default

    return dict(
        speaker="heavy", lines=world["table"], src_root=world["tts"],
        conv_root=world["conv"], input_root=world["input"], state_root=world["state"],
        transcribe=transcribe, sim_scorer=scorer,
        p5_provider=lambda name: {"p5": p5, "threshold_z": threshold},
        f0_fn=f0_fn, rms_fn=lambda a, b: 0.9,
        duration_fn=lambda path: durations.get(Path(path).stem, 3.0), **extra)


def read_tsv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return {row["id"]: row for row in csv.DictReader(stream, delimiter="\t")}


GOOD_HYPS = {"heavy_a": "Nem tudom mit mondjak", "heavy_b": "Gyere ide most azonnal",
             "heavy_c": "Igen"}


def test_gate_scores_every_clip_and_writes_table_and_bad_list(world, capsys):
    kwargs = fake_gate(world, hyps={**GOOD_HYPS, "heavy_b": "valami egészen más szöveg"},
                       z={"heavy_c": -2.0}, raw_z={"heavy_c": -2.0})
    assert rvc_gate.run(**kwargs) == 0
    rows = read_tsv(world["state"] / "rvc_prosody" / "heavy.tsv")
    assert set(rows) == {"H-1", "H-2", "H-3", "H-4"}         # copy row never scored
    assert list(csv.reader((world["state"] / "rvc_prosody" / "heavy.tsv").open(),
                           delimiter="\t"))[0] == list(rvc_gate.COLUMNS)
    assert rows["H-1"]["verdict"] == "ok" and rows["H-1"]["wer_verdict"] == "ok"
    assert rows["H-2"]["verdict"] == "bad" and rows["H-2"]["reasons"] == "wer"
    assert rows["H-3"]["sim_verdict"] == "low" and rows["H-3"]["reasons"] == "sim_low"
    nonspeech = rows["H-4"]
    assert nonspeech["wer"] == "" and nonspeech["f0_corr"] == "" and nonspeech["wer_verdict"] == ""
    assert (world["state"] / "rvc_prosody" / "heavy.bad.txt").read_text() == "H-2\nH-3\n"
    out = capsys.readouterr().out
    assert "clips=4 ok=2 bad=2" in out and "speaker_gate=ok" in out
    assert "worst 10: H-3(z=-2.00,bad)" in out


def test_gate_flags_duration_and_f0(world):
    bad_f0 = np.random.default_rng(3).uniform(80, 300, 60)
    kwargs = fake_gate(world, hyps=GOOD_HYPS, f0={"heavy_a": bad_f0},
                       durations={"heavy_b": 3.0})
    # converted clip of H-2 twice as long as its source
    real = kwargs["duration_fn"]
    kwargs["duration_fn"] = lambda p: 6.0 if str(p).endswith("conv/heavy/heavy_b.wav") else real(p)
    rvc_gate.run(**kwargs)
    rows = read_tsv(world["state"] / "rvc_prosody" / "heavy.tsv")
    assert rows["H-2"]["reasons"] == "dur_ratio" and rows["H-2"]["dur_ratio"] == "2.0000"
    assert rows["H-1"]["reasons"] == "f0_corr" and float(rows["H-1"]["f0_corr"]) < 0.8
    assert rows["H-3"]["verdict"] == "ok"


def test_gate_speaker_gate_fails_when_converted_is_worse_than_raw(world, capsys):
    kwargs = fake_gate(world, hyps=GOOD_HYPS, z={"heavy_a": 1.0, "heavy_b": 1.0, "heavy_c": 1.0},
                       raw_z={"heavy_a": 2.5, "heavy_b": 2.5, "heavy_c": 2.5}, p5=0.0)
    assert rvc_gate.run(**kwargs) == 0
    out = capsys.readouterr().out
    assert "speaker_gate=FAIL" in out and "retrain/re-sweep" in out
    assert "raw_tts_mean_z=2.500" in out
    assert rvc_gate.run(**{**kwargs, "strict": True}) == 1


def test_gate_dry_run_and_empty_and_gpu_guard(world, capsys):
    assert rvc_gate.run(**fake_gate(world), dry_run=True) == 0
    out = capsys.readouterr().out
    assert "converted=4 speech=3 nonspeech=1 unconverted=0" in out
    assert not (world["state"] / "rvc_prosody").exists()
    (world["conv"] / "heavy" / "heavy_c.wav").unlink()
    rvc_gate.run(**fake_gate(world), dry_run=True)
    assert "unconverted=1" in capsys.readouterr().out
    # real Whisper (no injected transcriber) refuses to start on a busy GPU
    kwargs = fake_gate(world)
    kwargs["transcribe"] = None
    assert rvc_gate.run(**kwargs, gpu_sampler=lambda: 20000) == 3
    assert "GPU busy, real run not done" in capsys.readouterr().out
    # nothing converted
    for wav in (world["conv"] / "heavy").glob("*.wav"):
        wav.unlink()
    assert rvc_gate.run(**fake_gate(world)) == 2


def test_transcribe_cached_reuses_content_keyed_entries(tmp_path):
    first, second = tmp_path / "a.wav", tmp_path / "b.wav"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    calls = []

    def engine(clips):
        calls.append([Path(c).name for c in clips])
        return [f"text {Path(c).name}" for c in clips]

    cache = tmp_path / "asr.tsv"
    result = rvc_gate.transcribe_cached([first, second], cache, engine)
    assert result[rvc_gate._key(first)] == "text a.wav"
    again = rvc_gate.transcribe_cached([first, second], cache, engine)
    assert again == result and calls == [["a.wav", "b.wav"]]
    second.write_bytes(b"changed")                      # new content: transcribed again
    rvc_gate.transcribe_cached([first, second], cache, engine)
    assert calls[-1] == ["b.wav"]


def test_reference_percentile_excludes_the_centroid_clips(tmp_path):
    from pipeline import speaker_sim as sim

    input_root = tmp_path / "input"
    input_root.mkdir()
    rows, vectors = [], {}
    rng = np.random.default_rng(5)
    for index in range(60):
        name = f"sound/vo/heavy_{index:02d}.mp3"
        (input_root / "sound/vo").mkdir(parents=True, exist_ok=True)
        (input_root / name).write_bytes(f"clip{index}".encode())
        rows.append({"speaker": "heavy", "path": name, "category": "speech",
                     "original_duration_sec": str(1.0 + index / 10)})
        vec = np.zeros(sim.EMBED_DIM, dtype=np.float32)
        vec[0] = 1.0
        vec[1:4] = rng.normal(0, 0.5, 3)
        vectors[str(input_root / name)] = vec
    table = tmp_path / "lines.tsv"
    with table.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t",
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    centroid = np.zeros(sim.EMBED_DIM, dtype=np.float32)
    centroid[0] = 1.0
    calibration = tmp_path / "calibration.json"
    calibration.write_text(json.dumps({
        "centroids": {"heavy": centroid.tolist()}, "threshold_z": 0.4,
        "cohort": {"heavy": {"mean": 0.0, "std": 0.1}}, "date": "2026-11-25"}))

    def embedder(wavs):
        return np.stack([vectors[str(w)] for w in wavs])

    document = rvc_gate.reference_percentile(
        "heavy", calibration=calibration, table=table, input_root=input_root,
        embedder=embedder, duration=lambda path: 5.0, cache_dir=tmp_path / "cache")
    assert document["clips"] == 40 and document["excluded_centroid"] == 20
    assert document["threshold_z"] == 0.4
    # the 20 longest clips (indices 40..59) built the centroid and are left out
    kept = [vectors[str(input_root / f"sound/vo/heavy_{i:02d}.mp3")] for i in range(40)]
    zs = [float(np.dot(v / np.linalg.norm(v), centroid)) / 0.1 for v in kept]
    assert document["p5"] == pytest.approx(float(np.percentile(zs, 5)), abs=1e-4)


# ---------------------------------------------------------------------------
# sweep
# ---------------------------------------------------------------------------

def test_grid_has_eight_points_in_a_fixed_order():
    points = rvc_sweep.grid_points(pitch=2)
    assert len(points) == 8
    assert points[0] == {"index_rate": 0.5, "protect": 0.2, "rms_mix_rate": 0.25,
                         "pitch": 2, "f0_method": "rmvpe"}
    assert points[-1]["index_rate"] == 0.75 and points[-1]["rms_mix_rate"] == 0.75
    assert len({tuple(sorted(p.items())) for p in points}) == 8


def test_estimate_pitch_rounds_clamps_and_defaults():
    low, high = [np.full(20, 100.0)], [np.full(20, 200.0)]
    assert rvc_sweep.estimate_pitch(high, low) == 4                 # +12 clamped
    assert rvc_sweep.estimate_pitch(low, high) == -4
    assert rvc_sweep.estimate_pitch([np.full(5, 110.0)], [np.full(5, 100.0)]) == 2   # 1.65 -> 2
    assert rvc_sweep.estimate_pitch([np.full(5, 100.0)], [np.full(5, 100.0)]) == 0
    assert rvc_sweep.estimate_pitch([np.zeros(5)], [np.full(5, 100.0)]) == 0         # unvoiced
    assert rvc_sweep.estimate_pitch([], []) == 0
    mixed = [np.array([0.0, np.nan, 220.0, 220.0])]
    assert rvc_sweep.estimate_pitch(mixed, [np.full(4, 110.0)]) == 4


def test_pick_clips_is_deterministic_by_sha256():
    candidates = [(f"ID-{n}", None, None) for n in range(30)]
    first = rvc_sweep.pick_clips(candidates, 5)
    assert first == rvc_sweep.pick_clips(list(reversed(candidates)), 5)
    expected = sorted(f"ID-{n}" for n in range(30))
    expected.sort(key=lambda text: hashlib.sha256(text.encode()).hexdigest())
    assert [c[0] for c in first] == expected[:5]


def point(number, ok_share, z, wer):
    base = {"point": number, "pitch": 1, "f0_method": "rmvpe", "index_rate": 0.5,
            "protect": 0.2, "rms_mix_rate": 0.25}
    results = [{"verdict": "ok", "sim_z": z, "plain_wer": wer}] * round(ok_share * 10)
    results += [{"verdict": "bad", "sim_z": z, "plain_wer": wer}] * (10 - len(results))
    return {**base, **rvc_sweep.summarise_point(results, 10)}


def test_ranking_uses_ok_share_then_z_minus_two_wer():
    a = point(0, 0.9, 1.0, 0.0)
    b = point(1, 0.9, 1.5, 0.2)       # 1.5 - 0.4 = 1.1 > 1.0
    c = point(2, 0.8, 9.0, 0.0)       # best z, but lower ok share
    d = point(3, 0.9, 1.0, 0.0)       # exact tie with a: grid order wins
    assert [p["point"] for p in rvc_sweep.rank_points([a, b, c, d])] == [1, 0, 3, 2]
    assert b["key"][1] == pytest.approx(1.1)


def test_summarise_counts_unconverted_clips_as_failures():
    summary = rvc_sweep.summarise_point(
        [{"verdict": "ok", "sim_z": 1.0, "plain_wer": 0.0}] * 3, 4)
    assert summary["ok_share"] == 0.75 and summary["converted"] == 3
    empty = rvc_sweep.summarise_point([], 4)
    assert empty["ok_share"] == 0.0 and empty["mean_sim_z"] is None


def test_write_params_is_loadable_and_keeps_the_previous_file(tmp_path):
    target = tmp_path / "rvc_params" / "heavy.json"
    assert rvc_sweep.write_params(target, point(0, 1.0, 1.0, 0.0)) is None
    document = json.loads(target.read_text())
    assert document == {"pitch": 1, "f0_method": "rmvpe", "index_rate": 0.5,
                        "protect": 0.2, "rms_mix_rate": 0.25}
    loaded = rvc_batch.load_params("heavy", params_root=target.parent)
    assert (loaded.pitch, loaded.index_rate, loaded.protect, loaded.rms_mix_rate) == (1, 0.5, 0.2, 0.25)
    winner = {**point(1, 1.0, 1.0, 0.0), "index_rate": 0.75}
    previous = rvc_sweep.write_params(target, winner)
    assert json.loads(previous.read_text())["index_rate"] == 0.5
    assert json.loads(target.read_text())["index_rate"] == 0.75


def test_asr_clean_ids_newest_row_wins(tmp_path):
    table = tmp_path / "tts_verify" / "heavy.tsv"
    table.parent.mkdir()
    table.write_text("id\tverdict\nA\tbad\nB\tok\nA\tok\nC\tok\nC\tbad\n", encoding="utf-8")
    assert rvc_sweep.asr_clean_ids("heavy", tmp_path) == {"A", "B"}
    assert rvc_sweep.asr_clean_ids("other", tmp_path) is None


def test_sweep_run_end_to_end_with_fakes(world, capsys):
    # more speech rows so that 6 clips can be chosen; one is ASR-bad, one too short
    extra = []
    for number in range(10):
        extra.append(("heavy", f"sound/vo/heavy_x{number}.mp3", f"X-{number}",
                      "Gyere ide most azonnal", "", "4.0", "LOW",
                      "Gyere ide most azonnal", "speech", "tts"))
    with world["table"].open("a", encoding="utf-8", newline="") as stream:
        csv.writer(stream, delimiter="\t", lineterminator="\n").writerows(extra)
    for row in extra:
        raw = output_path("heavy", row[1], world["tts"])
        raw.write_bytes(b"raw-" + row[2].encode())
    verify = world["state"] / "tts_verify" / "heavy.tsv"
    verify.parent.mkdir()
    verify.write_text("id\tverdict\n" + "".join(
        f"{row[2]}\t{'bad' if row[2] == 'X-0' else 'ok'}\n" for row in extra), encoding="utf-8")
    for row in extra[:5]:                                  # original English clips
        original = world["input"] / row[1]
        original.parent.mkdir(parents=True, exist_ok=True)
        original.write_bytes(b"orig-" + row[2].encode())
    durations = {"heavy_x1": 1.0, "heavy_x2": 12.0}      # outside 2..8 s
    seen = []

    def convert(*, speaker, lines, params_file, out_root, tts_root, input_root, state_root,
                tmp_root, model_root, converter):
        params = json.loads(Path(params_file).read_text())
        rows = list(csv.DictReader(Path(lines).open(encoding="utf-8"), delimiter="\t"))
        seen.append(([r["id"] for r in rows], params))
        assert Path(state_root).parent == Path(tmp_root)        # sidecar never in real state
        for row in rows:
            target = Path(out_root) / speaker / (Path(row["path"]).stem + ".wav")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(params))
        return 0

    def scorer(speaker, files):
        out = {}
        for path in files:
            params = json.loads(Path(path).read_text())
            # lower index_rate and protect score better; rms_mix_rate 0.75 is slightly worse
            out[rvc_gate._key(path)] = (3.0 - 2 * params["index_rate"] - params["protect"]
                                        - 0.1 * params["rms_mix_rate"], "ok")
        return out

    def f0_fn(path):
        return np.full(60, 220.0) if "/input/" in str(path) else np.full(60, 120.0)

    def transcribe(clips):
        return ["Gyere ide most azonnal"] * len(clips)

    code = rvc_sweep.run(
        speaker="heavy", clips=6, lines=world["table"], state_root=world["state"],
        tts_root=world["tts"], input_root=world["input"], tmp_root=world["tmp"],
        convert=convert, transcribe=transcribe, sim_scorer=scorer,
        p5_provider=lambda name: {"p5": -9.0, "threshold_z": 0.4}, f0_fn=f0_fn,
        duration_fn=lambda p: durations.get(Path(p).stem, 4.0), rms_fn=lambda a, b: 0.9)
    assert code == 0
    ids = seen[0][0]
    assert len(ids) == 6 and len(seen) == 8
    assert "X-0" not in ids and "X-1" not in ids and "X-2" not in ids      # ASR-bad, short, long
    assert all(chosen == ids for chosen, _ in seen)                        # same clips per point
    assert {p["pitch"] for _, p in seen} == {4}                            # +12 clamped
    winner = json.loads((world["state"] / "rvc_params" / "heavy.json").read_text())
    assert winner == {"pitch": 4, "f0_method": "rmvpe", "index_rate": 0.5,
                      "protect": 0.2, "rms_mix_rate": 0.25}
    table = list(csv.DictReader((world["state"] / "rvc_sweep" / "heavy.tsv").open(),
                                delimiter="\t"))
    assert len(table) == 8 and table[0]["rank"] == "1" and table[0]["ok_share"] == "1.0000"
    assert not (world["tmp"] / "rvc_sweep" / "heavy").exists()            # temp root cleaned
    assert "winner:" in capsys.readouterr().out


def test_sweep_refuses_a_busy_gpu_for_real_runs(world, capsys):
    code = rvc_sweep.run(speaker="heavy", clips=2, lines=world["table"],
                         state_root=world["state"], tts_root=world["tts"],
                         input_root=world["input"], tmp_root=world["tmp"],
                         duration_fn=lambda p: 4.0, f0_fn=lambda p: np.zeros(3),
                         gpu_sampler=lambda: 17000)
    assert code == 3
    assert "GPU busy, real run not done" in capsys.readouterr().out
    assert not (world["state"] / "rvc_params").exists()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("module", ["pipeline.rvc_gate", "pipeline.rvc_sweep"])
def test_help_runs_without_heavy_imports(module):
    result = subprocess.run([sys.executable, "-m", module, "--speaker", "heavy", "--help"],
                            cwd=REPO, capture_output=True, text=True)
    assert result.returncode == 0 and "--speaker" in result.stdout
