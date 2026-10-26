"""Speaker-identity checks against a centroid built from real voice clips.

The score is the cosine similarity between an ECAPA-TDNN embedding of a take and
the normalized mean embedding of the clips a character actually speaks with. Two
numbers make it readable: the raw score, and the calibration ceiling obtained by
scoring one disjoint half of the reference clips against the other half. A take
near the ceiling is about as close to the character as her own recordings are to
each other; a take far below it is a different voice.

The metric is model-dependent, not a calibrated identity probability, and it can
flatter a voice-conversion stage that replays the training features of the clips
it was trained on. It supports listening and intelligibility checks; it never
replaces them.

Reference points measured with this module (see Agent Memory):
Administrator raw Drama 3 0.205, RVC-converted 0.341, self-similarity ceiling
0.317, Medic negative control 0.083.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from typing import Callable, Iterable


MODEL_PATH = Path(__file__).resolve().parents[1] / "thirdparty/spk_model/ecapa-any-length.onnx"
Embedder = Callable[[str | Path], object]


def embed_audio(audio_path: str | Path, *, model_path: str | Path = MODEL_PATH) -> object:
    """Decode mono 16 kHz audio and return the ONNX model's normalized embedding."""
    import numpy as np

    model = Path(model_path)
    if not model.is_file():
        raise FileNotFoundError(f"ONNX speaker model is missing: {model}")
    decoded = subprocess.check_output([
        "ffmpeg", "-v", "error", "-nostdin", "-i", str(audio_path), "-f", "f32le",
        "-acodec", "pcm_f32le", "-ac", "1", "-ar", "16000", "pipe:1",
    ])
    samples = np.frombuffer(decoded, dtype="<f4").copy()
    if samples.size < 8000:
        raise ValueError(f"clip shorter than 0.5s: {audio_path} ({samples.size / 16000:.3f}s)")
    import onnxruntime as ort

    session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    inputs = session.get_inputs()
    feeds = {inputs[0].name: samples[None, :].astype(np.float32)}
    if len(inputs) > 1:
        feeds[inputs[1].name] = np.array([1.0], dtype=np.float32)
    embedding = session.run(None, feeds)[0].reshape(-1).astype(np.float64)
    return _unit(embedding)


def _unit(vector):
    import numpy as np

    result = np.asarray(vector, dtype=np.float64).reshape(-1)
    norm = float(np.linalg.norm(result))
    if not result.size or not np.isfinite(result).all() or not norm:
        raise ValueError("embedding must be a finite, non-zero vector")
    return result / norm


def centroid(reference_paths: Iterable[str | Path], *, embedder: Embedder | None = None):
    """Return the normalized mean embedding of one or more reference clips."""
    import numpy as np

    paths = list(reference_paths)
    if not paths:
        raise ValueError("at least one reference clip is required")
    active = embedder or embed_audio
    vectors = [_unit(active(path)) for path in paths]
    if len({vector.shape for vector in vectors}) != 1:
        raise ValueError("reference embeddings have inconsistent dimensions")
    return _unit(np.mean(np.stack(vectors), axis=0))


def score(expected_centroid, audio_path: str | Path, *, embedder: Embedder | None = None) -> float:
    """Return the unrounded cosine similarity between a centroid and a clip."""
    import numpy as np

    expected = _unit(expected_centroid)
    actual = _unit((embedder or embed_audio)(audio_path))
    if expected.shape != actual.shape:
        raise ValueError("centroid and audio embedding dimensions differ")
    return float(np.dot(expected, actual))


def calibrate(speaker_clips: Iterable[str | Path], *, embedder: Embedder | None = None) -> float:
    """Mean cross-half clip cosine: each clip is compared against the other half."""
    import numpy as np

    paths = list(speaker_clips)
    if len(paths) < 2:
        raise ValueError("calibration requires at least two reference clips")
    split = len(paths) // 2
    active = embedder or embed_audio
    first = np.stack([_unit(active(path)) for path in paths[:split]])
    second = np.stack([_unit(active(path)) for path in paths[split:]])
    if first.shape[1] != second.shape[1]:
        raise ValueError("reference embeddings have inconsistent dimensions")
    # The half-centroid comparison is evaluated per clip, preserving the
    # cross-pair mean used by the calibration protocol rather than cosine of
    # two already-averaged centroids.
    return float(np.mean(first @ second.T))


def identity_report(expected_centroid, audio_path: str | Path, *, min_score: float = 0.0,
                    embedder: Embedder | None = None) -> dict:
    """Return a fail-closed identity verdict for one audio file."""
    path = Path(audio_path)
    problems = []
    value = None
    try:
        value = score(expected_centroid, path, embedder=embedder)
        if value < min_score:
            problems.append("score below minimum")
    except Exception as error:
        problems.append(f"embedding error: {error}")
    return {"path": str(path), "score": value, "passed": not problems, "problems": problems}


def gate_batch(items: Iterable[str | Path], expected_centroid, *, min_score: float = 0.0,
               embedder: Embedder | None = None) -> dict:
    """Evaluate every candidate and aggregate, failing closed when there are none."""
    reports = [identity_report(expected_centroid, item, min_score=min_score, embedder=embedder)
               for item in items]
    passed = sum(report["passed"] for report in reports)
    count = len(reports)
    measured = [r["score"] for r in reports if r["score"] is not None]
    return {"checked": count, "passed": passed, "failed": count - passed,
            "mean_score": sum(measured) / len(measured) if measured else None,
            "passed_all": bool(count) and passed == count, "reports": reports}


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _paths_from_list(list_path: Path) -> list[Path]:
    return [Path(line.strip()) for line in list_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def main(argv: list[str] | None = None) -> int:
    """Run a directory gate; return 0 pass, 1 gate failure, or 2 usage/empty."""
    parser = _ArgumentParser(description="Score audio against reference speaker embeddings")
    refs = parser.add_mutually_exclusive_group(required=True)
    refs.add_argument("--reference-dir")
    refs.add_argument("--reference-list")
    parser.add_argument("--candidate-dir", required=True)
    parser.add_argument("--min-score", type=float, default=0.0)
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
        ref_path = Path(args.reference_dir or args.reference_list)
        audio_suffixes = {".wav", ".mp3", ".flac", ".ogg"}
        reference_paths = (sorted(p for p in ref_path.iterdir()
                                  if p.is_file() and p.suffix.lower() in audio_suffixes)
                           if args.reference_dir else _paths_from_list(ref_path))
        candidate_dir = Path(args.candidate_dir)
        candidates = sorted(p for p in candidate_dir.rglob("*")
                            if p.is_file() and p.suffix.lower() in audio_suffixes)
        if not reference_paths or not candidates:
            raise ValueError("reference set and candidate directory must both contain audio files")
        center = centroid(reference_paths)
        result = gate_batch(candidates, center, min_score=args.min_score)
    except (ValueError, OSError, subprocess.SubprocessError, RuntimeError) as error:
        print(f"usage/model error: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for report in result["reports"]:
            print(f"{report['path']}\t{report['score']}\t{'PASS' if report['passed'] else 'FAIL'}")
        print(f"checked={result['checked']} passed={result['passed']} failed={result['failed']} mean_score={result['mean_score']}")
    return 0 if result["passed_all"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
