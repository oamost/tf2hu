"""Game-agnostic RVC conversion and performance-preservation checks."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import wave

from common import paths

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RVC_ROOT = paths.THIRDPARTY / "rvc"
DEFAULT_RVC_PYTHON = paths.THIRDPARTY / "rvc_env/bin/python"
DEFAULT_TMP_DIR = paths.TMP
DEFAULT_HF_HOME = paths.THIRDPARTY / "hf"


@dataclass(frozen=True)
class RvcParams:
    pitch: int = 0
    f0_method: str = "rmvpe"
    index_rate: float = 0.75
    resample_sr: int = 0
    rms_mix_rate: float = 1.0
    protect: float = 0.33
    output_format: str = "wav"
    seed: int | None = None

    def problems(self) -> list[str]:
        problems = []
        if self.f0_method not in ("pm", "rmvpe"):
            problems.append("f0_method must be 'pm' or 'rmvpe'")
        if not 0.0 <= self.index_rate <= 1.0:
            problems.append("index_rate must be between 0 and 1")
        if not 0.0 <= self.rms_mix_rate <= 1.0:
            problems.append("rms_mix_rate must be between 0 and 1")
        if not 0.0 <= self.protect <= 0.5:
            problems.append("protect must be between 0 and 0.5")
        if self.resample_sr != 0 and self.resample_sr < 16000:
            problems.append("resample_sr must be 0 or at least 16000")
        if self.output_format not in ("wav", "flac", "mp3", "m4a"):
            problems.append("output_format must be wav, flac, mp3, or m4a")
        if self.seed is not None and (type(self.seed) is not int or not 0 <= self.seed <= 2**32 - 1):
            problems.append("seed must be an integer between 0 and 4294967295")
        return problems


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_rvc_model(model_dir: str | Path, *, check_hash: bool = False) -> dict:
    directory = Path(model_dir).resolve()
    model_path = directory / "model.pth"
    provenance_path = directory / "provenance.txt"
    if not model_path.is_file():
        raise FileNotFoundError(f"RVC model weight not found: {model_path}")
    if not provenance_path.is_file():
        raise FileNotFoundError(f"RVC provenance not found: {provenance_path}")
    try:
        provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid RVC provenance JSON: {provenance_path}") from exc
    model_hash = provenance.get("model_hash") if isinstance(provenance, dict) else None
    dataset_hash = provenance.get("dataset_hash") if isinstance(provenance, dict) else None
    if not model_hash or not dataset_hash:
        raise ValueError("RVC provenance must include model_hash and dataset_hash")
    if check_hash and _sha256(model_path) != model_hash:
        raise ValueError("RVC model hash does not match provenance")
    index_file = directory / "index.faiss"
    return {"model_dir": directory, "model_path": model_path,
            "index_path": index_file.resolve() if index_file.is_file() else None,
            "model_hash": model_hash, "dataset_hash": dataset_hash,
            "provenance": provenance}


def build_rvc_env(*, rvc_root: str | Path = DEFAULT_RVC_ROOT,
                  tmp_dir: str | Path = DEFAULT_TMP_DIR,
                  hf_home: str | Path = DEFAULT_HF_HOME,
                  base_env: dict | None = None) -> dict[str, str]:
    env = dict(os.environ if base_env is None else base_env)
    tmp = str(Path(tmp_dir).resolve())
    env.update({"TMPDIR": tmp, "TMP": tmp, "TEMP": tmp,
                "HF_HOME": str(Path(hf_home).resolve()),
                "PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "1",
                # RVC's CLI enables its per-input-shape CUDA Graph cache by default
                # (configs/config.py -> tools/cuda_graph.configure_cuda_graph); every
                # captured graph keeps a private memory pool alive, so one multi-clip
                # --jobs call accumulates ~19 GiB of private pools and OOMs on long
                # lines.  Eager is the upstream default (webui.py) and only costs
                # speed, never audio: force it here.
                "RVC_CUDA_GRAPH": "0"})
    root = str(Path(rvc_root).resolve())
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = root + (os.pathsep + existing if existing else "")
    return env


def build_rvc_command(model_path: str | Path, input_path: str | Path,
                      output_path: str | Path, *, index_path: str | Path | None = None,
                      params: RvcParams = RvcParams(),
                      rvc_python: str | Path = DEFAULT_RVC_PYTHON,
                      rvc_root: str | Path = DEFAULT_RVC_ROOT,
                      overwrite: bool = True, recursive: bool = False,
                      seed: int | None = None) -> list[str]:
    seed = params.seed if seed is None else seed
    if seed is not None and (type(seed) is not int or not 0 <= seed <= 2**32 - 1):
        raise ValueError("seed must be an integer between 0 and 4294967295")
    problems = params.problems()
    if problems:
        raise ValueError("invalid RVC parameters: " + "; ".join(problems))
    cli_path = (Path(rvc_root) / "infer/cli.py").resolve() if seed is not None else Path(rvc_root) / "infer/cli.py"
    command = [str(rvc_python), str(ROOT / "pipeline/rvc_seed.py") if seed is not None else str(cli_path)]
    if seed is not None:
        command.extend((str(cli_path), "--seed", str(seed)))
    command.extend([
               "--model", str(model_path), "--input", str(input_path),
               "--output", str(output_path), "--pitch", str(params.pitch),
               "--f0-method", params.f0_method, "--index-rate",
               str(params.index_rate if index_path else 0.0), "--resample-sr",
               str(params.resample_sr), "--rms-mix-rate", str(params.rms_mix_rate),
                "--protect", str(params.protect), "--format", params.output_format])
    if index_path is not None:
        command.extend(("--index", str(index_path)))
    if recursive:
        command.append("--recursive")
    if overwrite:
        command.append("--overwrite")
    return command


def _read_pcm(path: str | Path) -> tuple[array, int]:
    with wave.open(str(path), "rb") as source:
        channels, width, rate = source.getnchannels(), source.getsampwidth(), source.getframerate()
        raw = source.readframes(source.getnframes())
    if width != 2:
        raise ValueError(f"expected 16-bit PCM WAV: {path}")
    samples = array("h")
    samples.frombytes(raw)
    if os.sys.byteorder != "little":
        samples.byteswap()
    if channels > 1:
        samples = array("h", (sum(samples[i:i + channels]) // channels
                               for i in range(0, len(samples), channels)))
    return samples, rate


def _envelope(samples: array, rate: int, window_s: float = 0.02) -> list[float]:
    frame = max(1, round(rate * window_s))
    values = []
    for start in range(0, len(samples), frame):
        chunk = samples[start:start + frame]
        if chunk:
            values.append(math.sqrt(sum(float(x) * x for x in chunk) / len(chunk)))
    return values


def _correlation(left: list[float], right: list[float]) -> float:
    n = min(len(left), len(right))
    if n < 2:
        return 0.0
    left, right = left[:n], right[:n]
    lm, rm = sum(left) / n, sum(right) / n
    numerator = sum((x - lm) * (y - rm) for x, y in zip(left, right))
    denominator = math.sqrt(sum((x - lm) ** 2 for x in left) *
                            sum((y - rm) ** 2 for y in right))
    return numerator / denominator if denominator else (1.0 if left == right else 0.0)


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    n = min(len(left), len(right))
    if n < 1:
        return 0.0
    left, right = left[:n], right[:n]
    denom = math.sqrt(sum(x * x for x in left) * sum(y * y for y in right))
    return sum(x * y for x, y in zip(left, right)) / denom if denom else 0.0


def _aligned_envelope_similarity(source_env: list[float], converted_env: list[float],
                                 *, source_duration_s: float) -> float:
    best = _correlation(source_env, converted_env)
    for lag in (1, 2, 3, 4):
        if len(source_env) > lag + 2 and len(converted_env) > lag + 2:
            best = max(best,
                       _correlation(source_env[lag:], converted_env[:-lag]),
                       _correlation(source_env[:-lag], converted_env[lag:]))
    if source_duration_s < 1.5:
        best = max(best, _cosine_similarity(source_env, converted_env))
        for lag in (1, 2, 3, 4):
            if len(source_env) > lag + 1 and len(converted_env) > lag + 1:
                best = max(best,
                           _cosine_similarity(source_env[lag:], converted_env[:-lag]),
                           _cosine_similarity(source_env[:-lag], converted_env[lag:]))
    return best


def preservation_metrics(source_wav: str | Path, converted_wav: str | Path,
                         *, max_duration_delta_s: float = 0.15) -> dict:
    source, source_rate = _read_pcm(source_wav)
    converted, converted_rate = _read_pcm(converted_wav)
    source_duration = len(source) / source_rate
    converted_duration = len(converted) / converted_rate
    source_env = _envelope(source, source_rate)
    converted_env = _envelope(converted, converted_rate)
    correlation = _aligned_envelope_similarity(
        source_env, converted_env, source_duration_s=source_duration)
    source_voiced = sum(v > 500 for v in source_env) / max(1, len(source_env))
    converted_voiced = sum(v > 500 for v in converted_env) / max(1, len(converted_env))
    clipping = sum(abs(value) >= 32760 for value in converted) / max(1, len(converted))
    delta = abs(converted_duration - source_duration)
    problems = []
    if not converted or not any(converted):
        problems.append("converted audio is silent")
    if delta > max_duration_delta_s:
        problems.append(f"duration delta {delta:.3f}s exceeds {max_duration_delta_s:.3f}s")
    if correlation < 0.50:
        problems.append(f"envelope correlation {correlation:.3f} is below 0.500")
    if clipping > 0.05:
        problems.append(f"clipping ratio {clipping:.3f} exceeds 0.050")
    return {"source_duration_s": source_duration,
            "converted_duration_s": converted_duration,
            "duration_delta_s": delta, "envelope_correlation": correlation,
            "voiced_ratio_delta": converted_voiced - source_voiced,
            "clipping_ratio": clipping, "problems": problems}


def _audio_files(path: Path, recursive: bool) -> list[Path]:
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise FileNotFoundError(f"RVC input not found: {path}")
    files = path.rglob("*.wav") if recursive else path.glob("*.wav")
    return sorted(item for item in files if item.is_file())


def convert_batch(input_path: str | Path, output_path: str | Path,
                  model_dir: str | Path, *, params: RvcParams = RvcParams(),
                  rvc_python: str | Path = DEFAULT_RVC_PYTHON,
                  rvc_root: str | Path = DEFAULT_RVC_ROOT,
                  tmp_dir: str | Path = DEFAULT_TMP_DIR,
                  hf_home: str | Path = DEFAULT_HF_HOME,
                  check_model_hash: bool = False, timeout: int = 1800,
                  runner=subprocess.run) -> dict:
    model = verify_rvc_model(model_dir, check_hash=check_model_hash)
    source_path, output_path = Path(input_path), Path(output_path)
    recursive = source_path.is_dir()
    command = build_rvc_command(model["model_path"], source_path, output_path,
                                index_path=model["index_path"], params=params,
                                rvc_python=rvc_python, rvc_root=rvc_root,
                                recursive=recursive, seed=params.seed)
    env = build_rvc_env(rvc_root=rvc_root, tmp_dir=tmp_dir, hf_home=hf_home)
    result = runner(command, env=env, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"RVC conversion failed ({result.returncode}): {result.stderr}")
    sources = _audio_files(source_path, recursive)
    items = []
    for source in sources:
        if source_path.is_file():
            target = output_path if output_path.suffix.lower() == ".wav" else output_path.with_suffix(".wav")
        else:
            target = output_path / source.relative_to(source_path).with_suffix(".wav")
        if not target.is_file():
            raise FileNotFoundError(f"RVC output missing: {target}")
        metrics = preservation_metrics(source, target)
        if metrics["problems"]:
            raise ValueError(f"RVC preservation QA failed for {source}: {metrics['problems']}")
        items.append({"input_path": source, "output_path": target, **metrics})
    return {"model": model, "items": items, "command": command,
            "seed": params.seed, "returncode": 0}
