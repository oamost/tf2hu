"""Isolated A/B harness for the Drama 3 model, the audio.cpp binary and the sampling options.

It generates takes into ``state/drama3_ab/<label>/`` and NEVER writes ``tts/``, ``state/lines.tsv`` or the review
tables, so it is safe next to production data.  The same line text, reference clip and seed are used for every
variant, so only the variant (model file, binary, ``top_k``, expert offload) differs.

    # 100 round-2 clips with the current production engine/model (the V2 GGUF):
    python -m run.drama3_ab run --label v2_k30 --sample 100 --seed 1
    # the same clips with a higher top_k (the audio.cpp author blames top_k=30 for silent takes):
    python -m run.drama3_ab run --label v2_k4097 --sample 100 --seed 1 --top-k 4097
    # the v0.9.7 binary (its sha256 is accepted for this run only):
    python -m run.drama3_ab run --label v2_cpp097 --sample 100 --seed 1 \
        --cli thirdparty/audio.cpp-drama3-v097/app/audiocpp_cli --spec thirdparty/audio.cpp-drama3-v097/model_specs/fish_drama3.json
    python -m run.drama3_ab report --labels v2_k30 v2_k4097 v2_cpp097

``run`` needs the GPU (the owner's go): ~22 s/clip. ``report`` is pure Python and compares the variants and the V1
takes of the round-2 clips (the first raw ``d3_a15x.wav`` in ``state/review/fix_work/cands/<id>/``: the V1 baseline,
the V1 GGUF itself is deleted) by duration ratio to the original English clip, failures and VRAM.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import functools
import json
import random
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

from common import paths
from pipeline import drama3_adapter
from pipeline.synthesis_request import Sampling
from run import tts_batch

ATTEMPT = 900                 # a seed namespace of its own: never collides with production attempts
ROUND2 = 31
OUT_ROOT = paths.STATE / "drama3_ab"
CANDIDATES = paths.STATE / "review" / "candidates.json"
CAND_DIR = paths.STATE / "review" / "fix_work" / "cands"
RAW_TAKES = ("d3_a151.wav", "d3_a152.wav", "d3_a153.wav")
COLUMNS = ("id", "label", "ok", "reason", "seconds", "orig_seconds", "ratio")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def pick_ids(candidates: dict, count: int, seed: int, *, round_no: int = ROUND2,
             speakers: set[str] | None = None) -> list[str]:
    """``count`` random clip ids of the round that have takes, sorted (reproducible for a seed)."""
    pool = sorted(cid for cid, rec in candidates.items()
                  if rec.get("round") == round_no and rec.get("takes")
                  and (not speakers or rec.get("speaker") in speakers))
    return sorted(random.Random(seed).sample(pool, min(count, len(pool))))


def duration_ratio(seconds: float, original: float) -> float | None:
    """Take length over the original English clip length (None when either is unknown)."""
    if not seconds or not original or original <= 0:
        return None
    return seconds / original


def summarise(rows: list[dict]) -> dict:
    """Counts and the duration-ratio distribution of one variant's result rows."""
    ok = [row for row in rows if str(row.get("ok")) in ("1", "True", "true")]
    ratios = [float(row["ratio"]) for row in ok if row.get("ratio") not in (None, "")]
    return {
        "clips": len(rows), "ok": len(ok), "failed": len(rows) - len(ok),
        "median_ratio": statistics.median(ratios) if ratios else None,
        "mean_ratio": statistics.fmean(ratios) if ratios else None,
        "share_over_1_2": (sum(1 for r in ratios if r > 1.2) / len(ratios)) if ratios else None,
        "share_over_1_5": (sum(1 for r in ratios if r > 1.5) / len(ratios)) if ratios else None,
    }


def paired_delta(variant: dict[str, float], baseline: dict[str, float]) -> dict:
    """Per-clip comparison of two {id: seconds} maps over the ids both have: median variant/baseline length."""
    shared = sorted(set(variant) & set(baseline))
    ratios = [variant[i] / baseline[i] for i in shared if variant[i] and baseline[i]]
    return {"paired": len(ratios), "median_vs_baseline": statistics.median(ratios) if ratios else None,
            "shorter_share": (sum(1 for r in ratios if r < 1.0) / len(ratios)) if ratios else None}


def with_top_k(request, top_k: int | None):
    """The request with another ``top_k`` (the seed and every other sampling value stay)."""
    if top_k is None:
        return request
    return dataclasses.replace(request, sampling=dataclasses.replace(request.sampling, top_k=top_k))


class VramSampler(threading.Thread):
    """Polls ``nvidia-smi`` and keeps the peak used memory in MiB (best effort, never raises)."""

    def __init__(self, period: float = 2.0):
        super().__init__(daemon=True)
        self.period, self.peak, self._stop_event = period, 0, threading.Event()

    def run(self):
        while not self._stop_event.is_set():
            try:
                out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                     capture_output=True, text=True, timeout=10).stdout
                self.peak = max(self.peak, max(int(x) for x in out.split()))
            except Exception:  # noqa: BLE001 - monitoring must not break a run
                pass
            self._stop_event.wait(self.period)

    def stop(self) -> int:
        self._stop_event.set()
        return self.peak


# ---------------------------------------------------------------------------
# run: generate into the isolated directory
# ---------------------------------------------------------------------------

def allow_alternate_assets(cli: Path, spec: Path) -> None:
    """Accept this binary/spec for the current process only (the pins describe the production build)."""
    drama3_adapter.verify_pinned_assets = functools.partial(
        drama3_adapter.verify_pinned_assets,
        expected_cli_sha256=drama3_adapter._sha256(Path(cli)),
        expected_spec_sha256=drama3_adapter._sha256(Path(spec)))


def build_requests(ids, lines: dict, english: dict, out_dir: Path, *, top_k, attempt=ATTEMPT):
    requests = []
    for clip_id in ids:
        row = lines[clip_id]
        used, english_text, _ = tts_batch.reference_decision(row, english)
        target = out_dir / f"{clip_id}.wav"
        request = tts_batch.build_request(row, english_text=english_text, use_reference=used, target=target,
                                          seed=tts_batch.seed_for(clip_id, attempt))
        requests.append(with_top_k(request, top_k))
    return requests


def generate(requests, args, staging: Path) -> tuple[dict, dict]:
    """Run in chunks; a failed chunk is retried clip by clip. Returns ({id: item}, {id: reason})."""
    items, failures = {}, {}
    kwargs = {"staging_dir": str(staging), "cpu_expert_layers": args.layers, "expert_cache_size": args.cache_slots,
              "threads": args.threads}
    if args.model:
        kwargs["model_path"] = args.model
    if args.cli:
        kwargs["cli_path"] = args.cli
    if args.spec:
        kwargs["spec_path"] = args.spec
    for start in range(0, len(requests), args.chunk):
        chunk = requests[start:start + args.chunk]
        try:
            result = drama3_adapter.run_sequence(chunk, **kwargs)
            items.update({item["line_id"]: item for item in result.get("items", [])})
        except Exception:  # noqa: BLE001 - isolate the bad line(s)
            for request in chunk:
                try:
                    result = drama3_adapter.run_sequence([request], **kwargs)
                    items.update({item["line_id"]: item for item in result.get("items", [])})
                except Exception as exc:  # noqa: BLE001
                    history = getattr(exc, "attempt_history", {}).get(request.line_id) or [{}]
                    failures[request.line_id] = str(history[-1].get("status") or type(exc).__name__)
        print(f"  {min(start + args.chunk, len(requests))}/{len(requests)}", file=sys.stderr, flush=True)
    return items, failures


def cmd_run(args) -> int:
    lines = {row["id"]: row for row in tts_batch.read_rows(paths.STATE / "lines.tsv") if row.get("id")}
    english = tts_batch.load_english(paths.STATE / "english.tsv")
    if args.ids_file:
        ids = [x for x in Path(args.ids_file).read_text().split() if x in lines]
    else:
        ids = pick_ids(json.loads(CANDIDATES.read_text(encoding="utf-8")), args.sample, args.seed)
    if not ids:
        print("no clips", file=sys.stderr)
        return 2
    if args.cli:
        allow_alternate_assets(Path(args.cli), Path(args.spec) if args.spec else drama3_adapter.DEFAULT_SPEC_PATH)
    out_dir = Path(args.out) if args.out else OUT_ROOT / args.label
    if out_dir.resolve().is_relative_to(paths.TTS.resolve()):
        print("refusing to write inside tts/", file=sys.stderr)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    requests = build_requests(ids, lines, english, out_dir, top_k=args.top_k)
    sampler = VramSampler()
    sampler.start()
    started = time.monotonic()
    items, failures = generate(requests, args, out_dir / "staging")
    wall = time.monotonic() - started
    peak = sampler.stop()
    rows = []
    for clip_id in ids:
        item = items.get(clip_id)
        seconds = float(item.get("audio_duration_ms") or 0) / 1000.0 if item else 0.0
        original = float(lines[clip_id].get("original_duration_sec") or 0)
        ratio = duration_ratio(seconds, original)
        rows.append({"id": clip_id, "label": args.label, "ok": 1 if item else 0,
                     "reason": "" if item else failures.get(clip_id, "missing"),
                     "seconds": f"{seconds:.3f}", "orig_seconds": f"{original:.3f}",
                     "ratio": "" if ratio is None else f"{ratio:.3f}"})
    table = out_dir / "results.tsv"
    with table.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    meta = {"label": args.label, "top_k": args.top_k, "layers": args.layers, "cache_slots": args.cache_slots,
            "cli": str(args.cli or drama3_adapter.DEFAULT_CLI_PATH), "model": str(args.model or drama3_adapter.DEFAULT_MODEL_PATH),
            "wall_s": round(wall, 1), "s_per_clip": round(wall / len(ids), 2), "peak_vram_mib": peak,
            "attempt_seed_namespace": ATTEMPT}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    stats = summarise(rows)
    print(json.dumps({**meta, **stats}, indent=1))
    return 0


# ---------------------------------------------------------------------------
# report: compare variants and the V1 baseline
# ---------------------------------------------------------------------------

def read_results(label: str, root: Path = OUT_ROOT) -> tuple[list[dict], dict]:
    folder = Path(root) / label
    with (folder / "results.tsv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    meta_path = folder / "meta.json"
    return rows, (json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {})


def baseline_seconds(ids, cand_dir: Path = CAND_DIR) -> dict[str, float]:
    """Length of the first raw V1 take (``d3_a151/152/153``) of each clip, from the WAV header."""
    import wave
    out = {}
    for clip_id in ids:
        for name in RAW_TAKES:
            path = Path(cand_dir) / clip_id / name
            if path.is_file():
                try:
                    with wave.open(str(path)) as handle:
                        out[clip_id] = handle.getnframes() / handle.getframerate()
                except (wave.Error, EOFError):
                    pass
                break
    return out


def cmd_report(args) -> int:
    tables = {label: read_results(label) for label in args.labels}
    any_rows = next(iter(tables.values()))[0]
    base = baseline_seconds([row["id"] for row in any_rows])
    lines = {row["id"]: float(row.get("original_duration_sec") or 0)
             for row in tts_batch.read_rows(paths.STATE / "lines.tsv") if row.get("id")}
    base_rows = [{"ok": 1, "ratio": f"{duration_ratio(base[i], lines.get(i, 0)):.3f}"}
                 for i in base if duration_ratio(base[i], lines.get(i, 0)) is not None]
    print("variant       ok/clips  failed  median_ratio  share>1.2  share>1.5  s/clip  vram_MiB  vs_V1(median, shorter)")
    s = summarise(base_rows)
    print(f"V1 baseline   {s['ok']}/{len(base)}   -       {s['median_ratio']:.3f}         {s['share_over_1_2']:.2f}       "
          f"{s['share_over_1_5']:.2f}       -       -         -")
    for label, (rows, meta) in tables.items():
        s = summarise(rows)
        seconds = {row["id"]: float(row["seconds"]) for row in rows if str(row.get("ok")) == "1"}
        paired = paired_delta(seconds, base)
        median = f"{s['median_ratio']:.3f}" if s["median_ratio"] is not None else "-"
        print(f"{label:13s} {s['ok']}/{s['clips']}   {s['failed']:<6d}  {median:12s}  "
              f"{s['share_over_1_2'] or 0:.2f}       {s['share_over_1_5'] or 0:.2f}       "
              f"{meta.get('s_per_clip', '-')}    {meta.get('peak_vram_mib', '-')}      "
              f"{paired['median_vs_baseline'] and round(paired['median_vs_baseline'], 3)}, {paired['shorter_share'] and round(paired['shorter_share'], 2)}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="generate (needs the GPU)")
    run.add_argument("--label", required=True)
    run.add_argument("--sample", type=int, default=100)
    run.add_argument("--seed", type=int, default=1)
    run.add_argument("--ids-file", help="whitespace separated clip ids instead of a random sample")
    run.add_argument("--top-k", type=int, default=None, help="override Sampling.top_k (production: 30)")
    run.add_argument("--layers", type=int, default=drama3_adapter.CPU_EXPERT_LAYERS_BF16_24GB)
    run.add_argument("--cache-slots", type=int, default=32)
    run.add_argument("--threads", type=int, default=4)
    run.add_argument("--chunk", type=int, default=24)
    run.add_argument("--model")
    run.add_argument("--cli")
    run.add_argument("--spec")
    run.add_argument("--out")
    report = sub.add_parser("report", help="compare variants and the V1 baseline")
    report.add_argument("--labels", nargs="+", required=True)
    args = parser.parse_args(argv)
    return cmd_run(args) if args.command == "run" else cmd_report(args)


if __name__ == "__main__":
    raise SystemExit(main())
