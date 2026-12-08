"""Tests for the ReDimNet2+ embedder and the ECAPA comparison (hermetic, no torch).

The real model and the real embedder are never touched: the cache/frontend
pieces are exercised through ``speaker_sim.embed`` with a fake embedder, and the
comparison runs on synthetic embedding matrices, so the suite needs only the
project venv (numpy).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from pipeline import speaker_embed_redimnet as rd  # noqa: E402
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


def references_for(count=4, clips=4, seconds=1.5):
    """A ``{speaker: [(path, seconds)]}`` mapping with fake (non-existing) paths."""
    return {f"spk{index}": [(Path(f"/fake/spk{index}_{clip}.wav"), seconds + 0.1 * clip)
                            for clip in range(clips)]
            for index in range(count)}


def flat(references):
    return [path for speaker in sorted(references) for path, _ in references[speaker]]


def separated_matrix(references, dim=6, seed=7):
    """One-hot-ish cluster per speaker: same-speaker cosines ~1, cross ~0."""
    rng = np.random.default_rng(seed)
    speakers = sorted(references)
    rows = []
    for speaker in speakers:
        centre = np.zeros(dim, dtype=np.float32)
        centre[speakers.index(speaker) % dim] = 1.0
        for _ in references[speaker]:
            rows.append(centre + 0.01 * rng.standard_normal(dim).astype(np.float32))
    return sim.l2_normalise(np.asarray(rows, dtype=np.float32))


def overlapping_matrix(references, dim=6, seed=11):
    """Every clip is an independent random direction: the two classes coincide."""
    rng = np.random.default_rng(seed)
    count = sum(len(clips) for clips in references.values())
    return sim.l2_normalise(rng.standard_normal((count, dim)).astype(np.float32))


# --------------------------------------------------------------------------- #
# configuration and state-dict surgery
# --------------------------------------------------------------------------- #
def test_cache_dir_belongs_to_the_redimnet_cache():
    assert rd.CACHE_DIR == paths.STATE / "sim_cache_redimnet"
    assert rd.CACHE_DIR != paths.STATE / "sim_cache"   # ECAPA cache stays untouched


def test_default_cache_dirs_are_separate_and_never_shared(tmp_path):
    # Regression: redimnet_cache_dir=None used to fall through to speaker_sim.embed(cache_dir=None),
    # i.e. the ECAPA cache, so both models silently produced identical numbers.
    ecapa, redimnet = rd._resolve_cache_dirs(None, None)
    assert ecapa == paths.STATE / "sim_cache"
    assert redimnet == rd.CACHE_DIR
    assert ecapa != redimnet
    given = rd._resolve_cache_dirs(tmp_path / "a", tmp_path / "b")
    assert given == (tmp_path / "a", tmp_path / "b")
    with pytest.raises(ValueError):
        rd._resolve_cache_dirs(tmp_path / "same", tmp_path / "same")


def test_b6_preset_matches_the_released_checkpoint_shape():
    preset = rd.B6_PRESET
    assert preset["C"] == 64
    assert preset["out_channels"] == 224
    assert preset["feat_type"] == "tf"
    assert preset["causal"] == "none"
    assert preset["return_2d_output"] is True
    assert len(preset["stages_setup"]) == 6
    freq_stride = 1
    channels = preset["C"]
    for (stride, *_rest) in preset["stages_setup"]:
        freq_stride *= stride[0]
        channels *= stride[0]
    assert 72 // freq_stride == 9          # 9 * 224 = the checkpoint's 2016 pool input
    assert channels == 512                 # the checkpoint's 512-channel 2D head input


def test_state_dict_prefixes_are_stripped_and_the_head_dropped():
    state = {
        "_orig_mod.module.backbone.stem.0.weight": np.zeros(1),
        "module.encoder.model.backbone.head.weight": np.zeros(2),
        "encoder.model.bn.weight": np.zeros(3),
        "encoder.spec_frontend.torchfbank.2.melbanks_pt": np.zeros(4),
        "classifier.head.weight": np.zeros(5),
        "linear.bias": np.zeros(6),
    }
    cleaned = rd._model_state_dict(state)
    assert sorted(cleaned) == ["backbone.head.weight", "backbone.stem.0.weight",
                               "bn.weight", "linear.bias"]
    # a plain (unwrapped) state dict passes through unchanged
    plain = {"backbone.stem.0.weight": np.zeros(1)}
    assert rd._model_state_dict(plain) == plain


def test_embed_uses_the_given_cache_and_skips_short_clips(tmp_path):
    files, durations = fake_files(tmp_path, {
        "a.wav": (b"contents a", 2.0),
        "b.wav": (b"contents b", 0.5),   # too short: skipped
        "c.wav": (b"contents c", 3.0),
    })
    cache_dir = tmp_path / "sim_cache_redimnet"
    kept, vectors = sim.embed([files["a.wav"], files["b.wav"], files["c.wav"]],
                             embedder=lambda paths: np.asarray([[1.0, 0.0], [0.0, 2.0]],
                                                               dtype=np.float32),
                             duration=durations.get, cache_dir=cache_dir)
    assert kept == [files["a.wav"], files["c.wav"]]
    assert vectors.shape == (2, 2)
    assert len(list(cache_dir.glob("*.npy"))) == 2


# --------------------------------------------------------------------------- #
# comparison
# --------------------------------------------------------------------------- #
def test_compare_models_separated_and_overlapping_eer():
    references = references_for()
    positives = sim.positive_pairs(references, limit=200)
    negatives = sim.negative_pairs(references, limit=200)
    models = rd.compare_models(
        {"separated": (flat(references), separated_matrix(references)),
         "overlapping": (flat(references), overlapping_matrix(references))},
        references, positives, negatives)
    separated, overlapping = models["separated"], models["overlapping"]
    assert separated["raw"]["eer"] < 0.05
    assert separated["z"]["eer"] < 0.05
    assert separated["same_mean_cos"] > 0.99
    assert abs(separated["different_mean_cos"]) < 0.1
    assert 0.3 <= overlapping["raw"]["eer"] <= 0.7
    assert 0.3 <= overlapping["z"]["eer"] <= 0.7
    # a well-separated model ranks the speaker pairs by cosine, hardest first
    hardest = separated["hardest_pairs"]
    assert len(hardest) == rd.HARDEST
    assert [link["mean_cos"] for link in hardest] == sorted(
        (link["mean_cos"] for link in hardest), reverse=True)


def test_compare_models_short_and_shouted_subsets_are_optional():
    references = references_for(seconds=3.0)
    every_clip = flat(references)
    model = (every_clip, separated_matrix(references))
    positives = sim.positive_pairs(references, limit=100)
    negatives = sim.negative_pairs(references, limit=100)
    long_only = rd.compare_models({"m": model}, references, positives, negatives)
    assert long_only["m"]["short"] is None          # no pair below 2.0 s
    assert long_only["m"]["shouted"] is None        # nothing tagged

    short_references = references_for(seconds=1.2)
    short_clips = flat(short_references)
    short_pos = sim.positive_pairs(short_references, limit=100)
    short_neg = sim.negative_pairs(short_references, limit=100)
    summary = rd.compare_models({"m": (short_clips, separated_matrix(short_references))},
                                short_references, short_pos, short_neg,
                                shouting=short_clips)["m"]
    assert summary["short"]["eer"] < 0.05
    assert summary["short"]["limit_seconds"] == 2.0
    assert summary["shouted"]["eer"] < 0.05
    assert summary["shouted"]["limit_pairs"] == len(short_pos)


def test_compare_models_needs_two_speakers():
    references = references_for(count=1)
    pairs = []
    with pytest.raises(ValueError):
        rd.compare_models({"m": (flat(references), separated_matrix(references))},
                          references, pairs, pairs)


def test_shouting_paths_reads_the_tts_text_tag(tmp_path):
    rows = [
        {"path": "a.mp3", "tts_text": "[shouting] Hát mit tetszik?"},
        {"path": "b.mp3", "tts_text": "Nyugodt sor."},
        {"path": "c.mp3", "tts_text": "[shouting] Hé, te!"},
        {"path": "d.mp3", "tts_text": None},
    ]
    tagged = rd.shouting_paths(rows, input_root=tmp_path)
    assert tagged == frozenset({tmp_path / "a.mp3", tmp_path / "c.mp3"})


def test_report_prints_a_compact_table(capsys):
    references = references_for()
    document = {
        "date": "2026-12-08",
        "seed": sim.SEED,
        "pair_limit": 100,
        "short_seconds": rd.SHORT_SECONDS,
        "counts": {"shared_clips": 16, "reference_clips": 16, "speakers": 4,
                   "positive_pairs": 100, "negative_pairs": 100,
                   "shouting_reference_clips": 0},
        "models": rd.compare_models(
            {"ECAPA-TDNN": (flat(references), separated_matrix(references)),
             "ReDimNet2+ b6": (flat(references), overlapping_matrix(references))},
            references, sim.positive_pairs(references, limit=100),
            sim.negative_pairs(references, limit=100)),
    }
    rd._report(document)
    out = capsys.readouterr().out
    assert "ECAPA-TDNN" in out and "ReDimNet2+ b6" in out
    assert "EER raw" in out and "hardest ECAPA-TDNN:" in out
    assert "shouted EER" in out


def test_compare_writes_the_json_and_reports(tmp_path, capsys):
    """End-to-end ``compare`` with both caches already populated by fake vectors."""
    input_root = tmp_path / "input"
    input_root.mkdir()
    references = references_for()
    rows = []
    for speaker in sorted(references):
        for index, (_, seconds) in enumerate(references[speaker]):
            relative = f"{speaker}/{index}.wav"
            target = input_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(f"{speaker}-{index}".encode())
            rows.append({"speaker": speaker, "path": relative, "category": "speech",
                         "original_duration_sec": str(seconds), "tts_text": "[shouting]"})
    table = tmp_path / "lines.tsv"
    columns = ["speaker", "path", "category", "original_duration_sec", "tts_text"]
    table.write_text("\t".join(columns) + "\n" + "\n".join(
        "\t".join(row[column] for column in columns) for row in rows) + "\n",
        encoding="utf-8")
    models_root = tmp_path / "models"
    for speaker in sorted(references):
        (models_root / speaker).mkdir(parents=True)

    ecapa_cache = tmp_path / "cache_ecapa"
    redimnet_cache = tmp_path / "cache_redimnet"
    ecapa_cache.mkdir()
    redimnet_cache.mkdir()
    input_references = {speaker: [(input_root / f"{speaker}/{index}.wav", seconds)
                                  for index, (_, seconds) in enumerate(clips)]
                        for speaker, clips in references.items()}
    flat_paths = flat(input_references)
    for path, vector in zip(flat_paths, separated_matrix(references)):
        np.save(sim.cache_path(sim.sha256_file(path), ecapa_cache), vector)
    for path, vector in zip(flat_paths, overlapping_matrix(references)):
        np.save(sim.cache_path(sim.sha256_file(path), redimnet_cache), vector)

    document = rd.compare(table=table, models_root=models_root, input_root=input_root,
                          cache_dir=ecapa_cache, redimnet_cache_dir=redimnet_cache,
                          limit=100, duration=lambda path: 1.5,
                          out=tmp_path / "report.json")
    written = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert written["counts"]["shared_clips"] == 16
    assert written["counts"]["speakers"] == 4
    assert written["models"]["ECAPA-TDNN"]["raw"]["eer"] < 0.05
    assert written["redimnet_model"]["preset"] == "b6"
    assert document["models"]["ReDimNet2+ b6"]["raw"]["eer"] >= 0.3
    assert "shouted" in written["models"]["ECAPA-TDNN"]


# --------------------------------------------------------------------------- #
# the vendored tree stays free of the upstream ``asv`` imports
# --------------------------------------------------------------------------- #
def test_vendored_tree_has_no_asv_imports():
    vendor = REPO / "pipeline" / "redimnet2_vendor"
    files = sorted(vendor.rglob("*.py"))
    assert files, "vendored ReDimNet2 tree is missing"
    offenders = []
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith(("import asv", "from asv")) or "asv.models" in stripped:
                offenders.append(f"{path.relative_to(REPO)}:{number}")
    assert offenders == []
