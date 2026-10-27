"""Deterministic, diverse listening-sample selection for one speaker.

The owner's pre-production gate is ten varied lines per speaker, heard against
the English original. "Varied" has to mean something measurable, so a sample is
spread over the two axes that actually change a take:

* the line variant (base speech, competitive-mode callout, MvM robot, MvM giant,
  Pyro mask) because each one goes through a different DSP stage, and
* the line duration, because a two-word bark and a six-second announcement fail
  in different ways.

Selection is a pure function of the plan and a seed: the same plan and seed
always return the same ten lines, so two runs are comparable and a re-render
after a model change shows the model's effect rather than a different script.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_COUNT = 10
DEFAULT_SEED = 42
# A take shorter than this cannot demonstrate voice identity and trips the
# production duration guard, so it is not a useful audition line.
DEFAULT_MIN_SECONDS = 0.8
# "Ha ha ha!" and screams cannot show voice identity, so a sample needs words.
DEFAULT_MIN_WORDS = 2
_WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)


def _word_count(text: str) -> int:
    return len(_WORD.findall(str(text or "")))


def _has_content_word(text: str, minimum: int = 4) -> bool:
    """A laugh or a bark has only short repeated syllables, not a real word."""
    return any(len(word) >= minimum for word in _WORD.findall(str(text or "")))
# Variant priority: the plain voice first, then each distinct DSP path.
VARIANT_ORDER = ("base", "compmode", "mvm_normal", "mvm_giant", "pyro_mask")
DURATION_BUCKETS = 3


def _rank(seed: int, line_id: str) -> str:
    return hashlib.sha256(f"{seed}:{line_id}".encode("utf-8")).hexdigest()


def _seconds(row: dict) -> float:
    try:
        return float(row.get("seconds") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _spread_by_duration(rows: list[dict]) -> list[dict]:
    """Interleave short, long, medium so consecutive picks never cluster."""
    ordered = sorted(rows, key=_seconds)  # stable: keeps the seed-derived order
    buckets: list[list[dict]] = [[] for _ in range(DURATION_BUCKETS)]
    if not ordered:
        return []
    low, high = _seconds(ordered[0]), _seconds(ordered[-1])
    span = high - low
    for row in ordered:
        index = (DURATION_BUCKETS - 1 if span <= 0
                 else min(DURATION_BUCKETS - 1,
                          int((_seconds(row) - low) / span * DURATION_BUCKETS)))
        buckets[index].append(row)
    interleaved: list[dict] = []
    while any(buckets):
        for bucket in buckets:
            if bucket:
                interleaved.append(bucket.pop(0))
    return interleaved


def _unique_texts(rows: list[dict]) -> list[dict]:
    """Prefer distinct Hungarian lines; repeats move to the back as a fallback."""
    seen, unique, repeats = set(), [], []
    for row in rows:
        key = " ".join(str(row.get("hungarian", "")).split()).casefold()
        if key and key in seen:
            repeats.append(row)
        else:
            seen.add(key)
            unique.append(row)
    return unique + repeats


def select_samples(lines: list[dict], *, count: int = DEFAULT_COUNT,
                   seed: int = DEFAULT_SEED,
                   min_seconds: float = DEFAULT_MIN_SECONDS,
                   min_words: int = DEFAULT_MIN_WORDS) -> list[dict]:
    """Return up to ``count`` deterministically chosen, diverse plan rows.

    Lines shorter than ``min_seconds`` or carrying fewer than ``min_words``
    words are avoided because they cannot carry a voice identity and would be
    rejected by the production duration guard; if that filter leaves too few,
    the short or wordless ones are used as a documented fallback rather than
    returning an incomplete sample silently.

    Raises ValueError for a non-positive count so a caller cannot ask for an
    empty sample and mistake it for a passing one.
    """
    if count <= 0:
        raise ValueError("count must be positive")
    usable = [row for row in lines
              if _seconds(row) >= min_seconds
              and _word_count(row.get("hungarian", "")) >= min_words
              and _has_content_word(row.get("hungarian", ""))]
    if len(usable) < count:
        usable = [row for row in lines
                  if _seconds(row) >= min_seconds
                  and _word_count(row.get("hungarian", "")) >= min_words]
    if len(usable) < count:
        usable = [row for row in lines if _seconds(row) >= min_seconds]
    if len(usable) < count:
        usable = list(lines)
    ranked = _unique_texts(sorted(usable, key=lambda row: _rank(seed, str(row.get("line_id", "")))))
    by_variant: dict[str, list[dict]] = {}
    for row in ranked:
        by_variant.setdefault(str(row.get("variant") or "base"), []).append(row)
    variants = ([name for name in VARIANT_ORDER if name in by_variant]
                + sorted(name for name in by_variant if name not in VARIANT_ORDER))
    queues = {name: _spread_by_duration(by_variant[name]) for name in variants}
    chosen: list[dict] = []
    while len(chosen) < count and any(queues[name] for name in variants):
        for name in variants:
            if len(chosen) >= count:
                break
            if queues[name]:
                chosen.append(queues[name].pop(0))
    return chosen


def describe(row: dict) -> dict:
    """The stable record written to the selection file and the page manifest."""
    return {"line_id": row["line_id"], "speaker": row.get("voice_speaker") or row.get("speaker", ""),
            "variant": row.get("variant", "base"), "seconds": _seconds(row),
            "rel_path": row.get("rel_path", ""), "tags": row.get("tags", ""),
            "delivery": row.get("delivery", "")}


def selection_document(count: int, seed: int, per_speaker: dict[str, list[dict]]) -> dict:
    return {"count": count, "seed": seed,
            "speakers": {speaker: [describe(row) for row in rows]
                         for speaker, rows in sorted(per_speaker.items())}}


def page_items(per_speaker: dict[str, list[dict]], *, rendered: dict[str, Path],
               input_root: Path, speaker_names: list[str],
               identity: dict[str, dict] | None = None) -> list[dict]:
    """Build the ``qa/listening_page.py`` manifest, English beside Hungarian.

    ``identity`` optionally maps a line id to its measured speaker-identity score
    (``score``, ``ceiling``, ``ratio_to_ceiling``), so a card can show the
    measurement next to the audio instead of leaving it in a separate report.
    """
    items = []
    for speaker in speaker_names:
        for row in per_speaker.get(speaker, []):
            take = rendered.get(row["line_id"])
            if take is None:
                continue
            item = {
                "id": f"{speaker}:{row['line_id']}",
                "speaker": speaker,
                "kind": f"identity-{row.get('variant', 'base')}",
                "english_audio": str((Path(input_root) / "sound/vo" / row["rel_path"]).resolve()),
                "hungarian_audio": str(Path(take).resolve()),
                "english_text": row.get("english", ""),
                "hungarian_text": row.get("hungarian", ""),
            }
            measured = (identity or {}).get(row["line_id"])
            if measured:
                item["identity_score"] = measured.get("score")
                item["identity_ceiling"] = measured.get("ceiling")
                item["identity_ratio"] = measured.get("ratio_to_ceiling")
            items.append(item)
    return items


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speakers", nargs="+", default=None)
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--selection-out", default="bin/staging/audition/selection.json")
    args = parser.parse_args(argv)

    from mapping.reference_set import PRODUCTION_SPEAKERS
    from run.generate_dub import plan_speaker

    speakers = args.speakers or list(PRODUCTION_SPEAKERS)
    per_speaker = {}
    for speaker in speakers:
        plan = plan_speaker(speaker, require_rvc=True)
        if plan["blocked_reason"]:
            raise RuntimeError(f"{speaker}: {plan['blocked_reason']}")
        per_speaker[speaker] = select_samples(plan["pending_lines"], count=args.count,
                                              seed=args.seed)
    target = Path(args.selection_out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(selection_document(args.count, args.seed, per_speaker),
                                 indent=1, sort_keys=True) + "\n", encoding="utf-8")
    for speaker in speakers:
        rows = per_speaker[speaker]
        variants = ",".join(sorted({row.get("variant", "base") for row in rows}))
        print(f"{speaker}\t{len(rows)}\t{variants}")
    print(f"written: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
