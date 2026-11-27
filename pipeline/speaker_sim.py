"""Speaker-similarity scorer with automatic calibration (README IV.3).

The IV.3 quality gate needs a number that says whether an RVC-converted Hungarian
clip still sounds like the character.  The scorer is a pretrained speaker
embedding model (``speechbrain/spkrec-ecapa-voxceleb``: ECAPA-TDNN, Apache-2.0,
16 kHz mono input, 192-dimensional embeddings) plus a *calibrated* decision
threshold.

Why the threshold is never an absolute cosine
---------------------------------------------
The reference embeddings come from the original English clips, the scored clips
are Hungarian TTS output converted by RVC.  Cosine similarity between two
embeddings of the same speaker drops when the language, the recording chain and
the prosody change, and the size of that drop depends on the speaker.  A fixed
absolute cosine threshold would therefore reject whole speakers (or accept
everything) for reasons unrelated to model quality.  Two corrections are used:

* z-normalisation against a *cohort*: every speaker gets the mean/std of the
  other speakers' scores against that speaker's reference centroid, so a
  speaker whose voice is close to the cohort average is judged on its own scale;
* the threshold itself is the equal-error-rate point of the calibrated
  same-speaker/different-speaker score distributions, not a hand-picked number.

Cross-language domain gap
-------------------------
Even z-normalised, English references and Hungarian clips are different
domains, so the calibration is *not* a guarantee: the calibration output
therefore reports the mean z of the pilot TTS clips (``state/pilot/lines.tsv``,
wavs under ``tts/<speaker>``) as a domain-gap sanity value whenever those clips
exist.  A pilot mean z far below the same-speaker calibration mean means the
converted clips are being penalised for the language change, not for the voice.

Reference centroid
------------------
A speaker's reference set can contain hundreds of clips of very different
length; short clips give noisy embeddings.  The centroid is the top-k mean of
the speaker's clip embeddings by clip length (k=20), L2-normalised, so a long
scene line does not drown the short combat barks.

Cache
-----
Embeddings are cached per file *content*: ``state/sim_cache/<sha256>.npy`` holds
the L2-normalised vector, so a renamed or re-copied identical clip reuses its
entry and a re-run after a crash only embeds what is missing.

CLI (run with ``thirdparty/gate_env/bin/python``)::

    python -m pipeline.speaker_sim calibrate [--out PATH] [--limit N]
    python -m pipeline.speaker_sim score --speaker heavy --dir converted/heavy [--out TSV]

The gate is CPU-only by default (``--threads``, default 4) because it runs next
to a full TTS job on the shared GPU/machine.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import math
import random
import sys
from pathlib import Path

import numpy as np

from common import paths
from run import gate_env

MODEL_ID = gate_env.MODEL_ID
MODEL_REVISION = gate_env.MODEL_REVISION
SAMPLE_RATE = 16_000
EMBED_DIM = 192
MIN_SECONDS = 1.0
TOPK = 20
PAIR_LIMIT = 20_000
COHORT_CLIPS = 200
SEED = 20261125
THREADS = 4
STD_FLOOR = 1e-6
OK, LOW, SHORT = "ok", "low", "short"
CALIBRATION_NAME = "calibration.json"


# --------------------------------------------------------------------------- #
# small numeric helpers
# --------------------------------------------------------------------------- #
def l2_normalise(vectors: np.ndarray) -> np.ndarray:
    """Row-wise L2 normalisation (zero rows stay zero instead of exploding)."""
    matrix = np.asarray(vectors, dtype=np.float32)
    one_dimensional = matrix.ndim == 1
    if one_dimensional:
        matrix = matrix[None, :]
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    normalised = (matrix / np.maximum(norms, 1e-12)).astype(np.float32)
    return normalised[0] if one_dimensional else normalised


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine of two vectors (unit vectors: plain dot product)."""
    return float(np.dot(np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)))


def z_score(value: float, mean: float, std: float) -> float:
    """Cohort z-score; a degenerate cohort std is floored, never divided by 0."""
    return (float(value) - float(mean)) / max(float(std), STD_FLOOR)


def centroid(vectors: np.ndarray, lengths, k: int = TOPK) -> np.ndarray:
    """L2-normalised mean of the ``k`` longest clips' embeddings.

    ``lengths`` is one duration per row; ties keep the input order (stable sort),
    so the centroid is deterministic for a given reference list.
    """
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2 or len(matrix) == 0:
        raise ValueError("centroid needs a non-empty (n, dim) embedding matrix")
    durations = np.asarray(list(lengths), dtype=float)
    if len(durations) != len(matrix):
        raise ValueError(f"length mismatch: {len(durations)} lengths, {len(matrix)} rows")
    order = np.argsort(-durations, kind="stable")[:k]
    return l2_normalise(matrix[order].mean(axis=0))


def eer_threshold(positive, negative) -> tuple[float, float]:
    """Equal-error-rate threshold of two score distributions.

    A clip is accepted when its score is ``>= threshold``.  Every observed score
    is a candidate threshold; the one with the smallest |false-accept - false-
    reject| wins, and ties keep the smallest threshold, so the result is
    deterministic.  Returns ``(eer, threshold)``.
    """
    pos = np.sort(np.asarray(list(positive), dtype=float))
    neg = np.sort(np.asarray(list(negative), dtype=float))
    if len(pos) == 0 or len(neg) == 0:
        raise ValueError("EER needs at least one positive and one negative score")
    thresholds = np.unique(np.concatenate([pos, neg]))
    # searchsorted keeps this O(n log n) instead of scanning every threshold.
    false_accept = (len(neg) - np.searchsorted(neg, thresholds, side="left")) / len(neg)
    false_reject = np.searchsorted(pos, thresholds, side="left") / len(pos)
    gaps = np.abs(false_accept - false_reject)
    best = int(np.argmin(gaps))  # argmin keeps the smallest threshold on ties
    eer = float((false_accept[best] + false_reject[best]) / 2)
    return eer, float(thresholds[best])


def verdict_for(duration: float, cos: float | None, mean: float, std: float,
                threshold_z: float) -> str:
    """``short`` below MIN_SECONDS, else ``ok`` when z >= threshold_z, else ``low``.

    Short clips are not failures: they carry too little speech for a stable
    embedding, so they are reported separately and never counted as ``low``.
    """
    if duration < MIN_SECONDS:
        return SHORT
    if cos is None:
        raise ValueError("a clip at least MIN_SECONDS long needs a cosine")
    return OK if z_score(cos, mean, std) >= threshold_z else LOW


# --------------------------------------------------------------------------- #
# cache and embedding
# --------------------------------------------------------------------------- #
def sha256_file(path) -> str:
    """SHA-256 of the file content: the embedding cache key."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cache_path(key: str, cache_dir=None) -> Path:
    """``<cache_dir>/<sha256>.npy`` (default ``state/sim_cache``)."""
    return Path(cache_dir if cache_dir is not None else paths.STATE / "sim_cache") / f"{key}.npy"


def clip_duration(path) -> float:
    """Duration in seconds from the container header (no decoding)."""
    import soundfile as sf

    info = sf.info(str(path))
    return float(info.frames) / float(info.samplerate)


def read_audio(path) -> np.ndarray:
    """Mono float32 samples at SAMPLE_RATE (soundfile decodes mp3/flac/wav)."""
    import soundfile as sf
    from scipy.signal import resample_poly

    audio, rate = sf.read(str(path), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    if rate != SAMPLE_RATE:
        divisor = math.gcd(int(rate), SAMPLE_RATE)
        mono = resample_poly(mono, SAMPLE_RATE // divisor, int(rate) // divisor)
    return np.ascontiguousarray(mono, dtype=np.float32)


def speechbrain_embedder(threads: int = THREADS, batch_size: int = 8):
    """The real embedder: ECAPA-TDNN on the CPU, ``threads`` torch threads.

    Returns a callable ``embedder(paths) -> (n, 192) float32`` that reads and
    resamples the clips itself, so callers never need torch.  The model files
    are the pinned local copies from ``run.gate_env`` (downloaded once).
    """
    import torch
    from speechbrain.inference.classifiers import EncoderClassifier

    torch.set_num_threads(max(1, int(threads)))
    model_dir = gate_env.model()
    classifier = EncoderClassifier.from_hparams(
        source=str(model_dir), savedir=str(model_dir), run_opts={"device": "cpu"})

    def embedder(wav_paths) -> np.ndarray:
        outputs = []
        with torch.no_grad():
            for start in range(0, len(wav_paths), batch_size):
                chunk = [read_audio(path) for path in wav_paths[start:start + batch_size]]
                longest = max(len(samples) for samples in chunk)
                wavs = torch.zeros(len(chunk), longest, dtype=torch.float32)
                lengths = torch.tensor([len(samples) / longest for samples in chunk],
                                       dtype=torch.float32)
                for row, samples in enumerate(chunk):
                    wavs[row, :len(samples)] = torch.from_numpy(samples)
                encoded = classifier.encode_batch(wavs, wav_lens=lengths)
                outputs.append(encoded.squeeze(1).cpu().numpy().astype(np.float32))
        if not outputs:
            return np.zeros((0, EMBED_DIM), dtype=np.float32)
        return np.concatenate(outputs, axis=0)

    return embedder


def embed(wav_paths, *, embedder=None, duration=None, cache_dir=None):
    """L2-normalised embeddings of the clips that are at least MIN_SECONDS long.

    Returns ``(kept, vectors)``: the kept paths in input order and a
    ``(len(kept), 192)`` float32 matrix.  Clips shorter than MIN_SECONDS are
    skipped (the caller reports them as ``short``).  Identical file contents
    share one cache entry, so duplicates are embedded once.
    """
    duration = duration or clip_duration
    kept, keys, pending, pending_keys = [], [], [], set()
    cached: dict[str, np.ndarray] = {}
    for raw in wav_paths:
        path = Path(raw)
        if duration(path) < MIN_SECONDS:
            continue
        key = sha256_file(path)
        target = cache_path(key, cache_dir)
        if key not in cached:
            if target.is_file():
                cached[key] = np.load(target).astype(np.float32).reshape(-1)
            elif key not in pending_keys:
                pending.append((key, path))
                pending_keys.add(key)
        kept.append(path)
        keys.append(key)
    if pending:
        embedder = embedder or speechbrain_embedder()
        raw_vectors = np.asarray(embedder([path for _, path in pending]), dtype=np.float32)
        if len(raw_vectors) != len(pending):
            raise RuntimeError(f"embedder returned {len(raw_vectors)} rows for {len(pending)} clips")
        for (key, _), vector in zip(pending, l2_normalise(raw_vectors)):
            target = cache_path(key, cache_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            staging = target.with_suffix(".npy.tmp")
            with staging.open("wb") as stream:
                np.save(stream, vector)
            staging.replace(target)
            cached[key] = vector
    if not keys:
        return kept, np.zeros((0, EMBED_DIM), dtype=np.float32)
    return kept, np.stack([cached[key] for key in keys])


# --------------------------------------------------------------------------- #
# references and pair construction
# --------------------------------------------------------------------------- #
def read_rows(table=None) -> list[dict]:
    """Rows of the lines table (default ``state/lines.tsv``)."""
    source = Path(table) if table is not None else paths.STATE / "lines.tsv"
    with source.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def speaker_models(root=None) -> list[str]:
    """Speakers with an exported RVC model (directories under ``rvc/models``)."""
    base = Path(root) if root is not None else paths.RVC_MODELS
    if not base.is_dir():
        raise FileNotFoundError(f"no RVC model directory: {base}")
    return sorted(entry.name for entry in base.iterdir() if entry.is_dir())


def reference_clips(rows, speakers, *, input_root=None,
                    min_seconds: float = MIN_SECONDS) -> dict[str, list[tuple[Path, float]]]:
    """Original English speech clips per speaker, sorted by path.

    Only ``category == speech`` rows of a speaker with an RVC model, at least
    ``min_seconds`` long and with an existing file under ``input/``.  Durations
    come from the lines table (``original_duration_sec``).
    """
    base = Path(input_root) if input_root is not None else paths.INPUT
    wanted = set(speakers)
    references: dict[str, list[tuple[Path, float]]] = {speaker: [] for speaker in speakers}
    for row in rows:
        speaker = row.get("speaker", "")
        if speaker not in wanted or row.get("category") != "speech":
            continue
        try:
            seconds = float(row.get("original_duration_sec") or "")
        except ValueError:
            continue
        if seconds < min_seconds:
            continue
        path = base / row["path"]
        if not path.is_file():
            continue
        references[speaker].append((path, seconds))
    return {speaker: sorted(clips) for speaker, clips in references.items() if clips}


def positive_pairs(references, *, seed: int = SEED, limit: int = PAIR_LIMIT):
    """Up to ``limit`` same-speaker pairs of two *different* clips.

    Sampling is seeded (speaker uniform, then two distinct clips), so the same
    reference lists and seed always produce the same pairs.
    """
    rng = random.Random(seed)
    speakers = [speaker for speaker in sorted(references) if len(references[speaker]) >= 2]
    if not speakers:
        return []
    pairs = []
    for _ in range(limit):
        speaker = speakers[rng.randrange(len(speakers))]
        clips = references[speaker]
        first = rng.randrange(len(clips))
        second = rng.randrange(len(clips) - 1)
        if second >= first:
            second += 1
        pairs.append((speaker, clips[first], clips[second]))
    return pairs


def negative_pairs(references, *, seed: int = SEED, limit: int = PAIR_LIMIT):
    """Up to ``limit`` pairs of clips of two *different* speakers (seeded).

    The pair carries the first speaker's name, because that speaker's cohort
    statistics z-normalise the score.
    """
    rng = random.Random(seed + 1)
    speakers = [speaker for speaker in sorted(references) if references[speaker]]
    if len(speakers) < 2:
        return []
    pairs = []
    for _ in range(limit):
        first = rng.randrange(len(speakers))
        second = rng.randrange(len(speakers) - 1)
        if second >= first:
            second += 1
        speaker, other = speakers[first], speakers[second]
        pairs.append((speaker, rng.choice(references[speaker]),
                      rng.choice(references[other])))
    return pairs


def cohort_stats(centroids: dict[str, np.ndarray], clips: dict[str, np.ndarray],
                 *, max_clips: int = COHORT_CLIPS) -> dict[str, dict]:
    """Per-speaker cohort mean/std for z-normalisation.

    For every speaker S: one score per other speaker T = mean cosine of up to
    ``max_clips`` of T's reference embeddings against S's centroid (mean per
    speaker, so a speaker with many clips does not dominate).  The cohort
    statistics are mean/std over those 16 scores.
    """
    stats = {}
    for speaker in sorted(centroids):
        reference = np.asarray(centroids[speaker], dtype=np.float32).reshape(-1)
        scores = [float(np.mean(np.atleast_2d(clips[other])[:max_clips] @ reference))
                  for other in sorted(clips) if other != speaker]
        if not scores:
            raise ValueError(f"speaker {speaker} has no cohort")
        stats[speaker] = {"mean": float(np.mean(scores)), "std": float(np.std(scores)),
                          "speakers": len(scores)}
    return stats


# --------------------------------------------------------------------------- #
# calibration
# --------------------------------------------------------------------------- #
def calibration_path(out=None) -> Path:
    return Path(out) if out is not None else paths.STATE / "rvc_gate" / CALIBRATION_NAME


def _speaker_matrix(references, kept, matrix):
    """Per-speaker (vectors, lengths) from the kept reference paths."""
    row_of = {path: row for row, path in enumerate(kept)}
    vectors: dict[str, np.ndarray] = {}
    lengths: dict[str, list[float]] = {}
    for speaker in sorted(references):
        rows = [(row_of[path], seconds) for path, seconds in references[speaker] if path in row_of]
        if not rows:
            continue
        vectors[speaker] = matrix[[row for row, _ in rows]]
        lengths[speaker] = [seconds for _, seconds in rows]
    return vectors, lengths


def pilot_clips(speaker: str, *, table=None, tts_root=None) -> list[Path]:
    """Pilot TTS wavs of a speaker that exist (``state/pilot/lines.tsv``)."""
    source = Path(table) if table is not None else paths.STATE / "pilot" / "lines.tsv"
    base = Path(tts_root) if tts_root is not None else paths.TTS
    if not source.is_file():
        return []
    clips = []
    with source.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            if row.get("speaker") != speaker:
                continue
            wav = base / speaker / (Path(row["path"]).stem + ".wav")
            if wav.is_file():
                clips.append(wav)
    return sorted(clips)


def calibrate(*, table=None, models_root=None, input_root=None, cache_dir=None,
              seed: int = SEED, limit: int = PAIR_LIMIT, embedder=None,
              duration=None, out=None, pilot_speaker: str = "heavy",
              pilot_table=None, tts_root=None, today=None) -> dict:
    """Build the EER threshold and cohort statistics, write the calibration JSON.

    References are the original English speech clips of every speaker with an
    RVC model.  Positive pairs are same-speaker/different-line, negative pairs
    are different-speaker; both are sampled with a fixed seed.  All scores are
    z-normalised with the reference speaker's cohort before the EER threshold
    is taken.  Returns the written document.
    """
    speakers = speaker_models(models_root)
    references = reference_clips(read_rows(table), speakers, input_root=input_root)
    flat = [path for speaker in sorted(references) for path, _ in references[speaker]]
    kept, matrix = embed(flat, embedder=embedder, duration=duration, cache_dir=cache_dir)
    vectors, lengths = _speaker_matrix(references, kept, matrix)
    centroids = {speaker: centroid(vectors[speaker], lengths[speaker])
                 for speaker in sorted(vectors)}

    kept_set = set(kept)
    kept_references = {speaker: [path for path, _ in references[speaker] if path in kept_set]
                       for speaker in sorted(references)}
    kept_references = {speaker: clips for speaker, clips in kept_references.items() if clips}
    row_of = {path: row for row, path in enumerate(kept)}
    stats = cohort_stats(centroids, vectors)

    positives = positive_pairs(kept_references, seed=seed, limit=limit)
    negatives = negative_pairs(kept_references, seed=seed, limit=limit)

    def scored(pairs):
        cosines, zs = [], []
        for speaker, first, second in pairs:
            value = cosine(matrix[row_of[first]], matrix[row_of[second]])
            cosines.append(value)
            zs.append(z_score(value, stats[speaker]["mean"], stats[speaker]["std"]))
        return cosines, zs

    same_cos, same_z = scored(positives)
    diff_cos, diff_z = scored(negatives)
    eer, threshold = eer_threshold(same_z, diff_z)

    pilot = None
    clips = pilot_clips(pilot_speaker, table=pilot_table, tts_root=tts_root)
    if clips and pilot_speaker in centroids:
        pilot_kept, pilot_matrix = embed(clips, embedder=embedder, duration=duration,
                                        cache_dir=cache_dir)
        if pilot_kept:
            cosines = [cosine(vector, centroids[pilot_speaker]) for vector in pilot_matrix]
            pilot = {
                "speaker": pilot_speaker,
                "clips": len(cosines),
                "mean_cos": float(np.mean(cosines)),
                "mean_z": float(np.mean([z_score(value, stats[pilot_speaker]["mean"],
                                                 stats[pilot_speaker]["std"])
                                         for value in cosines])),
                "paths": [str(path) for path in pilot_kept],
            }

    document = {
        "model": MODEL_ID,
        "revision": MODEL_REVISION,
        "embedding_dim": int(matrix.shape[1]) if len(matrix) else EMBED_DIM,
        "sample_rate": SAMPLE_RATE,
        "min_seconds": MIN_SECONDS,
        "date": (today or datetime.date.today()).isoformat(),
        "eer": float(eer),
        "threshold_z": float(threshold),
        "counts": {
            "speakers": len(centroids),
            "reference_clips": int(len(kept)),
            "skipped_short": len(flat) - len(kept),
            "positive_pairs": len(positives),
            "negative_pairs": len(negatives),
            "pilot_clips": pilot["clips"] if pilot else 0,
        },
        "scores": {
            "same_mean_cos": float(np.mean(same_cos)),
            "same_mean_z": float(np.mean(same_z)),
            "different_mean_cos": float(np.mean(diff_cos)),
            "different_mean_z": float(np.mean(diff_z)),
        },
        "cohort": stats,
        "centroids": {speaker: [float(value) for value in centroids[speaker]]
                      for speaker in sorted(centroids)},
        "pilot": pilot,
    }
    target = calibration_path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_suffix(".json.tmp")
    staging.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    staging.replace(target)
    return document


def load_calibration(path=None) -> dict:
    source = calibration_path(path)
    if not source.is_file():
        raise FileNotFoundError(f"missing calibration: {source}; run `python -m pipeline.speaker_sim calibrate`")
    return json.loads(source.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# scoring
# --------------------------------------------------------------------------- #
def score(speaker: str, directory, *, calibration=None, out=None, embedder=None,
          duration=None, cache_dir=None) -> list[tuple[str, float | None, float | None, str]]:
    """Score every wav under ``directory`` against the speaker's reference centroid.

    Returns rows ``(path, cos, z, verdict)``; clips shorter than MIN_SECONDS get
    ``(path, None, None, "short")``.  The verdict is ``ok`` when the z-normalised
    cosine reaches the calibrated threshold, else ``low``.
    """
    document = load_calibration(calibration)
    if speaker not in document["centroids"]:
        raise KeyError(f"speaker {speaker!r} is not in the calibration: {calibration_path(calibration)}")
    reference = np.asarray(document["centroids"][speaker], dtype=np.float32)
    stats = document["cohort"][speaker]
    threshold = float(document["threshold_z"])
    duration = duration or clip_duration

    wavs = sorted(path for path in Path(directory).rglob("*.wav") if path.is_file())
    durations = {path: duration(path) for path in wavs}
    long_enough = [path for path in wavs if durations[path] >= MIN_SECONDS]
    kept, matrix = embed(long_enough, embedder=embedder, duration=duration, cache_dir=cache_dir)
    vectors = dict(zip(kept, matrix))

    rows = []
    for path in wavs:
        if durations[path] < MIN_SECONDS:
            rows.append((str(path), None, None, SHORT))
            continue
        value = cosine(vectors[path], reference)
        z = z_score(value, stats["mean"], stats["std"])
        rows.append((str(path), value, z,
                     verdict_for(durations[path], value, stats["mean"], stats["std"], threshold)))

    if out is not None:
        target = Path(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(("path", "cos", "z", "verdict"))
            for path, value, z, verdict in rows:
                writer.writerow((path,
                                 "" if value is None else f"{value:.6f}",
                                 "" if z is None else f"{z:.6f}", verdict))
    return rows


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _report(document: dict) -> None:
    scores = document["scores"]
    counts = document["counts"]
    print(f"model={document['model']}@{document['revision'][:12]} "
          f"date={document['date']}")
    print(f"EER={document['eer']:.4f} threshold_z={document['threshold_z']:.4f}")
    print(f"same-speaker: mean cos={scores['same_mean_cos']:.4f} mean z={scores['same_mean_z']:.4f}")
    print(f"different-speaker: mean cos={scores['different_mean_cos']:.4f} "
          f"mean z={scores['different_mean_z']:.4f}")
    print(f"counts: {counts['speakers']} speakers, {counts['reference_clips']} clips, "
          f"{counts['skipped_short']} short skipped, {counts['positive_pairs']} positive / "
          f"{counts['negative_pairs']} negative pairs")
    pilot = document.get("pilot")
    if pilot:
        print(f"pilot ({pilot['speaker']}, {pilot['clips']} clips): "
              f"mean cos={pilot['mean_cos']:.4f} mean z={pilot['mean_z']:.4f} "
              "(domain-gap sanity value)")
    else:
        print("pilot: no pilot TTS clips found; domain-gap check skipped")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    calibrate_parser = sub.add_parser("calibrate", help="build the calibration JSON")
    calibrate_parser.add_argument("--table", help="lines table (default: state/lines.tsv)")
    calibrate_parser.add_argument("--out", help="output JSON (default: state/rvc_gate/calibration.json)")
    calibrate_parser.add_argument("--limit", type=int, default=PAIR_LIMIT)
    calibrate_parser.add_argument("--seed", type=int, default=SEED)
    calibrate_parser.add_argument("--threads", type=int, default=THREADS)
    calibrate_parser.add_argument("--pilot-speaker", default="heavy")

    score_parser = sub.add_parser("score", help="score converted clips of one speaker")
    score_parser.add_argument("--speaker", required=True)
    score_parser.add_argument("--dir", required=True, help="directory with converted wavs")
    score_parser.add_argument("--out", help="TSV output (default: stdout summary only)")
    score_parser.add_argument("--calibration", help="calibration JSON (default: state/rvc_gate/calibration.json)")
    score_parser.add_argument("--threads", type=int, default=THREADS)

    args = parser.parse_args(argv)
    if args.command == "calibrate":
        document = calibrate(table=args.table, out=args.out, limit=args.limit,
                             seed=args.seed, pilot_speaker=args.pilot_speaker,
                             embedder=speechbrain_embedder(threads=args.threads))
        _report(document)
        return 0
    rows = score(args.speaker, args.dir, calibration=args.calibration, out=args.out,
                 embedder=speechbrain_embedder(threads=args.threads))
    counts = {verdict: sum(1 for row in rows if row[3] == verdict) for verdict in (OK, LOW, SHORT)}
    print(f"{len(rows)} clips: ok={counts[OK]} low={counts[LOW]} short={counts[SHORT]}")
    if args.out:
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
