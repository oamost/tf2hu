"""Tests for the IV.3 speaker-similarity scorer (no torch, project venv).

The real embedder is never used: every test injects a fake embedder and a fake
duration probe, so the pure parts (pair construction, centroid, z-norm, EER,
verdicts, cache keys) run in milliseconds on the project venv.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pipeline import speaker_sim as sim  # noqa: E402


def unit(*rows):
    return sim.l2_normalise(np.asarray(rows, dtype=np.float32))


def fake_files(tmp_path, spec):
    """``spec`` is a mapping name -> (content bytes, duration seconds)."""
    written, durations = {}, {}
    for name, (content, seconds) in spec.items():
        path = tmp_path / name
        path.write_bytes(content)
        written[name] = path
        durations[path] = seconds
    return written, durations


# --------------------------------------------------------------------------- #
# cache key
# --------------------------------------------------------------------------- #
def test_cache_key_is_the_file_content_hash(tmp_path):
    first = tmp_path / "a.wav"
    second = tmp_path / "renamed.wav"
    other = tmp_path / "b.wav"
    first.write_bytes(b"same bytes")
    second.write_bytes(b"same bytes")
    other.write_bytes(b"different bytes")

    assert sim.sha256_file(first) == sim.sha256_file(second)
    assert sim.sha256_file(first) != sim.sha256_file(other)
    assert sim.cache_path("abc", tmp_path / "cache") == tmp_path / "cache" / "abc.npy"


def test_embed_skips_short_clips_and_caches_by_content(tmp_path):
    files, durations = fake_files(tmp_path, {
        "a.wav": (b"contents a", 2.0),
        "b.wav": (b"contents b", 0.5),   # too short: skipped
        "c.wav": (b"contents c", 3.0),
    })
    calls = []

    def embedder(paths):
        calls.append(list(paths))
        return np.asarray([[1.0, 0.0], [0.0, 2.0]], dtype=np.float32)

    kept, vectors = sim.embed([files["a.wav"], files["b.wav"], files["c.wav"]],
                              embedder=embedder, duration=durations.get,
                              cache_dir=tmp_path / "cache")
    assert kept == [files["a.wav"], files["c.wav"]]
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)
    assert len(list((tmp_path / "cache").glob("*.npy"))) == 2

    copy = tmp_path / "copy-of-a.wav"
    copy.write_bytes(b"contents a")
    durations[copy] = 2.0
    calls.clear()
    kept, again = sim.embed([copy], embedder=embedder, duration=durations.get,
                            cache_dir=tmp_path / "cache")
    assert calls == []                      # cache hit, embedder untouched
    assert np.allclose(again[0], vectors[0])


def test_embed_duplicate_content_is_embedded_once(tmp_path):
    first = tmp_path / "a.wav"
    second = tmp_path / "copy.wav"
    first.write_bytes(b"identical")
    second.write_bytes(b"identical")
    durations = {first: 2.0, second: 2.0}
    calls = []

    def embedder(paths):
        calls.append(list(paths))
        return np.asarray([[3.0, 4.0]], dtype=np.float32)

    kept, vectors = sim.embed([first, second], embedder=embedder, duration=durations.get,
                              cache_dir=tmp_path / "cache")
    assert kept == [first, second]
    assert len(calls) == 1 and len(calls[0]) == 1
    assert np.allclose(vectors[0], vectors[1])


# --------------------------------------------------------------------------- #
# pair construction
# --------------------------------------------------------------------------- #
def references(tmp_path, counts):
    refs = {}
    for speaker, count in counts.items():
        directory = tmp_path / speaker
        directory.mkdir()
        refs[speaker] = [directory / f"{index:03d}.wav" for index in range(count)]
    return refs


def test_positive_pairs_are_deterministic_and_same_speaker(tmp_path):
    refs = references(tmp_path, {"a": 40, "b": 30, "c": 25})
    first = sim.positive_pairs(refs, seed=7, limit=200)
    second = sim.positive_pairs(refs, seed=7, limit=200)
    assert first == second
    assert len(first) == 200
    for speaker, left, right in first:
        assert left in refs[speaker] and right in refs[speaker]
        assert left != right
    other = sim.positive_pairs(refs, seed=8, limit=200)
    assert other != first


def test_positive_pairs_need_two_clips(tmp_path):
    refs = references(tmp_path, {"lonely": 1, "a": 5})
    pairs = sim.positive_pairs(refs, seed=1, limit=10)
    assert pairs and all(speaker == "a" for speaker, _, _ in pairs)


def test_negative_pairs_are_deterministic_and_cross_speaker(tmp_path):
    refs = references(tmp_path, {"a": 10, "b": 5, "c": 1})
    first = sim.negative_pairs(refs, seed=3, limit=50)
    second = sim.negative_pairs(refs, seed=3, limit=50)
    assert first == second
    assert len(first) == 50
    for speaker, left, right in first:
        assert left in refs[speaker]
        assert right not in refs[speaker]
        assert sum(right in clips for clips in refs.values()) == 1
    assert sim.negative_pairs(refs, seed=4, limit=50) != first
    assert sim.negative_pairs({"only": refs["a"]}, limit=5) == []


# --------------------------------------------------------------------------- #
# centroid
# --------------------------------------------------------------------------- #
def test_centroid_is_the_top_k_mean_by_length():
    vectors = np.eye(25, dtype=np.float32)
    lengths = [float(index) for index in range(25)]     # ascending
    assert np.allclose(sim.centroid(vectors, lengths, k=20),
                       sim.l2_normalise(vectors[5:].mean(axis=0)))


def test_centroid_ties_keep_input_order_and_is_unit_norm():
    vectors = np.eye(25, dtype=np.float32)
    same = sim.centroid(vectors, [1.0] * 25, k=20)
    assert np.allclose(same, sim.l2_normalise(vectors[:20].mean(axis=0)))
    assert np.isclose(np.linalg.norm(same), 1.0)


def test_centroid_rejects_empty_or_mismatched_input():
    with pytest.raises(ValueError):
        sim.centroid(np.zeros((0, 4), dtype=np.float32), [])
    with pytest.raises(ValueError):
        sim.centroid(np.eye(3, dtype=np.float32), [1.0, 2.0])


# --------------------------------------------------------------------------- #
# z-norm
# --------------------------------------------------------------------------- #
def test_z_score_and_std_floor():
    assert sim.z_score(0.8, 0.5, 0.1) == pytest.approx(3.0)
    assert sim.z_score(0.5, 0.5, 0.0) == 0.0
    assert sim.z_score(1.5, 0.5, 0.0) > 1e4      # degenerate cohort: floored, not inf


def test_cohort_stats_are_the_other_speakers_means():
    centroids = {"a": unit([1.0, 0.0, 0.0]), "b": unit([0.8, 0.6, 0.0]),
                 "c": unit([0.0, 1.0, 0.0])}
    clips = {"a": unit([1.0, 0.0, 0.0]), "b": unit([0.8, 0.6, 0.0]),
             "c": unit([0.0, 1.0, 0.0])}
    stats = sim.cohort_stats(centroids, clips)
    # speaker a sees cos(b, a) = 0.8 and cos(c, a) = 0.0
    assert stats["a"]["mean"] == pytest.approx(0.4)
    assert stats["a"]["std"] == pytest.approx(0.4)
    assert stats["a"]["speakers"] == 2
    assert stats["b"]["mean"] == pytest.approx(0.7)   # cos(a, b) = 0.8, cos(c, b) = 0.6


def test_cohort_stats_cap_the_clips_per_speaker():
    centroids = {"a": unit([1.0, 0.0]), "b": unit([1.0, 0.0]), "c": unit([0.0, 1.0])}
    clips = {"a": unit([1.0, 0.0]), "b": unit(*([[1.0, 0.0]] * 2 + [[-1.0, 0.0]] * 8)),
             "c": unit([0.0, 1.0])}
    capped = sim.cohort_stats(centroids, clips, max_clips=2)
    assert capped["a"]["mean"] == pytest.approx(0.5)  # b = 1.0, c = 0.0
    uncapped = sim.cohort_stats(centroids, clips, max_clips=100)
    assert uncapped["a"]["mean"] < capped["a"]["mean"]


# --------------------------------------------------------------------------- #
# EER threshold
# --------------------------------------------------------------------------- #
def test_eer_is_zero_for_separable_distributions():
    eer, threshold = sim.eer_threshold([5.0, 6.0, 7.0], [0.0, 1.0, 2.0])
    assert eer == 0.0
    assert 2.0 <= threshold <= 5.0


def test_eer_is_half_for_identical_distributions():
    eer, _ = sim.eer_threshold([0.0, 1.0, 2.0, 3.0], [0.0, 1.0, 2.0, 3.0])
    assert eer == pytest.approx(0.5)


def test_eer_of_synthetic_normal_scores_is_small_and_balanced():
    rng = np.random.default_rng(2026)
    positive = rng.normal(2.0, 1.0, 500)
    negative = rng.normal(-2.0, 1.0, 500)
    eer, threshold = sim.eer_threshold(positive, negative)
    assert 0.0 < eer < 0.1
    assert -2.0 < threshold < 2.0
    accept = np.mean(negative >= threshold)
    reject = np.mean(positive < threshold)
    assert abs(accept - reject) <= 0.01


def test_eer_needs_both_classes():
    with pytest.raises(ValueError):
        sim.eer_threshold([1.0], [])
    with pytest.raises(ValueError):
        sim.eer_threshold([], [1.0])


# --------------------------------------------------------------------------- #
# verdicts and scoring
# --------------------------------------------------------------------------- #
def test_verdict_logic():
    assert sim.verdict_for(0.4, None, 0.0, 1.0, 1.0) == sim.SHORT
    assert sim.verdict_for(2.0, 1.5, 0.0, 1.0, 1.0) == sim.OK     # z = 1.5
    assert sim.verdict_for(2.0, 1.0, 0.0, 1.0, 1.0) == sim.OK     # z = 1.0, inclusive
    assert sim.verdict_for(2.0, 0.5, 0.0, 1.0, 1.0) == sim.LOW
    with pytest.raises(ValueError):
        sim.verdict_for(2.0, None, 0.0, 1.0, 1.0)


def test_reference_clips_filter_speaker_category_duration_and_missing(tmp_path):
    input_root = tmp_path / "input"
    (input_root / "sound").mkdir(parents=True)
    good = input_root / "sound" / "good.mp3"
    good.write_bytes(b"good")
    (input_root / "sound" / "short.mp3").write_bytes(b"short")
    rows = [
        {"speaker": "heavy", "category": "speech", "path": "sound/good.mp3",
         "original_duration_sec": "2.5"},
        {"speaker": "heavy", "category": "speech", "path": "sound/short.mp3",
         "original_duration_sec": "0.4"},
        {"speaker": "heavy", "category": "nonspeech", "path": "sound/good.mp3",
         "original_duration_sec": "2.5"},
        {"speaker": "scout", "category": "speech", "path": "sound/good.mp3",
         "original_duration_sec": "2.5"},
        {"speaker": "heavy", "category": "speech", "path": "sound/missing.mp3",
         "original_duration_sec": "2.5"},
    ]
    references = sim.reference_clips(rows, ["heavy"], input_root=input_root)
    assert references == {"heavy": [(good, 2.5)]}


def test_score_writes_the_tsv_with_ok_low_and_short(tmp_path):
    clips = tmp_path / "clips"
    clips.mkdir()
    ok, low, short = clips / "ok.wav", clips / "low.wav", clips / "short.wav"
    ok.write_bytes(b"ok clip")
    low.write_bytes(b"low clip")
    short.write_bytes(b"short clip")
    durations = {ok: 2.0, low: 2.0, short: 0.4}
    vectors = {ok: np.asarray([1.0, 0.0, 0.0], dtype=np.float32),
               low: np.asarray([0.0, 1.0, 0.0], dtype=np.float32)}

    def embedder(paths):
        return np.stack([vectors[path] for path in paths])

    calibration = tmp_path / "calibration.json"
    calibration.write_text(json.dumps({
        "model": sim.MODEL_ID, "threshold_z": 0.5,
        "centroids": {"heavy": [1.0, 0.0, 0.0]},
        "cohort": {"heavy": {"mean": 0.0, "std": 1.0, "speakers": 16}},
    }), encoding="utf-8")

    out = tmp_path / "scores.tsv"
    rows = sim.score("heavy", clips, calibration=calibration, out=out,
                     embedder=embedder, duration=durations.get,
                     cache_dir=tmp_path / "cache")
    assert [(Path(row[0]).name, row[3]) for row in rows] == [
        ("low.wav", sim.LOW), ("ok.wav", sim.OK), ("short.wav", sim.SHORT)]
    assert rows[0][1] == pytest.approx(0.0) and rows[0][2] == pytest.approx(0.0)
    assert rows[1][1] == pytest.approx(1.0) and rows[1][2] == pytest.approx(1.0)

    with out.open(encoding="utf-8", newline="") as stream:
        table = list(csv.reader(stream, delimiter="\t"))
    assert table[0] == ["path", "cos", "z", "verdict"]
    assert table[3][1:] == ["", "", sim.SHORT]
    assert table[2][3] == sim.OK
    with pytest.raises(KeyError):
        sim.score("medic", clips, calibration=calibration, embedder=embedder,
                  duration=durations.get, cache_dir=tmp_path / "cache")


def test_pilot_clips_only_lists_existing_wavs(tmp_path):
    table = tmp_path / "lines.tsv"
    table.write_text("speaker\tpath\nheavy\tsound/vo/one.mp3\nheavy\tsound/vo/two.mp3\n"
                     "scout\tsound/vo/one.mp3\n", encoding="utf-8")
    tts = tmp_path / "tts"
    (tts / "heavy").mkdir(parents=True)
    (tts / "heavy" / "one.wav").write_bytes(b"x")
    assert sim.pilot_clips("heavy", table=table, tts_root=tts) == [tts / "heavy" / "one.wav"]
    assert sim.pilot_clips("scout", table=table, tts_root=tts) == []
