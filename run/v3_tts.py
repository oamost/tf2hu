"""Pipeline v3 TTS step: five takes per line in one Drama 3 batch (plan task 5).

``plan_takes`` gives every take of every row its own line id (``<id>~<label>``),
so the documented ``seed_for`` yields a distinct seed per take and the engine
results stay distinct too; targets land in ``raw_root/<label>/<speaker>/<rel>.wav``.

``synthesize`` makes ONE engine call with all requests; a dead call is bisected
(halve and retry, like ``run_resilient`` in run.tts_batch) so a single bad take
is recorded (``ok=False``) instead of taking its neighbours down.  No GPU work
happens here: the runner is injected (default ``pipeline.drama3_adapter.run_sequence``).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

from pipeline import drama3_adapter
from run.tts_batch import _plan_rows


# Sampling ladder (owner 2026-12-08: the five base takes barely differed; only the seed varied, on top of temperature 1.0 / top_p 0.9 /
# top_k 30 and the same English reference clip, which pins the prosody).  Position 0 is the old baseline; later takes sample wider, and
# the last two run WITHOUT the English reference (prosody from text and tags only).  F-J mirror A-E so that the swap statistics
# (run.v3_swaps compares A-E with F-J) compare like with like.  Not measured on the GPU (no pilot by owner decision): tune here.
TAKE_PROFILES = {
    0: dict(temperature=1.00, top_p=0.90, top_k=30, reference=True),     # A / F: the old baseline
    1: dict(temperature=1.15, top_p=0.95, top_k=50, reference=True),     # B / G
    2: dict(temperature=1.30, top_p=0.97, top_k=80, reference=True),     # C / H
    3: dict(temperature=1.15, top_p=0.95, top_k=50, reference=False),    # D / I
    4: dict(temperature=1.40, top_p=1.00, top_k=100, reference=False),   # E / J
}


def profile_for(label: str) -> dict:
    """The sampling profile of a take label (A-E, F-J and the original takes K-O share the ladder; an unknown label gets the baseline)."""
    for group in ("ABCDE", "FGHIJ", "KLMNO"):
        if label in group:
            return TAKE_PROFILES[group.index(label)]
    return TAKE_PROFILES[0]


def _apply_profile(plan: dict, label: str) -> None:
    prof = profile_for(label)
    request = plan["request"]
    sampling = dataclasses.replace(request.sampling, temperature=prof["temperature"], top_p=prof["top_p"], top_k=prof["top_k"])
    request = dataclasses.replace(request, sampling=sampling)
    if not prof["reference"] and plan.get("reason") != "two_voice":      # two-voice rows always keep their references
        request = dataclasses.replace(request, references=())
        plan["used"], plan["reason"] = False, "profile_no_reference"
    plan["request"] = request


def plan_takes(batch_rows: list[dict], speaker: str, takes: list[tuple[str, str]],
               raw_root: Path, english: dict, input_root: Path | None = None,
               table=()) -> list[dict]:
    """One plan per (take, row).

    ``takes`` = ``[(label, text_field)]``: labels A-E are the five primary takes
    of the same reviewed text, F-H alternative-text takes.  Each plan copy has
    ``id = <id>~<label>`` and ``tts_text = row[text_field]``, plus the extra keys
    ``line_id`` (the original row id) and ``label``.
    """
    plans = []
    for label, field in takes:
        for row in batch_rows:
            copy = {**row, "id": f"{row['id']}~{label}",
                    "tts_text": row.get(field) or row.get("tts_text") or ""}
            for plan in _plan_rows([copy], speaker, 0,
                                   Path(raw_root) / label, input_root, english, table):
                plan["line_id"] = row["id"]
                plan["label"] = label
                _apply_profile(plan, label)
                plans.append(plan)
    return plans


def _take_key(plan: dict) -> str:
    return f"{plan['line_id']}~{plan['label']}"


def _error_text(exc: Exception) -> str:
    stderr = getattr(exc, "stderr", None)
    if stderr:
        return (f"rc={getattr(exc, 'returncode', '?')} stderr_tail="
                + " ".join(str(stderr).split())[-170:])
    return str(exc)[:200]


def synthesize(plans: list[dict], *, runner=None, staging_dir,
               cpu_expert_layers=None, threads: int = 4) -> dict[str, dict]:
    """Render every plan with one engine call; bisect dead calls.

    Returns ``{<line_id>~<label>: {"ok", "path", "duration_s", "error"}}``; a
    single failing take is recorded, never raised.
    """
    runner = runner or drama3_adapter.run_sequence
    if cpu_expert_layers is None:                  # never pass None to the engine: 14 CPU expert layers fit the 24 GB card (tts_batch default)
        cpu_expert_layers = drama3_adapter.CPU_EXPERT_LAYERS_BF16_24GB
    results: dict[str, dict] = {}

    def record(plan, exc):
        results[_take_key(plan)] = {"ok": False, "path": "", "duration_s": 0.0,
                                    "error": _error_text(exc)}

    def run_chunk(chunk):
        if not chunk:
            return
        try:
            result = runner([plan["request"] for plan in chunk],
                            staging_dir=str(staging_dir),
                            cpu_expert_layers=cpu_expert_layers, threads=threads)
        except Exception as exc:  # a dead call must not stop the other takes
            if len(chunk) == 1:
                record(chunk[0], exc)
                return
            middle = len(chunk) // 2
            run_chunk(chunk[:middle])
            run_chunk(chunk[middle:])
            return
        items = {item["line_id"]: item for item in result.get("items", [])}
        for plan in chunk:
            item = items.get(plan["row"]["id"])
            if item is None:
                record(plan, RuntimeError("no item returned by the engine"))
                continue
            results[_take_key(plan)] = {
                "ok": True,
                "path": item.get("output_path") or str(plan["target"]),
                "duration_s": float(item.get("audio_duration_ms") or 0.0) / 1000.0,
                "error": ""}

    run_chunk(plans)
    return results