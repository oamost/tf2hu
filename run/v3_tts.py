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

from pathlib import Path

from pipeline import drama3_adapter
from run.tts_batch import _plan_rows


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