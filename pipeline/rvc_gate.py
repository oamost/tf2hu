"""Automatic quality gate for the RVC-converted clips (README IV.3).

    python -m pipeline.rvc_gate --speaker heavy [--src-root DIR] [--conv-root DIR]
        [--limit N] [--dry-run] [--strict]

Run it with ``thirdparty/rvc_env/bin/python`` (Whisper needs torch/transformers,
the f0 tracker needs librosa); the speaker-similarity score is computed by a
subprocess of ``thirdparty/gate_env/bin/python -m pipeline.speaker_sim score``
(ECAPA on the CPU, ``nice -n 10``).  Real runs need a free GPU (< 8000 MiB used).

For every converted clip (speech/tts rows and nonspeech/rvc_only rows of
``state/lines.tsv``) the table ``state/rvc_prosody/<speaker>.tsv`` gets::

    id path sim_z sim_verdict wer wer_metric wer_verdict f0_corr dur_ratio rms_corr verdict reasons

* ``sim_z``: cohort-z of the ECAPA cosine against the speaker's reference centroid
  (``speaker_sim``).  The ECAPA EER between the 17 characters is 22.9 % (see
  agent/reports/iv2-speaker-sim.md), so a per-clip pass/fail at ``threshold_z`` is
  noisy.  A clip is ``low`` only when its z is below the 5th percentile of the
  speaker's *own* real same-speaker z scores (reference clips against the speaker's
  centroid; the clips that built the centroid are left out, they would be too good).
  Clips under one second are ``short`` and never fail on similarity.
* ``wer``: Whisper large-v3 (Hungarian) transcript of the CONVERTED clip against the
  Hungarian text, with the length-aware limits of ``run.tts_verify`` (``limit_for``).
* ``f0_corr``: Pearson correlation of the log-f0 contours of the source clip and
  the converted clip over frames voiced in both (librosa pyin on the CPU); < 0.8 fails.
* ``dur_ratio``: converted / source duration, must be within 0.97..1.03.
* ``rms_corr``: the existing envelope correlation (informational, not in the verdict).
* nonspeech rvc_only clips are scored on ``sim_z`` and ``dur_ratio`` only.

Speaker-level gate (printed as ``speaker_gate=ok|FAIL``): the MEAN z of the speaker's
converted speech clips must be above ``threshold_z`` and not lower than the mean z of
the same clips' raw TTS takes minus 0.5.  A FAIL means retrain or re-sweep that
speaker (``pipeline.rvc_sweep``), not retake clips.  ``state/rvc_prosody/<speaker>.bad.txt``
lists the ids of the ``bad`` clips.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from common import paths
from pipeline import rvc_batch, rvc_convert
from run import tts_verify

ROOT = Path(__file__).resolve().parent.parent
GATE_PYTHON = paths.THIRDPARTY / "gate_env" / "bin" / "python"

SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
COLUMNS = ("id", "path", "sim_z", "sim_verdict", "wer", "wer_metric", "wer_verdict",
           "f0_corr", "dur_ratio", "rms_corr", "verdict", "reasons")
OK, BAD, LOW, SHORT = "ok", "bad", "low", "short"
PERCENTILE = 5.0
MIN_REFERENCES_AFTER_CENTROID = 20   # fewer left: keep the centroid clips too
F0_MIN_CORR = 0.8
DURATION_RANGE = (0.97, 1.03)
SPEAKER_MARGIN = 0.5
MIN_VOICED_FRAMES = 10
GPU_LIMIT_MIB = int(os.environ.get("RVC_GPU_LIMIT_MIB", "8000"))   # parallel RVC lanes raise it (run/to_rvc.sh)
F0_RATE = 16000
F0_HOP = 160                          # 10 ms frames
F0_RANGE = (65.0, 500.0)
SIM_THREADS = 4


# ---------------------------------------------------------------------------
# Pure decision logic
# ---------------------------------------------------------------------------

def percentile(values, q: float = PERCENTILE) -> float | None:
    """``q``-th percentile (linear interpolation) of the finite values, or None."""
    data = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    return float(np.percentile(data, q)) if data else None


def sim_verdict(z: float | None, p5: float | None) -> str:
    """``short`` without a score, ``low`` below the same-speaker 5th percentile."""
    if z is None:
        return SHORT
    if p5 is None:
        return OK            # no baseline to compare with: never fail a clip on it
    return LOW if z < p5 else OK


def duration_ratio(converted_s: float | None, source_s: float | None) -> float | None:
    if not converted_s or not source_s or source_s <= 0:
        return None
    return float(converted_s) / float(source_s)


def duration_ok(ratio: float | None) -> bool:
    return ratio is not None and DURATION_RANGE[0] <= ratio <= DURATION_RANGE[1]


def _voiced(f0) -> np.ndarray:
    values = np.asarray(f0, dtype=float).reshape(-1)
    return np.where(np.isfinite(values) & (values > 0), values, 0.0)


def f0_correlation(source_f0, converted_f0, *, min_voiced: int = MIN_VOICED_FRAMES):
    """Pearson correlation of two log-f0 contours over frames voiced in both.

    The converted contour is resampled onto the source's frame grid (nearest
    frame) so a slightly different length does not shift the comparison.  ``None``
    when the source itself has too few voiced frames to judge; ``0.0`` when the
    converted clip shares fewer than ``min_voiced`` voiced frames with it.
    """
    source, converted = _voiced(source_f0), _voiced(converted_f0)
    if (source > 0).sum() < min_voiced:
        return None
    if len(converted) == 0:
        return 0.0
    index = np.rint(np.linspace(0, len(converted) - 1, len(source))).astype(int)
    converted = converted[index]
    both = (source > 0) & (converted > 0)
    if both.sum() < min_voiced:
        return 0.0
    left, right = np.log2(source[both]), np.log2(converted[both])
    flat_left, flat_right = left.std() < 1e-9, right.std() < 1e-9
    if flat_left or flat_right:
        return 1.0 if flat_left and flat_right else 0.0
    return float(np.corrcoef(left, right)[0, 1])


def combine_verdict(*, speech: bool, sim: str, wer_verdict: str | None,
                    dur_ratio: float | None, f0_corr: float | None):
    """``(verdict, reasons)``: ok only when every applicable check passes."""
    reasons = []
    if sim == LOW:
        reasons.append("sim_low")
    if speech and wer_verdict != OK:
        reasons.append("wer")
    if not duration_ok(dur_ratio):
        reasons.append("dur_ratio")
    if speech and f0_corr is not None and f0_corr < F0_MIN_CORR:
        reasons.append("f0_corr")
    return (BAD if reasons else OK), reasons


def speaker_gate(mean_z: float | None, raw_mean_z: float | None, threshold_z: float,
                 margin: float = SPEAKER_MARGIN):
    """``(ok, reasons)`` of the speaker-level similarity gate."""
    if mean_z is None:
        return False, ["no scored clips"]
    reasons = []
    if not mean_z > threshold_z:
        reasons.append(f"mean_z {mean_z:.3f} not above threshold_z {threshold_z:.3f}")
    if raw_mean_z is not None and mean_z < raw_mean_z - margin:
        reasons.append(f"mean_z {mean_z:.3f} below raw TTS {raw_mean_z:.3f} - {margin}")
    return not reasons, reasons


def mean_of(values) -> float | None:
    data = [float(v) for v in values if v is not None]
    return sum(data) / len(data) if data else None


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Item:
    row_id: str
    source: Path
    target: Path
    speech: bool
    text: str


def build_items(table, speaker: str, *, tts_root=None, input_root=None,
                converted_root=None):
    """``(items with an existing converted file, ids not converted yet, missing sources)``."""
    clips, missing = rvc_batch.select_clips(
        table, speaker, tts_root=tts_root, input_root=input_root,
        converted_root=converted_root)
    by_id = {}
    for row in table:
        by_id.setdefault((row.get("id") or "").strip(), row)
    items, unconverted = [], []
    for clip in clips:
        row = by_id.get(clip.row_id, {})
        speech = (row.get("category") or "speech").strip() == "speech"
        text = (row.get("hungarian") or row.get("tts_text") or "").strip() if speech else ""
        if not clip.target.is_file():
            unconverted.append(clip.row_id)
            continue
        items.append(Item(clip.row_id, clip.source, clip.target, speech, text))
    return items, unconverted, [row_id for row_id, _ in missing]


def score_items(items, *, sim: dict, p5: float | None, hyps: dict, f0_fn,
                duration_fn, rms_fn) -> list[dict]:
    """One result dict per item (the TSV columns plus ``plain_wer``/``speech``)."""
    results = []
    for item in items:
        z = sim.get(_key(item.target))
        z = None if z is None else z[0]
        sim_flag = sim_verdict(z, p5)
        wer = wer_metric = wer_verdict = plain = f0 = None
        if item.speech:
            hypothesis = hyps.get(item.row_id, "")
            evaluated = tts_verify.evaluate(item.text, hypothesis)
            wer, wer_metric = evaluated["wer"], evaluated["metric"]
            wer_verdict = evaluated["verdict"]
            plain = tts_verify.error_rate(evaluated["ref_text"].split(),
                                          evaluated["hyp_text"].split())
            f0 = f0_correlation(f0_fn(item.source), f0_fn(item.target))
        ratio = duration_ratio(duration_fn(item.target), duration_fn(item.source))
        rms = rms_fn(item.source, item.target)
        verdict, reasons = combine_verdict(speech=item.speech, sim=sim_flag,
                                           wer_verdict=wer_verdict, dur_ratio=ratio,
                                           f0_corr=f0)
        results.append({"id": item.row_id, "path": str(item.target), "sim_z": z,
                        "sim_verdict": sim_flag, "wer": wer, "wer_metric": wer_metric,
                        "wer_verdict": wer_verdict, "f0_corr": f0, "dur_ratio": ratio,
                        "rms_corr": rms, "verdict": verdict, "reasons": reasons,
                        "plain_wer": plain, "speech": item.speech})
    return results


def _key(path) -> str:
    return os.path.abspath(str(path))


def _fmt(value, digits: int = 4) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def write_table(path: Path, results) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".tmp")
    with staging.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(COLUMNS)
        for row in sorted(results, key=lambda item: item["id"]):
            writer.writerow([
                row["id"], row["path"], _fmt(row["sim_z"]), row["sim_verdict"],
                _fmt(row["wer"]), row["wer_metric"] or "", row["wer_verdict"] or "",
                _fmt(row["f0_corr"]), _fmt(row["dur_ratio"]), _fmt(row["rms_corr"]),
                row["verdict"], ",".join(row["reasons"])])
    os.replace(staging, path)


def write_bad(path: Path, results) -> list[str]:
    ids = sorted(row["id"] for row in results if row["verdict"] == BAD)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{row_id}\n" for row_id in ids), encoding="utf-8")
    return ids


# ---------------------------------------------------------------------------
# Real measurement back ends (all injectable)
# ---------------------------------------------------------------------------

def audio_duration(path) -> float:
    """Duration in seconds from the header (soundfile when present, else wave)."""
    try:
        import soundfile
        info = soundfile.info(str(path))
        return float(info.frames) / float(info.samplerate)
    except ImportError:
        with wave.open(str(path), "rb") as stream:
            return stream.getnframes() / float(stream.getframerate())


def pyin_f0(path) -> np.ndarray:
    """f0 per 10 ms frame (0 = unvoiced) with librosa pyin on the CPU."""
    import librosa
    audio, _ = librosa.load(str(path), sr=F0_RATE, mono=True)
    if len(audio) < 2048:
        return np.zeros(0)
    f0, _flag, _prob = librosa.pyin(audio, fmin=F0_RANGE[0], fmax=F0_RANGE[1],
                                    sr=F0_RATE, frame_length=1024, hop_length=F0_HOP)
    return np.nan_to_num(f0, nan=0.0)


def envelope_correlation(source, converted) -> float | None:
    """The existing envelope correlation (``rvc_convert.preservation_metrics``).

    Clips that are not 16-bit PCM WAV (the metric's contract) are read through
    soundfile and compared with the same envelope helpers.
    """
    try:
        return float(rvc_convert.preservation_metrics(source, converted)["envelope_correlation"])
    except (ValueError, wave.Error, EOFError):
        pass
    try:
        import soundfile

        def load(path):
            audio, rate = soundfile.read(str(path), dtype="int16", always_2d=True)
            from array import array
            return array("h", audio.mean(axis=1).astype("int16").tolist()), rate

        left, left_rate = load(source)
        right, right_rate = load(converted)
        left_env = rvc_convert._envelope(left, left_rate)
        right_env = rvc_convert._envelope(right, right_rate)
        return float(rvc_convert._aligned_envelope_similarity(
            left_env, right_env, source_duration_s=len(left) / left_rate))
    except Exception:
        return None


def sim_subprocess(speaker: str, files, *, python=None, calibration=None,
                   tmp_root=None, threads: int = SIM_THREADS) -> dict:
    """ECAPA scores of ``files`` via ``speaker_sim score`` (gate_env, CPU, nice 10).

    The files are symlinked under unique names into a scratch directory so that
    exactly these clips (not a whole directory with archived takes) are embedded.
    Returns ``{abspath: (z or None, verdict)}``.
    """
    files = [Path(item) for item in files]
    if not files:
        return {}
    scratch = Path(tmp_root if tmp_root is not None else paths.TMP) / f"rvc_gate_sim_{speaker}_{os.getpid()}"
    shutil.rmtree(scratch, ignore_errors=True)
    (scratch / "wavs").mkdir(parents=True)
    names = {}
    for index, source in enumerate(files):
        name = f"{index:06d}.wav"
        try:
            os.symlink(source.resolve(), scratch / "wavs" / name)
        except OSError:
            shutil.copy2(source, scratch / "wavs" / name)
        names[name] = source
    out = scratch / "scores.tsv"
    command = ["nice", "-n", "10", str(python or GATE_PYTHON), "-m", "pipeline.speaker_sim",
               "score", "--speaker", speaker, "--dir", str(scratch / "wavs"),
               "--out", str(out), "--threads", str(threads)]
    if calibration is not None:
        command += ["--calibration", str(calibration)]
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f"speaker_sim score failed ({result.returncode}): "
                               f"{(result.stderr or '').strip()[-400:]}")
        scores = {}
        with out.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                source = names.get(Path(row["path"]).name)
                if source is not None:
                    z = float(row["z"]) if row["z"] else None
                    scores[_key(source)] = (z, row["verdict"])
        return scores
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def reference_percentile(speaker: str, *, calibration=None, table=None,
                         input_root=None, embedder=None, duration=None,
                         cache_dir=None, q: float = PERCENTILE) -> dict:
    """The speaker's own same-speaker z distribution (needs ``speaker_sim``/gate_env).

    Every original English reference clip of the speaker is scored against the
    speaker's calibrated centroid exactly like a converted clip.  The top-k clips
    that built the centroid are excluded (their z is inflated) unless fewer than
    ``MIN_REFERENCES_AFTER_CENTROID`` remain.  Embeddings come from the content
    cache, so after ``speaker_sim calibrate`` no model is needed.
    """
    from pipeline import speaker_sim as sim

    document = sim.load_calibration(calibration)
    if speaker not in document["centroids"]:
        raise KeyError(f"speaker {speaker!r} is not in the calibration")
    reference = np.asarray(document["centroids"][speaker], dtype=np.float32)
    stats = document["cohort"][speaker]
    rows = sim.read_rows(table)
    clips = sim.reference_clips(rows, [speaker], input_root=input_root).get(speaker, [])
    seconds = {path: length for path, length in clips}
    kept, matrix = sim.embed([path for path, _ in clips], embedder=embedder,
                             duration=duration, cache_dir=cache_dir)
    if not len(kept):
        raise ValueError(f"no reference clips for {speaker}")
    lengths = np.asarray([seconds[path] for path in kept], dtype=float)
    centroid_rows = set(np.argsort(-lengths, kind="stable")[:sim.TOPK].tolist())
    rest = [i for i in range(len(kept)) if i not in centroid_rows]
    use = rest if len(rest) >= MIN_REFERENCES_AFTER_CENTROID else list(range(len(kept)))
    zs = [sim.z_score(sim.cosine(matrix[i], reference), stats["mean"], stats["std"])
          for i in use]
    return {"speaker": speaker, "percentile": q, "p5": percentile(zs, q),
            "clips": len(use), "excluded_centroid": len(kept) - len(use),
            "mean_z": mean_of(zs), "threshold_z": float(document["threshold_z"]),
            "calibration_date": document.get("date")}


def percentile_subprocess(speaker: str, *, python=None, calibration=None,
                          tmp_root=None) -> dict:
    """``reference_percentile`` computed in gate_env (CPU, nice 10)."""
    scratch = Path(tmp_root if tmp_root is not None else paths.TMP) / f"rvc_gate_p5_{speaker}_{os.getpid()}"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    out = scratch / "p5.json"
    command = ["nice", "-n", "10", str(python or GATE_PYTHON), "-m", "pipeline.rvc_gate",
               "--speaker", speaker, "--ref-percentile-worker", str(out)]
    if calibration is not None:
        command += ["--calibration", str(calibration)]
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f"reference percentile failed ({result.returncode}): "
                               f"{(result.stderr or '').strip()[-400:]}")
        return json.loads(out.read_text(encoding="utf-8"))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def transcribe_cached(files, cache_path: Path, transcribe, *, digest=None) -> dict:
    """``{abspath: text}`` with a content-keyed cache so a crash does not repeat Whisper."""
    digest = digest or rvc_batch._sha256
    cache = {}
    cache_path = Path(cache_path)
    if cache_path.is_file():
        with cache_path.open(encoding="utf-8", newline="") as stream:
            cache = {row["sha256"]: row["hyp"] for row in csv.DictReader(stream, delimiter="\t")}
    keys = {_key(path): digest(path) for path in files}
    pending, seen = [], set()
    for path in files:
        key = keys[_key(path)]
        if key not in cache and key not in seen:
            pending.append(path)
            seen.add(key)
    if pending:
        texts = transcribe(pending)
        if len(texts) != len(pending):
            raise ValueError(f"transcriber returned {len(texts)} texts for {len(pending)} clips")
        for path, text in zip(pending, texts):
            cache[keys[_key(path)]] = " ".join(str(text).split())
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        staging = cache_path.with_suffix(".tmp")
        with staging.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(("sha256", "hyp"))
            for key in sorted(cache):
                writer.writerow((key, cache[key]))
        os.replace(staging, cache_path)
    return {path_key: cache[key] for path_key, key in keys.items()}


def gpu_busy(limit_mib: int = GPU_LIMIT_MIB, sampler=None) -> int | None:
    """Used MiB when above ``limit_mib`` (the real run must not start), else None."""
    used = (sampler or rvc_batch.nvidia_smi_used)()
    return used if used is not None and used > limit_mib else None


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

def run(*, speaker: str, lines=None, src_root=None, conv_root=None, input_root=None,
        state_root=None, limit: int | None = None, dry_run: bool = False,
        strict: bool = False, calibration=None, transcribe=None, sim_scorer=None,
        p5_provider=None, f0_fn=None, duration_fn=None, rms_fn=None,
        gpu_sampler=None, batch_size: int = tts_verify.DEFAULT_BATCH_SIZE) -> int:
    if not SLUG.match(speaker or ""):
        raise ValueError("speaker must be a lowercase slug")
    state = Path(state_root) if state_root is not None else Path(paths.STATE)
    source_table = Path(lines) if lines is not None else state / "lines.tsv"
    if not source_table.is_file():
        raise FileNotFoundError(f"lines table not found: {source_table}")
    table = rvc_batch._read_table(source_table)
    conv = Path(conv_root) if conv_root is not None else Path(paths.CONVERTED)
    items, unconverted, missing = build_items(
        table, speaker, tts_root=src_root, input_root=input_root, converted_root=conv)
    if limit is not None:
        items = items[:limit]
    speech = [item for item in items if item.speech]
    print(f"speaker={speaker} rows={len(table)} converted={len(items)} speech={len(speech)} "
          f"nonspeech={len(items) - len(speech)} unconverted={len(unconverted)} "
          f"missing_sources={len(missing)}")
    if dry_run:
        print("dry_run=1")
        return 0
    if not items:
        print("nothing to score: no converted clips")
        return 2

    if transcribe is None and speech:
        used = gpu_busy(sampler=gpu_sampler)
        if used is not None:
            print(f"GPU busy, real run not done ({used} MiB used, limit {GPU_LIMIT_MIB} MiB)")
            return 3

    prosody = state / "rvc_prosody"
    scorer = sim_scorer or (lambda name, files: sim_subprocess(name, files, calibration=calibration))
    provider = p5_provider or (lambda name: percentile_subprocess(name, calibration=calibration))
    baseline = provider(speaker)
    p5, threshold_z = baseline["p5"], baseline["threshold_z"]

    sim = scorer(speaker, [item.target for item in items])
    raw = scorer(speaker, [item.source for item in speech]) if speech else {}

    hyps = {}
    if speech:
        engine = transcribe or tts_verify.whisper_transcriber(batch_size=batch_size)
        texts = transcribe_cached([item.target for item in speech],
                                  prosody / f"{speaker}.asr.tsv", engine)
        hyps = {item.row_id: texts[_key(item.target)] for item in speech}

    results = score_items(items, sim=sim, p5=p5, hyps=hyps, f0_fn=f0_fn or pyin_f0,
                          duration_fn=duration_fn or audio_duration,
                          rms_fn=rms_fn or envelope_correlation)
    write_table(prosody / f"{speaker}.tsv", results)
    bad_ids = write_bad(prosody / f"{speaker}.bad.txt", results)

    # speaker-level gate: like with like (speech clips that have both scores)
    mean_z = mean_of(row["sim_z"] for row in results if row["speech"])
    raw_mean = mean_of(raw.get(_key(item.source), (None,))[0]
                       for row, item in zip(results, items)
                       if item.speech and row["sim_z"] is not None)
    gate_ok, gate_reasons = speaker_gate(mean_z, raw_mean, threshold_z)

    counts = {OK: sum(r["verdict"] == OK for r in results),
              BAD: len(bad_ids)}
    reasons = {}
    for row in results:
        for reason in row["reasons"]:
            reasons[reason] = reasons.get(reason, 0) + 1
    print(f"clips={len(results)} ok={counts[OK]} bad={counts[BAD]} "
          f"sim_low={reasons.get('sim_low', 0)} wer={reasons.get('wer', 0)} "
          f"dur_ratio={reasons.get('dur_ratio', 0)} f0_corr={reasons.get('f0_corr', 0)}")
    print(f"mean_z={_fmt(mean_z, 3) or 'n/a'} raw_tts_mean_z={_fmt(raw_mean, 3) or 'n/a'} "
          f"p5={_fmt(p5, 3) or 'n/a'} threshold_z={threshold_z:.3f}")
    print(f"speaker_gate={'ok' if gate_ok else 'FAIL'}"
          + ("" if gate_ok else " (" + "; ".join(gate_reasons) + "): retrain/re-sweep the speaker"))
    scored = sorted((r for r in results if r["sim_z"] is not None), key=lambda r: r["sim_z"])
    if scored:
        print("worst 10: " + ", ".join(f"{r['id']}(z={r['sim_z']:.2f},{r['verdict']})"
                                       for r in scored[:10]))
    print(f"wrote {prosody / (speaker + '.tsv')} and {prosody / (speaker + '.bad.txt')}")
    return 1 if strict and not gate_ok else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--speaker", required=True, help="speaker slug")
    parser.add_argument("--src-root", type=Path, default=None,
                        help="raw TTS root (default: paths.TTS)")
    parser.add_argument("--conv-root", type=Path, default=None,
                        help="converted root (default: paths.CONVERTED)")
    parser.add_argument("--lines", type=Path, default=None,
                        help="lines table (default: state/lines.tsv)")
    parser.add_argument("--limit", type=int, default=None, help="score at most N clips")
    parser.add_argument("--dry-run", action="store_true",
                        help="print counts only; no GPU, no ECAPA, no Whisper")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when speaker_gate=FAIL")
    parser.add_argument("--calibration", type=Path, default=None)
    parser.add_argument("--ref-percentile-worker", type=Path, default=None,
                        help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not SLUG.match(args.speaker):
        parser.error("speaker must be a lowercase slug")
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")
    if args.lines is not None and not args.lines.is_file():
        parser.error(f"lines table not found: {args.lines}")
    if args.ref_percentile_worker is not None:      # runs in gate_env
        document = reference_percentile(args.speaker, calibration=args.calibration)
        args.ref_percentile_worker.write_text(json.dumps(document), encoding="utf-8")
        return 0
    return run(speaker=args.speaker, lines=args.lines, src_root=args.src_root,
               conv_root=args.conv_root, limit=args.limit, dry_run=args.dry_run,
               strict=args.strict, calibration=args.calibration)


if __name__ == "__main__":
    sys.exit(main())
