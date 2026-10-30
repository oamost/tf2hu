"""GPU-exclusive, report-producing runner for the Drama 3 feasibility spike."""

from __future__ import annotations

import argparse
from array import array
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import threading
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
DISPLAY_ALLOWLIST = {"kwin_wayland", "Xorg", "Xwayland"}
MAX_DISPLAY_VRAM_MIB = 1024
QUERY_COMPUTE = ["nvidia-smi", "--query-compute-apps=pid,used_memory,process_name",
                 "--format=csv,noheader,nounits"]
QUERY_GPU = ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free",
             "--format=csv,noheader,nounits"]


def _log(level: str, event: str, *, detail: str, log_path: Path,
         session: str | None) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    safe = " ".join(str(detail).split())
    line = f"[{now}] [{session or os.environ.get('TF2HU_SESSION', 'spike')}] [SPIKE] [{level}] event={event} detail={safe}\n"
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def _run_text(runner, command: list[str]):
    try:
        result = runner(command, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"nvidia-smi failed: {exc}") from exc
    if result.returncode:
        raise RuntimeError(f"nvidia-smi failed ({result.returncode}): {result.stderr.strip()}")
    return result.stdout


def check_gpu_exclusive(*, query_cmd: list[str] | None = None,
                        gpu_info_cmd: list[str] | None = None,
                        runner=subprocess.run, self_pid: int | None = None,
                        log_path: Path = ROOT / "log.txt",
                        session: str | None = None) -> dict:
    query_cmd = query_cmd or QUERY_COMPUTE
    gpu_info_cmd = gpu_info_cmd or QUERY_GPU
    self_pid = os.getpid() if self_pid is None else self_pid
    try:
        compute = _run_text(runner, query_cmd)
        gpu = _run_text(runner, gpu_info_cmd)
        values = [part.strip() for part in next(csv.reader([gpu]))]
        if len(values) < 4:
            raise RuntimeError(f"unexpected GPU info: {gpu.strip()}")
        device_name, total, used, free = values[:4]
        display, contenders = [], []
        for fields in csv.reader(compute.splitlines()):
            if len(fields) < 3:
                continue
            pid_text, memory_text, process = (part.strip() for part in fields[:3])
            try:
                pid, used_mib = int(pid_text), int(float(memory_text))
            except ValueError:
                continue
            record = {"pid": pid, "process_name": process, "used_mib": used_mib}
            if pid == self_pid:
                continue
            if Path(process).name in DISPLAY_ALLOWLIST and used_mib < MAX_DISPLAY_VRAM_MIB:
                display.append(record)
            else:
                contenders.append(record)
        if contenders:
            detail = "; ".join(f"pid={r['pid']} process_name={r['process_name']} used_mib={r['used_mib']}"
                               for r in contenders)
            _log("FAIL", "gpu-busy", detail=detail, log_path=log_path, session=session)
            raise RuntimeError(f"GPU is not exclusive: {detail}")
        record = {"clean": True, "device_name": device_name,
                  "total_mib": int(float(total)), "baseline_used_mib": int(float(used)),
                  "free_mib": int(float(free)), "display_processes": display}
        _log("INFO", "gpu-clean", detail=f"device={device_name} total_mib={total} used_mib={used} free_mib={free}",
             log_path=log_path, session=session)
        return record
    except RuntimeError as exc:
        if "gpu-busy" not in str(exc):
            _log("FAIL", "gpu-busy", detail=str(exc), log_path=log_path, session=session)
        raise


def check_gpu_capacity(*, min_free_mib: int = 22900,
                       query_cmd: list[str] | None = None,
                       gpu_info_cmd: list[str] | None = None,
                       runner=subprocess.run, self_pid: int | None = None,
                       log_path: Path = ROOT / "log.txt",
                       session: str | None = None) -> dict:
    """Production gate: the device must have room, not be exclusively ours.

    The spike gate exists so benchmark numbers are comparable. A production run
    only needs enough free VRAM for its own peak, so desktop processes that hold
    a few hundred MiB may stay resident.
    """
    query_cmd = query_cmd or QUERY_COMPUTE
    gpu_info_cmd = gpu_info_cmd or QUERY_GPU
    self_pid = os.getpid() if self_pid is None else self_pid
    try:
        compute = _run_text(runner, query_cmd)
        gpu = _run_text(runner, gpu_info_cmd)
        values = [part.strip() for part in next(csv.reader([gpu]))]
        if len(values) < 4:
            raise RuntimeError(f"unexpected GPU info: {gpu.strip()}")
        device_name, total, used, free = values[:4]
        residents = []
        for fields in csv.reader(compute.splitlines()):
            if len(fields) < 3:
                continue
            pid_text, memory_text, process = (part.strip() for part in fields[:3])
            try:
                pid, used_mib = int(pid_text), int(float(memory_text))
            except ValueError:
                continue
            if pid == self_pid:
                continue
            residents.append({"pid": pid, "process_name": process, "used_mib": used_mib})
        free_mib = int(float(free))
        if free_mib < min_free_mib:
            detail = ("; ".join(f"pid={r['pid']} process_name={r['process_name']} used_mib={r['used_mib']}"
                                for r in residents) or "no compute apps reported")
            _log("FAIL", "gpu-capacity", detail=f"free_mib={free_mib} required={min_free_mib} residents={detail}",
                 log_path=log_path, session=session)
            raise RuntimeError(f"GPU has {free_mib} MiB free, {min_free_mib} MiB required: {detail}")
        record = {"clean": True, "exclusive": not residents, "device_name": device_name,
                  "total_mib": int(float(total)), "baseline_used_mib": int(float(used)),
                  "free_mib": free_mib, "residents": residents}
        _log("INFO", "gpu-capacity",
             detail=f"device={device_name} free_mib={free_mib} required={min_free_mib} "
                    f"residents={len(residents)}",
             log_path=log_path, session=session)
        return record
    except RuntimeError as exc:
        if "gpu-capacity" not in str(exc):
            _log("FAIL", "gpu-capacity", detail=str(exc), log_path=log_path, session=session)
        raise


class DeviceVramSampler:
    """Best-effort device-wide and compute-app VRAM sampler."""
    def __init__(self, *, runner=subprocess.run, interval: float = 0.5):
        self.runner = runner
        self.interval = interval
        self.peak_device_mib = None
        self.peak_compute_mib = None
        self._stop = threading.Event()
        self._thread = None

    def _sample(self):
        try:
            device = self.runner(["nvidia-smi", "--query-gpu=memory.used",
                                  "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10)
            if device.returncode == 0:
                value = int(float(device.stdout.splitlines()[0].split()[0]))
                self.peak_device_mib = max(self.peak_device_mib or 0, value)
            apps = self.runner(QUERY_COMPUTE, capture_output=True, text=True, timeout=10)
            if apps.returncode == 0:
                values = []
                for fields in csv.reader(apps.stdout.splitlines()):
                    if len(fields) > 1:
                        try:
                            values.append(int(float(fields[1].strip())))
                        except ValueError:
                            pass
                self.peak_compute_mib = max(self.peak_compute_mib or 0, sum(values))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    def _poll(self):
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(self.interval)

    def start(self):
        self._thread = threading.Thread(target=self._poll, daemon=True, name="spike-vram")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
        return {"peak_device_mib": self.peak_device_mib,
                "peak_compute_mib": self.peak_compute_mib}


def _pcm(path: str | Path, *, runner=subprocess.run) -> tuple[array, int]:
    try:
        with wave.open(str(path), "rb") as wav:
            channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
            raw = wav.readframes(wav.getnframes())
        if width != 2:
            raise ValueError("only 16-bit PCM WAV is supported directly")
        samples = array("h"); samples.frombytes(raw)
        if sys.byteorder != "little":
            samples.byteswap()
        if channels > 1:
            samples = array("h", (sum(samples[i:i + channels]) // channels
                                   for i in range(0, len(samples), channels)))
        if rate != 16000:
            # FFmpeg handles resampling; this branch also handles unusual PCM WAVs.
            return _decode_ffmpeg(path, runner=runner)
        return samples, rate
    except (wave.Error, OSError):
        return _decode_ffmpeg(path, runner=runner)


def _decode_ffmpeg(path, *, runner=subprocess.run):
    result = runner(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000",
                     "-f", "s16le", "-"], capture_output=True, timeout=60)
    if result.returncode:
        raise RuntimeError(f"ffmpeg decode failed for {path}: {result.stderr!r}")
    samples = array("h"); samples.frombytes(result.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples, 16000


def _features(samples: array, rate: int) -> dict:
    frame = max(1, rate // 50)
    energies, crossings, bands = [], 0, [0.0] * 8
    voiced = 0
    freqs = (80, 140, 240, 400, 650, 1050, 1700, 2800)
    coeffs = [2.0 * math.cos(2.0 * math.pi * f / rate) for f in freqs]
    for start in range(0, len(samples), frame):
        chunk = samples[start:start + frame]
        if not chunk:
            continue
        n = len(chunk)
        energy = sum(value * value for value in chunk) / n
        energies.append(energy)
        voiced += energy > 10000
        crossings += sum((a < 0) != (b < 0) for a, b in zip(chunk, chunk[1:]))
        # Goertzel 8-band energy projection (exact DFT magnitude squared at freqs).
        for idx, coeff in enumerate(coeffs):
            s1 = 0.0
            s2 = 0.0
            for value in chunk:
                s0 = value + coeff * s1 - s2
                s2 = s1
                s1 = s0
            power = s1 * s1 + s2 * s2 - coeff * s1 * s2
            bands[idx] += max(0.0, power) / (n * n)
    duration = len(samples) / rate
    return {"duration_s": duration,
            "rms": math.sqrt(sum(v * v for v in samples) / max(1, len(samples))),
            "voiced_frame_ratio": voiced / max(1, len(energies)),
            "zero_crossing_rate": crossings / max(1, len(samples)),
            "spectral_bands": [math.log1p(value) for value in bands]}


def analyze_wav_vs_reference(output_path: str | Path, original_audio_path: str | Path,
                             original_seconds: float, *, text: str = "",
                             runner=subprocess.run) -> dict:
    output, rate = _pcm(output_path, runner=runner)
    original, original_rate = _pcm(original_audio_path, runner=runner)
    generated_features = _features(output, rate)
    reference_features = _features(original, original_rate)
    a, b = generated_features["spectral_bands"], reference_features["spectral_bands"]
    denom = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    cosine = sum(x * y for x, y in zip(a, b)) / denom if denom else 0.0
    duration = generated_features["duration_s"]
    syllables = sum(char.lower() in "aeiouáéíóöőúüű" for char in text)
    return {"output_duration_s": duration, "original_seconds": original_seconds,
            "duration_ratio": duration / original_seconds if original_seconds else None,
            "syllable_rate": syllables / duration if duration else None,
            "voiced_frame_ratio": generated_features["voiced_frame_ratio"],
            "zero_crossing_rate": generated_features["zero_crossing_rate"],
            "spectral_bands": generated_features["spectral_bands"],
            "spectral_cosine": cosine, "rms": generated_features["rms"]}


def _mean(values):
    values = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    return statistics.fmean(values) if values else None


def _percentile(values, percentile):
    values = sorted(values)
    if not values:
        return None
    index = (len(values) - 1) * percentile
    lower = math.floor(index); upper = math.ceil(index)
    return values[lower] + (values[upper] - values[lower]) * (index - lower)


def summarize_spike(items: list[dict], meta_rows: list[dict], gpu_clean_at_start: dict,
                    *, cpu_expert_layers: int, vram: dict | None = None) -> dict:
    by_output = {row.get("output_path"): row for row in meta_rows}
    enriched = []
    for item in items:
        meta = by_output.get(item.get("output_path"), {})
        enriched.append({**meta, **item})
    rtf = [float(item["rtf"]) for item in enriched if item.get("rtf") is not None]
    wall = [float(item["wall_ms"]) for item in enriched if item.get("wall_ms") is not None]
    durations = [float(item["audio_duration_ms"]) / 1000 for item in enriched
                 if item.get("audio_duration_ms") is not None]
    arm_rows = {}
    for row in enriched:
        arm_rows.setdefault(row.get("arm", "unknown"), []).append(row)
    t39 = {}
    for speaker in sorted({r.get("speaker") for r in meta_rows if r.get("arm") == "t39_listening"}):
        rows = [r for r in enriched if r.get("arm") == "t39_listening" and r.get("speaker") == speaker]
        t39[speaker] = {
            "count": len(rows),
            "paths": [r.get("output_path") for r in rows],
            "mean_rtf": _mean([r.get("rtf") for r in rows]),
            "mean_duration_ratio": _mean([r.get("duration_ratio") for r in rows]),
            "mean_spectral_cosine": _mean([r.get("spectral_cosine") for r in rows]),
            "mean_syllable_rate": _mean([r.get("syllable_rate") for r in rows]),
            "mean_voiced_frame_ratio": _mean([r.get("voiced_frame_ratio") for r in rows]),
            "reached_limit_count": sum(1 for r in rows if r.get("reached_limit")),
        }
    # Include carry-only voice owners even though they have no synthesis request.
    from mapping.reference_set import spike_stimuli
    for stimulus in spike_stimuli():
        summary = t39.setdefault(stimulus.speaker, {"count": 0, "paths": [],
                                                     "carried_count": 0,
                                                     "carried_paths": []})
        summary.setdefault("carried_count", 0)
        summary.setdefault("carried_paths", [])
        if stimulus.mode == "carry":
            summary["carried_count"] += 1
            summary["carried_paths"].append(str(ROOT / "input" / "sound" / "vo" / stimulus.clip_id))
    ref_summary = {}
    for count in (1, 3, 5):
        rows = [r for r in enriched if r.get("arm") == "ref_sensitivity" and r.get("ref_count") == count]
        ref_summary[str(count)] = {"count": len(rows), "mean_rtf": _mean([r.get("rtf") for r in rows]),
                                   "mean_wall_ms": _mean([r.get("wall_ms") for r in rows]),
                                   "mean_duration_ratio": _mean([r.get("duration_ratio") for r in rows]),
                                   "mean_spectral_cosine": _mean([r.get("spectral_cosine") for r in rows])}
    variance = {}
    for speaker in sorted({r.get("speaker") for r in enriched if r.get("arm") == "take_variance"}):
        rows = [r for r in enriched if r.get("speaker") == speaker and r.get("arm") == "take_variance"]
        def cv(key):
            vals = [float(r[key]) for r in rows if r.get(key) is not None]
            return statistics.pstdev(vals) / statistics.fmean(vals) if len(vals) > 1 and statistics.fmean(vals) else None
        def pairwise_cosine():
            vectors = [r.get("spectral_bands") for r in rows if r.get("spectral_bands")]
            scores = []
            for index, left in enumerate(vectors):
                for right in vectors[index + 1:]:
                    denominator = math.sqrt(sum(x * x for x in left) * sum(y * y for y in right))
                    if denominator:
                        scores.append(sum(x * y for x, y in zip(left, right)) / denominator)
            return _mean(scores)
        variance[speaker] = {"duration_cv": cv("audio_duration_ms"), "rms_cv": cv("rms"),
                             "pairwise_spectral_cosine": pairwise_cosine()}
    accent_rows = [r for r in meta_rows if r.get("arm", "").startswith("accent_ab_")]
    accent_by_line = {}
    for row in enriched:
        if row.get("arm") in {"accent_ab_baseline", "accent_ab_treatment"}:
            accent_by_line.setdefault(row["line_id"], {})[row["arm"]] = row
    duration_deltas = []
    for pair in accent_by_line.values():
        if "accent_ab_baseline" in pair and "accent_ab_treatment" in pair:
            before = pair["accent_ab_baseline"].get("output_duration_s")
            after = pair["accent_ab_treatment"].get("output_duration_s")
            if before is not None and after is not None:
                duration_deltas.append(after - before)
    return {"gpu_clean_at_start": gpu_clean_at_start,
            "vram": {"baseline_device_mib": gpu_clean_at_start.get("baseline_used_mib"),
                     "peak_device_mib": (vram or {}).get("peak_device_mib"),
                     "peak_compute_mib": (vram or {}).get("peak_compute_mib"),
                     "peak_rss_mb": max((r.get("peak_rss_mb", 0) or 0 for r in items), default=0),
                     "cpu_expert_layers": cpu_expert_layers},
            "rtf": {"count": len(rtf), "min": min(rtf) if rtf else None,
                    "p50": _percentile(rtf, .5), "p95": _percentile(rtf, .95),
                    "max": max(rtf) if rtf else None,
                    "overall_wall_s": sum(wall) / 1000, "overall_audio_s": sum(durations),
                    "overall_rtf": sum(wall) / 1000 / sum(durations) if sum(durations) else None},
            "t39_speakers": t39, "ref_sensitivity": ref_summary,
            "take_variance": {"speakers": variance,
                              "mean_duration_cv": _mean([r["duration_cv"] for r in variance.values()]),
                              "mean_rms_cv": _mean([r["rms_cv"] for r in variance.values()])},
            "accent_ab": {"paired_trials": len(accent_rows) // 2,
                          "baseline_mean_rtf": _mean([r.get("rtf") for r in enriched if r.get("arm") == "accent_ab_baseline"]),
                          "treatment_mean_rtf": _mean([r.get("rtf") for r in enriched if r.get("arm") == "accent_ab_treatment"]),
                          "mean_duration_delta_s": _mean(duration_deltas),
                          "baseline_paths": [r["output_path"] for r in accent_rows if r["arm"] == "accent_ab_baseline"],
                          "treatment_paths": [r["output_path"] for r in accent_rows if r["arm"] == "accent_ab_treatment"],
                          "manifest_path": None}}


def _blind_manifest(meta_rows: list[dict], output: Path) -> dict:
    groups = {}
    for row in meta_rows:
        arm = row.get("arm", "")
        if arm in {"accent_ab_baseline", "accent_ab_treatment"}:
            groups.setdefault((row["speaker"], row["line_id"]), {})[arm] = row["output_path"]
    key, rows = {}, []
    for (speaker, line_id), pair in sorted(groups.items()):
        if len(pair) != 2:
            continue
        order = "baseline_first" if int(hashlib.sha256(line_id.encode()).hexdigest(), 16) % 2 == 0 else "treatment_first"
        key[line_id] = order
        first, second = ((pair["accent_ab_baseline"], pair["accent_ab_treatment"])
                         if order == "baseline_first" else
                         (pair["accent_ab_treatment"], pair["accent_ab_baseline"]))
        rows.append((speaker, line_id, first, second))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("speaker", "line_id", "A", "B"))
        writer.writerows(rows)
    return {"path": str(output), "trial_count": len(rows), "key": key}


def run_spike(*, out_dir: str | Path = ROOT / "bin/staging/spike_drama3",
              report_out: str | Path | None = ROOT / "state/spike_drama3_report.json",
              accent_manifest_out: str | Path | None = ROOT / "state/spike_drama3_accent_ab.tsv",
              limit_t39: int | None = None, skip_accent_ab: bool = False,
              cpu_expert_layers: int = 14, dry_run: bool = False,
              skip_gpu_check: bool = False, gpu_check: dict | None = None,
              runner=subprocess.run, adapter=None) -> dict:
    from mapping.reference_set import build_spike_requests
    requests, metadata = build_spike_requests(out_dir=out_dir,
                                              include_accent_ab=not skip_accent_ab)
    if limit_t39 is not None:
        kept = 0; selected_req, selected_meta = [], []
        for req, meta in zip(requests, metadata):
            if meta["arm"] == "t39_listening":
                if kept >= limit_t39:
                    continue
                kept += 1
            selected_req.append(req); selected_meta.append(meta)
        requests, metadata = selected_req, selected_meta
    counts = {}
    for meta in metadata:
        counts[meta["arm"]] = counts.get(meta["arm"], 0) + 1
    gpu = gpu_check if gpu_check is not None else check_gpu_exclusive() if not skip_gpu_check else {"clean": False}
    if not gpu.get("clean"):
        raise RuntimeError("GPU exclusivity was not established")
    if dry_run:
        for arm, count in sorted(counts.items()):
            print(f"{arm}: {count}")
        if report_out:
            return {"request_counts": counts, "requests": len(requests)}
        return {"request_counts": counts, "requests": len(requests)}
    if adapter is None:
        from pipeline import drama3_adapter as adapter
    sampler = DeviceVramSampler(runner=runner); sampler.start()
    started = time.monotonic()
    try:
        result = adapter.run_sequence(
            requests, staging_dir=out_dir, cpu_expert_layers=cpu_expert_layers,
            runner=runner)
    finally:
        vram = sampler.stop()
    items = []
    for item in result.get("items", []):
        copy = dict(item)
        try:
            meta = next(m for m in metadata if m["output_path"] == copy.get("output_path"))
            analysis = analyze_wav_vs_reference(copy["output_path"], meta["original_audio_path"],
                                                 meta["original_seconds"], text=meta.get("hungarian", ""),
                                                 runner=runner)
            copy.update(analysis)
            copy["arm"] = meta["arm"]; copy["speaker"] = meta["speaker"]
            copy["line_id"] = meta["line_id"]; copy["ref_count"] = meta["ref_count"]
            copy["role"] = meta.get("role")
        except (StopIteration, OSError, RuntimeError, wave.Error):
            pass
        items.append(copy)
    report = summarize_spike(items, metadata, gpu, cpu_expert_layers=cpu_expert_layers,
                             vram=vram)
    report["items"] = items
    blind = None
    if accent_manifest_out:
        blind = _blind_manifest(metadata, Path(accent_manifest_out))
        report["accent_ab"].update(blind)
    report["request_counts"] = counts
    report["elapsed_s"] = time.monotonic() - started
    report["adapter_result"] = {k: v for k, v in result.items() if k != "items"}
    if report_out:
        path = Path(report_out); path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2,
                                   default=str) + "\n",
                        encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit-t39", type=int)
    parser.add_argument("--skip-accent-ab", action="store_true")
    parser.add_argument("--cpu-expert-layers", type=int, default=14)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "bin/staging/spike_drama3")
    parser.add_argument("--report-out", type=Path, default=ROOT / "state/spike_drama3_report.json")
    parser.add_argument("--accent-manifest-out", type=Path,
                        default=ROOT / "state/spike_drama3_accent_ab.tsv")
    args = parser.parse_args(argv)
    try:
        report = run_spike(out_dir=args.out_dir, report_out=args.report_out,
                           accent_manifest_out=args.accent_manifest_out,
                           limit_t39=args.limit_t39, skip_accent_ab=args.skip_accent_ab,
                           cpu_expert_layers=args.cpu_expert_layers, dry_run=args.dry_run)
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"spike failed: {exc}", file=sys.stderr)
        return 1
    if args.dry_run:
        return 0
    print(json.dumps({"request_counts": report.get("request_counts"),
                      "report": str(args.report_out)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
