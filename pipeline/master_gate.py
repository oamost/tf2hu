"""Whisper check of the clips that mastering sped up (README VI.1b).

Speeding a clip up by up to x1.20 changes its rhythm, so a take that the verify
gate accepted before mastering can come back unintelligible.  For every
mastered clip whose table row has ``speed`` > 1.0 this gate transcribes the
mastered WAV (``paths.MASTERED/<speaker>/<rel>.wav``) and scores it against the
reference text of the take's NEWEST ``state/tts_verify/<speaker>.tsv`` row,
with ``run.tts_verify.evaluate`` (the same length-aware limits as the gate that
accepted the take).  That table is read only, never written.

A sped-up clip whose gate verdict is ``bad`` while its source take passed is
``revert``; everything else is ``keep``.  The revert list is what
``pipeline.mastering --no-speedup-ids`` re-masters with speed 1.0.

    python -m pipeline.master_gate --speaker heavy [--only-sped]

Writes ``state/master_gate/<speaker>.tsv`` (``id speed wer verdict``) and
``state/master_gate/<speaker>.revert.txt``.  Torch lives only in the rvc_env
python, so the transcriber is ``run.tts_verify.whisper_transcriber`` (built
lazily) and is injectable for the tests.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from common import paths
from pipeline import mastering
from run import tts_verify
from run.tts_batch import relative_clip

COLUMNS = ("id", "speed", "wer", "verdict")
SPEED_CLASSES = ("speedup", "capped")


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def speed_of(row) -> float:
    """The ``speed`` cell of a mastering row; 0.0 when blank or unreadable (an old table)."""
    try:
        return float((row.get("speed") or "").strip() or 0.0)
    except ValueError:
        return 0.0


def base_class(row) -> str:
    """``stretch_class`` without its ``+atempo`` / ``+plain`` flag."""
    return (row.get("stretch_class") or "").split("+")[0].strip()


def select_rows(rows, *, only_sped: bool = False) -> list[dict]:
    """Mastering rows that were sped up (``speed`` > 1.0), sorted by id.

    ``only_sped`` additionally requires a speed class (``speedup`` / ``capped``),
    so a row re-mastered with ``--no-speedup-ids`` never sneaks back in.
    """
    selected = [row for row in rows if row.get("id") and speed_of(row) > 1.0]
    if only_sped:
        selected = [row for row in selected if base_class(row) in SPEED_CLASSES]
    return sorted(selected, key=lambda row: row["id"])


def newest_rows(path: Path) -> dict[str, dict]:
    """The newest (last) row per id of an append-only table."""
    newest: dict[str, dict] = {}
    for row in tts_verify.read_table(Path(path)):
        if row.get("id"):
            newest[row["id"]] = row
    return newest


def verdict_of(ref_text: str, hypothesis: str, source_ok: bool) -> dict:
    """Score one sped-up clip; ``revert`` when it fails while the source take passed."""
    gate = tts_verify.evaluate(ref_text, hypothesis)
    return {"wer": gate["wer"],
            "verdict": "revert" if gate["verdict"] == "bad" and source_ok else "keep"}


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def write_gate(state: Path, speaker: str, scored) -> tuple[Path, Path]:
    """``(table, revert list)`` under ``state/master_gate``."""
    folder = Path(state) / "master_gate"
    folder.mkdir(parents=True, exist_ok=True)
    table = folder / f"{speaker}.tsv"
    lines = ["\t".join(COLUMNS)]
    lines += ["\t".join((item["id"], f"{item['speed']:.3f}", f"{item['wer']:.4f}",
                         item["verdict"])) for item in scored]
    table.write_text("\n".join(lines) + "\n", encoding="utf-8")
    revert = folder / f"{speaker}.revert.txt"
    revert.write_text("".join(f"{item['id']}\n" for item in scored
                              if item["verdict"] == "revert"), encoding="utf-8")
    return table, revert


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

def run(*, speaker: str, only_sped: bool = False, state_root=None, mastered_root=None,
        transcribe=None, batch_size: int = tts_verify.DEFAULT_BATCH_SIZE) -> int:
    """Gate one speaker's sped-up clips; returns 0 (the result is a table)."""
    if not mastering.SLUG.match(speaker or ""):
        raise ValueError("speaker must be a lowercase slug")
    state = Path(state_root) if state_root is not None else Path(paths.STATE)
    mastered = Path(mastered_root) if mastered_root is not None else Path(paths.MASTERED)
    rows = select_rows(mastering.read_table(mastering.table_path(speaker, state)).values(),
                       only_sped=only_sped)
    verified = newest_rows(state / "tts_verify" / f"{speaker}.tsv")

    planned, missing, no_ref = [], 0, 0
    for row in rows:
        clip = mastered / speaker / (relative_clip(row["path"]) + ".wav")
        reference = (verified.get(row["id"], {}).get("ref_text") or "").strip()
        if not clip.is_file():
            missing += 1
            continue
        if not reference:
            no_ref += 1
            continue
        planned.append((row, clip, reference))

    if planned:
        transcriber = transcribe if transcribe is not None else tts_verify.whisper_transcriber(
            batch_size=batch_size)
        hypotheses = transcriber([clip for _, clip, _ in planned])
        if len(hypotheses) != len(planned):
            raise ValueError(f"transcriber returned {len(hypotheses)} texts "
                             f"for {len(planned)} clips")
    else:
        hypotheses = []

    scored = []
    for (row, _, reference), hypothesis in zip(planned, hypotheses):
        source_ok = (verified[row["id"]].get("verdict") or "").strip() == "ok"
        result = verdict_of(reference, hypothesis, source_ok)
        scored.append({"id": row["id"], "speed": speed_of(row),
                       "wer": result["wer"], "verdict": result["verdict"]})

    table, revert = write_gate(state, speaker, scored)
    reverted = [item["id"] for item in scored if item["verdict"] == "revert"]
    print(f"speaker={speaker} checked={len(scored)} keep={len(scored) - len(reverted)} "
          f"revert={len(reverted)} missing={missing} no_ref={no_ref} table={table}", flush=True)
    if reverted:
        head = ", ".join(reverted[:5])
        print(f"revert: {head}{' ...' if len(reverted) > 5 else ''} -> {revert}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Whisper check of the sped-up mastered clips (VI.1b)")
    parser.add_argument("--speaker", required=True, help="speaker slug")
    parser.add_argument("--only-sped", action="store_true",
                        help="only rows whose class is speedup/capped (default: every "
                             "row with speed > 1.0)")
    args = parser.parse_args(argv)
    if not mastering.SLUG.match(args.speaker):
        parser.error("speaker must be a lowercase slug")
    return run(speaker=args.speaker, only_sped=args.only_sped)


if __name__ == "__main__":
    raise SystemExit(main())
