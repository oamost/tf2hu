"""ReDimNet2+ (b6) speaker embeddings and the ECAPA comparison (meters-02).

The IV.3 gate currently uses ECAPA-TDNN (``pipeline.speaker_sim``).  This module
adds a second, stronger speaker embedder from the same family of local models
(``lab260/redimnet2-plus``, b6 preset, Apache-2.0 weights) and a hermetic
comparison of the two on *exactly the same* reference clips and pair lists, so
the decision "adopt ReDimNet2+ or keep ECAPA" rests on numbers.

Why the b6 preset is spelled out here
-------------------------------------
The upstream Hugging Face checkpoint is a plain FSDP ``state_dict`` without the
``model_config`` payload that the upstream loader uses, so the architecture is
rebuilt from the vendored ``ReDimNet2Wrap`` with the published b6 preset
(``C=64``, ``out_channels=224``, ``feat_type="tf"``, six stages, ASTP pooling,
192-d embedding) and the weights are loaded strictly.  Any architecture drift
therefore fails loudly instead of silently producing garbage embeddings.

Frontend
--------
``ReDimNet2Wrap.forward`` expects a mel spectrogram ``[B, F, T]``; the waveform
frontend lives in ``model.spec`` (``TFMelBanks``, 72 mels, n_fft 512, hop 160)
and is applied here: waveform ``[B, T]`` -> spec ``[B, F, T]`` -> embedding.

Cache
-----
ReDimNet embeddings live under ``state/sim_cache_redimnet/<sha256>.npy`` so the
ECAPA cache (``state/sim_cache``) stays untouched and both can be recomputed
independently.  :func:`pipeline.speaker_sim.embed` does the caching.

CLI (run with ``thirdparty/gate_env/bin/python``)::

    python -m pipeline.speaker_embed_redimnet compare [--out PATH]
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path

import numpy as np

from common import paths
from pipeline import speaker_sim as sim
from run import gate_env

CACHE_DIR = paths.STATE / "sim_cache_redimnet"
COMPARE_NAME = "redimnet_compare.json"
SHORT_SECONDS = 2.0
SHOUT_TAG = "[shouting]"
HARDEST = 3
ECAPA_LABEL = "ECAPA-TDNN"
REDIMNET_LABEL = "ReDimNet2+ b6"

# Published b6 preset of the upstream ASV package (model_name="b6"); the
# pretrained config additionally sets feat_type="tf" and causal="none".
B6_PRESET = {
    "C": 64,
    "out_channels": 224,
    "feat_type": "tf",
    "causal": "none",
    "return_2d_output": True,
    "stages_setup": [
        ((1, 1), 3, 3, [(3, 3)], 64),
        ((2, 1), 4, 2, [(3, 3)], 64),
        ((1, 2), 5, 2, [(3, 3)], 48),
        ((2, 1), 5, 1, [(3, 3)], 48),
        ((1, 2), 4, 0.75, [(3, 3)], 32),
        ((2, 1), 3, 0.5, [(3, 3)], 24),
    ],
}

PREFIXES = ("_orig_mod.", "module.")


def _strip_prefixes(state_dict):
    """Drop the FSDP/DDP wrappers from the state-dict keys."""
    stripped = {}
    for key, value in state_dict.items():
        changed = True
        while changed:
            changed = False
            for prefix in PREFIXES:
                if key.startswith(prefix):
                    key = key[len(prefix):]
                    changed = True
        stripped[key] = value
    return stripped


def _model_state_dict(state_dict):
    """Keys of the pinned checkpoint that belong to the vendored ReDimNet2Wrap.

    The released file is the state dict of the upstream ASV wrapper, so the
    encoder lives under ``encoder.model.``; ``classifier.*`` is the discarded
    1000-class head and ``encoder.spec_frontend.*`` repeats the mel frontend
    buffers that ``encoder.model.spec.*`` already carries.  A plain (already
    unwrapped) state dict passes through unchanged.
    """
    cleaned = {}
    for key, value in _strip_prefixes(state_dict).items():
        if key.startswith("classifier.") or key.startswith("encoder.spec_frontend."):
            continue
        if key.startswith("encoder.model."):
            key = key[len("encoder.model."):]
        cleaned[key] = value
    return cleaned


def load_model(threads: int = 6):
    """The vendored ReDimNet2Wrap (b6) with the pinned weights, eval, CPU."""
    import torch
    from pipeline.redimnet2_vendor.redimnet2 import ReDimNet2Wrap

    torch.set_num_threads(max(1, int(threads)))
    weight = gate_env.redimnet2_model()
    model = ReDimNet2Wrap(**B6_PRESET)
    payload = torch.load(str(weight), map_location="cpu", weights_only=True)
    state = payload.get("state_dict", payload) if isinstance(payload, dict) else payload
    model.load_state_dict(_model_state_dict(state), strict=True)
    model.eval()
    return model


def redimnet_embedder(threads: int = 6, batch_size: int = 8):
    """Callable ``embedder(paths) -> (n, 192) float32`` backed by ReDimNet2+.

    Like :func:`pipeline.speaker_sim.speechbrain_embedder` it decodes and
    resamples the clips itself; the returned vectors are not normalised here
    (``speaker_sim.embed`` L2-normalises them before caching).
    """
    import torch

    model = load_model(threads)

    def embedder(wav_paths) -> np.ndarray:
        outputs = []
        with torch.no_grad():
            for start in range(0, len(wav_paths), batch_size):
                chunk = [sim.read_audio(path) for path in wav_paths[start:start + batch_size]]
                longest = max(len(samples) for samples in chunk)
                wavs = torch.zeros(len(chunk), longest, dtype=torch.float32)
                for row, samples in enumerate(chunk):
                    wavs[row, :len(samples)] = torch.from_numpy(samples)
                encoded = model(model.spec(wavs))
                outputs.append(encoded.cpu().numpy().astype(np.float32))
        if not outputs:
            return np.zeros((0, sim.EMBED_DIM), dtype=np.float32)
        return np.concatenate(outputs, axis=0)

    return embedder


# --------------------------------------------------------------------------- #
# comparison (pure)
# --------------------------------------------------------------------------- #
def _score_pairs(pairs, matrix, row_of, stats):
    """Raw cosines and cohort z-scores of the pairs both clips are kept for."""
    cosines, zs, used = [], [], []
    for speaker, first, second in pairs:
        row_a, row_b = row_of.get(first[0]), row_of.get(second[0])
        if row_a is None or row_b is None:
            continue
        value = sim.cosine(matrix[row_a], matrix[row_b])
        cosines.append(value)
        zs.append(sim.z_score(value, stats[speaker]["mean"], stats[speaker]["std"]))
        used.append((speaker, first, second))
    return cosines, zs, used


def _eer(positive, negative):
    if not positive or not negative:
        return None
    eer, threshold = sim.eer_threshold(positive, negative)
    return {"eer": float(eer), "threshold": float(threshold), "pairs": len(positive),
            "counter_pairs": len(negative)}


def _model_summary(kept, matrix, references, positives, negatives, *,
                   shouting=frozenset(), short_seconds: float = SHORT_SECONDS,
                   cohort_clips: int = sim.COHORT_CLIPS, hardest: int = HARDEST):
    """All comparison numbers of one model on the shared pair lists."""
    row_of = {path: row for row, path in enumerate(kept)}
    vectors, lengths = {}, {}
    for speaker in sorted(references):
        rows = [(row_of[path], seconds) for path, seconds in references[speaker]
                if path in row_of]
        if not rows:
            continue
        vectors[speaker] = matrix[[row for row, _ in rows]]
        lengths[speaker] = [seconds for _, seconds in rows]
    if len(vectors) < 2:
        raise ValueError("comparison needs at least two speakers with kept clips")
    centroids = {speaker: sim.centroid(vectors[speaker], lengths[speaker])
                 for speaker in sorted(vectors)}
    stats = sim.cohort_stats(centroids, vectors, max_clips=cohort_clips)

    same_cos, same_z, used_pos = _score_pairs(positives, matrix, row_of, stats)
    diff_cos, diff_z, used_neg = _score_pairs(negatives, matrix, row_of, stats)
    summary = {
        "clips": int(len(kept)),
        "speakers": len(centroids),
        "scored_positive_pairs": len(used_pos),
        "scored_negative_pairs": len(used_neg),
        "same_mean_cos": float(np.mean(same_cos)) if same_cos else None,
        "same_mean_z": float(np.mean(same_z)) if same_z else None,
        "different_mean_cos": float(np.mean(diff_cos)) if diff_cos else None,
        "different_mean_z": float(np.mean(diff_z)) if diff_z else None,
        "raw": _eer(same_cos, diff_cos),
        "z": _eer(same_z, diff_z),
    }

    short_pos = [pair for pair in used_pos
                 if pair[1][1] < short_seconds and pair[2][1] < short_seconds]
    short_neg = [pair for pair in used_neg
                 if pair[1][1] < short_seconds and pair[2][1] < short_seconds]
    short = _eer([sim.cosine(matrix[row_of[p[1][0]]], matrix[row_of[p[2][0]]])
                  for p in short_pos],
                 [sim.cosine(matrix[row_of[p[1][0]]], matrix[row_of[p[2][0]]])
                  for p in short_neg])
    summary["short"] = {**short, "limit_seconds": short_seconds} if short else None

    shout_pos = [pair for pair in used_pos
                 if pair[1][0] in shouting and pair[2][0] in shouting]
    shout_neg = [pair for pair in used_neg
                 if pair[1][0] in shouting and pair[2][0] in shouting]
    shout = _eer([sim.cosine(matrix[row_of[p[1][0]]], matrix[row_of[p[2][0]]])
                  for p in shout_pos],
                 [sim.cosine(matrix[row_of[p[1][0]]], matrix[row_of[p[2][0]]])
                  for p in shout_neg])
    summary["shouted"] = {**shout, "limit_pairs": len(shout_pos)} if shout else None

    links = []
    speakers = sorted(centroids)
    for first_index, first in enumerate(speakers):
        for second in speakers[first_index + 1:]:
            links.append({"a": first, "b": second,
                          "mean_cos": sim.cosine(centroids[first], centroids[second])})
    links.sort(key=lambda link: link["mean_cos"], reverse=True)
    summary["hardest_pairs"] = links[:hardest]
    return summary


def compare_models(embeddings_by_model, references, positives, negatives, *,
                   shouting=(), short_seconds: float = SHORT_SECONDS,
                   cohort_clips: int = sim.COHORT_CLIPS, hardest: int = HARDEST):
    """EER and cosine statistics of every model on the same pair lists.

    ``embeddings_by_model`` maps a model name to ``(kept_paths, matrix)`` as
    returned by :func:`pipeline.speaker_sim.embed`; ``references`` is the same
    ``{speaker: [(path, seconds)]}`` mapping both models were embedded from.
    Nothing is read or written here, so the function is unit-testable.
    """
    return {name: _model_summary(kept, np.asarray(matrix, dtype=np.float32), references,
                                 positives, negatives, shouting=frozenset(shouting),
                                 short_seconds=short_seconds, cohort_clips=cohort_clips,
                                 hardest=hardest)
            for name, (kept, matrix) in sorted(embeddings_by_model.items())}


def shouting_paths(rows, *, input_root=None) -> frozenset:
    """Reference paths whose TTS text carries the ``[shouting]`` tag."""
    base = Path(input_root) if input_root is not None else paths.INPUT
    return frozenset(base / row["path"] for row in rows
                     if SHOUT_TAG in (row.get("tts_text") or ""))


def _resolve_cache_dirs(cache_dir, redimnet_cache_dir):
    """``(ecapa_cache, redimnet_cache)`` with explicit defaults, never the same directory.

    ``speaker_sim.embed(cache_dir=None)`` falls back to the ECAPA cache, so passing ``None`` through
    for ReDimNet2 would silently read ECAPA vectors for both models.
    """
    ecapa = Path(cache_dir) if cache_dir is not None else paths.STATE / "sim_cache"
    redimnet = Path(redimnet_cache_dir) if redimnet_cache_dir is not None else CACHE_DIR
    if ecapa == redimnet:
        raise ValueError(f"both models would share one embedding cache: {ecapa}")
    return ecapa, redimnet


def compare(*, table=None, models_root=None, input_root=None, cache_dir=None,
            redimnet_cache_dir=None, seed: int = sim.SEED, limit: int = sim.PAIR_LIMIT,
            threads: int = 6, duration=None, out=None, today=None) -> dict:
    """Embed every reference clip with both models and write the comparison JSON."""
    ecapa_cache, redimnet_cache = _resolve_cache_dirs(cache_dir, redimnet_cache_dir)
    speakers = sim.speaker_models(models_root)
    references = sim.reference_clips(sim.read_rows(table), speakers, input_root=input_root)
    flat = [path for speaker in sorted(references) for path, _ in references[speaker]]

    kept_ecapa, matrix_ecapa = sim.embed(flat, duration=duration, cache_dir=ecapa_cache)
    # The lambda defers building the ReDimNet2 model until a cache miss really
    # needs it, so a fully cached re-run stays fast (and torch-free imports).
    kept_redimnet, matrix_redimnet = sim.embed(
        flat, embedder=lambda paths: redimnet_embedder(threads=threads)(paths),
        duration=duration, cache_dir=redimnet_cache)

    shared = set(kept_ecapa) & set(kept_redimnet)
    kept_references = {speaker: [clip for clip in clips if clip[0] in shared]
                       for speaker, clips in sorted(references.items())}
    kept_references = {speaker: clips for speaker, clips in kept_references.items() if clips}
    positives = sim.positive_pairs(kept_references, seed=seed, limit=limit)
    negatives = sim.negative_pairs(kept_references, seed=seed, limit=limit)

    rows = sim.read_rows(table)
    shouting = shouting_paths(rows, input_root=input_root)
    models = compare_models(
        {ECAPA_LABEL: (kept_ecapa, matrix_ecapa),
         REDIMNET_LABEL: (kept_redimnet, matrix_redimnet)},
        kept_references, positives, negatives, shouting=shouting)
    document = {
        "date": (today or datetime.date.today()).isoformat(),
        "seed": seed,
        "pair_limit": limit,
        "short_seconds": SHORT_SECONDS,
        "ecapa_cache": str(ecapa_cache),
        "redimnet_cache": str(redimnet_cache),
        "redimnet_model": {
            "id": gate_env.REDIMNET2_ID,
            "revision": gate_env.REDIMNET2_REVISION,
            "preset": "b6",
            "sha256": gate_env.REDIMNET2_SHA256,
        },
        "counts": {
            "reference_clips": len(flat),
            "ecapa_kept": len(kept_ecapa),
            "redimnet_kept": len(kept_redimnet),
            "shared_clips": len(shared),
            "speakers": len(kept_references),
            "positive_pairs": len(positives),
            "negative_pairs": len(negatives),
            "shouting_reference_clips": sum(1 for path in shared if path in shouting),
        },
        "models": models,
    }
    target = Path(out) if out is not None else paths.STATE / "review" / COMPARE_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_suffix(".json.tmp")
    staging.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    staging.replace(target)
    return document


def _report(document: dict) -> None:
    print(f"date={document['date']} seed={document['seed']} "
          f"limit={document['pair_limit']}")
    counts = document["counts"]
    print(f"clips: {counts['shared_clips']}/{counts['reference_clips']} shared, "
          f"{counts['speakers']} speakers, {counts['positive_pairs']} positive / "
          f"{counts['negative_pairs']} negative pairs, "
          f"{counts['shouting_reference_clips']} shouting refs")
    print(f"{'model':<16}{'EER raw':>9}{'EER z':>9}{'short EER':>11}{'shout EER':>11}"
          f"{'same cos':>10}{'diff cos':>10}")
    for name, model in document["models"].items():
        raw = model["raw"]["eer"] if model["raw"] else float("nan")
        z = model["z"]["eer"] if model["z"] else float("nan")
        short = model["short"]["eer"] if model["short"] else float("nan")
        shout = model["shouted"]["eer"] if model["shouted"] else float("nan")
        same = model["same_mean_cos"] if model["same_mean_cos"] is not None else float("nan")
        diff = model["different_mean_cos"] if model["different_mean_cos"] is not None else float("nan")
        print(f"{name:<16}{raw:>9.4f}{z:>9.4f}{short:>11.4f}{shout:>11.4f}"
              f"{same:>10.4f}{diff:>10.4f}")
    for name, model in document["models"].items():
        hardest = ", ".join(f"{link['a']}/{link['b']}={link['mean_cos']:.3f}"
                            for link in model["hardest_pairs"])
        print(f"hardest {name}: {hardest}")
    if any(model["short"] is None for model in document["models"].values()):
        print("short-clip EER: too few pairs with both clips below "
              f"{document['short_seconds']} s")
    if any(model["shouted"] is None for model in document["models"].values()):
        print("shouted EER: too few pairs with both clips tagged " + SHOUT_TAG)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    compare_parser = sub.add_parser("compare", help="ECAPA vs ReDimNet2+ on the same pairs")
    compare_parser.add_argument("--table", help="lines table (default: state/lines.tsv)")
    compare_parser.add_argument("--out",
                                help=f"output JSON (default: state/review/{COMPARE_NAME})")
    compare_parser.add_argument("--limit", type=int, default=sim.PAIR_LIMIT)
    compare_parser.add_argument("--seed", type=int, default=sim.SEED)
    compare_parser.add_argument("--threads", type=int, default=6)

    args = parser.parse_args(argv)
    document = compare(table=args.table, out=args.out, limit=args.limit,
                       seed=args.seed, threads=args.threads)
    _report(document)
    return 0


if __name__ == "__main__":
    sys.exit(main())
