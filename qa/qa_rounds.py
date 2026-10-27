"""Repeat-free, stratified owner listening rounds for completed production takes.

The production ledger identifies accepted takes; metadata absent from its entries
is joined from mapping.path_map. State records *offers*, even if no owner verdict
arrives. Review TSVs are explicit input, never inferred from browser localStorage.
Intervals are Wilson binomial intervals for descriptive estimates, not a guarantee
of independent identically distributed sampling across speaker/variant strata.
Optional automated measurements are listening context, never acceptance verdicts
or a new pass/fail gate; only the owner's explicit judgment counts as a verdict.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
import hashlib
import json
import math
from pathlib import Path

from qa.audio_qa import inspect_audio_file


REPO = Path(__file__).resolve().parents[1]
FIELDS = ("date", "speaker", "line_id", "verdict", "note")
VARIANTS = ("base", "compmode", "mvm_normal", "mvm_giant", "pyro_mask")
Z = 1.96


def _rank(seed: int, round_number: int, speaker: str, line_id: str) -> str:
    return hashlib.sha256(f"{seed}:{round_number}:{speaker}:{line_id}".encode()).hexdigest()


def select_round(items, *, round_number, per_speaker, seed):
    """Choose new takes per speaker; ``offered`` marks any earlier offer, pending or judged.

    Duration thirds are calculated per speaker on all supplied takes (stable
    strata across rounds), then variant/bucket queues are traversed round-robin.
    Input order never affects selection. Return selected rows and shortfalls.
    """
    if round_number < 1 or per_speaker < 1:
        raise ValueError("round number and per_speaker must be positive")
    by_speaker = {}
    seen = set()
    for row in items:
        key = row["line_id"]
        if key in seen:
            raise ValueError(f"duplicate take identity: {key}")
        seen.add(key)
        by_speaker.setdefault(row["speaker"], []).append(row)
    selected, exhausted = [], {}
    for speaker, rows in sorted(by_speaker.items()):
        available = [row for row in rows if not row.get("offered") and not row.get("verdict")]
        if len(available) < per_speaker:
            exhausted[speaker] = {"requested": per_speaker, "available": len(available)}
        ordered = sorted(rows, key=lambda r: (float(r["seconds"]), r["line_id"]))
        buckets = {row["line_id"]: min(2, index * 3 // len(ordered))
                   for index, row in enumerate(ordered)}
        queues = {}
        for row in available:
            queues.setdefault((row.get("variant") or "base", buckets[row["line_id"]]), []).append(row)
        for rows_in_queue in queues.values():
            rows_in_queue.sort(key=lambda row: (_rank(seed, round_number, speaker,
                                                      row["line_id"]), row["line_id"]))
        variants = sorted({name for name, _ in queues}, key=lambda name: (
            VARIANTS.index(name) if name in VARIANTS else len(VARIANTS), name))
        # One from each variant before a second from any variant; bucket order
        # within each variant rotates with the round's seed.
        if variants:
            rotation = int(_rank(seed, round_number, speaker, "variants"), 16) % len(variants)
            variants = variants[rotation:] + variants[:rotation]
        per_variant = {}
        for variant in variants:
            buckets_for_variant = sorted(bucket for name, bucket in queues if name == variant)
            rotation = int(_rank(seed, round_number, speaker, variant), 16) % len(buckets_for_variant)
            per_variant[variant] = (buckets_for_variant[rotation:]
                                    + buckets_for_variant[:rotation])
        keys = [(variant, per_variant[variant][index])
                for index in range(max(map(len, per_variant.values()), default=0))
                for variant in variants if index < len(per_variant[variant])]
        picked = 0
        while picked < per_speaker and any(queues.values()):
            for key in keys:
                if picked >= per_speaker:
                    break
                if queues[key]:
                    selected.append(queues[key].pop(0))
                    picked += 1
    return {"selected": selected, "exhausted": exhausted}


def _estimate(rows):
    total = len(rows)
    reviewed = [row for row in rows if row.get("verdict") in ("ok", "bad")]
    n = len(reviewed)
    ok = sum(row["verdict"] == "ok" for row in reviewed)
    bad = n - ok
    if n:
        p = ok / n
        divisor = 1 + Z * Z / n
        midpoint = (p + Z * Z / (2 * n)) / divisor
        radius = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / divisor
        interval = [max(0.0, midpoint - radius), min(1.0, midpoint + radius)]
    else:
        p, interval = None, None
    return {"population": total, "reviewed": n, "ok": ok, "bad": bad,
            "pass_rate": p, "interval_95": interval,
            "sampling_fraction": n / total if total else 0.0}


def summarise(verdicts):
    """Summarise one row per corpus take; unreviewed rows have no verdict."""
    rows = list(verdicts)
    speakers = sorted({row["speaker"] for row in rows})
    for row in rows:
        if row.get("verdict") not in (None, "ok", "bad"):
            raise ValueError(f"unknown verdict: {row['verdict']}")
    return {"speakers": {speaker: _estimate([row for row in rows if row["speaker"] == speaker])
                         for speaker in speakers}, "overall": _estimate(rows)}


def read_verdicts(path):
    """Read owner TSV; no silent dropping of malformed or duplicate judgments."""
    with Path(path).open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t", strict=True)
        if reader.fieldnames != list(FIELDS):
            raise ValueError(f"verdict header must be {' '.join(FIELDS)}")
        rows, seen = [], set()
        for row in reader:
            if set(row) != set(FIELDS) or any(value is None for value in row.values()):
                raise ValueError("missing or extra verdict TSV column")
            try:
                if date.fromisoformat(row["date"]).isoformat() != row["date"]:
                    raise ValueError("noncanonical date")
            except ValueError as error:
                raise ValueError(f"invalid verdict date: {row['date']}") from error
            if not row["speaker"] or not row["line_id"]:
                raise ValueError("speaker and line_id are required")
            if row["verdict"] not in ("ok", "bad"):
                raise ValueError(f"unknown verdict: {row['verdict']}")
            key = (row["date"], row["line_id"])
            if key in seen:
                raise ValueError(f"duplicate date/line_id verdict: {key}")
            seen.add(key)
            rows.append(row)
    return rows


def empty_state():
    return {"version": 1, "rounds": {}, "offered": {}, "verdicts": {}}


def load_state(path):
    path = Path(path)
    state = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else empty_state()
    if (not isinstance(state, dict) or state.get("version") != 1
            or any(not isinstance(state.get(key), dict) for key in ("rounds", "offered", "verdicts"))):
        raise ValueError("invalid round-state JSON")
    if not set(state["verdicts"]).issubset(state["offered"]):
        raise ValueError("round-state lost offers for reviewed takes")
    return state


def save_state(path, state):
    path = Path(path)
    staging = path.with_name("round-state.next.json")
    try:
        staging.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def ingest_verdicts(state, verdicts):
    """Return a new state; refuse unoffered or contradictory historical verdicts."""
    new = {**state, "verdicts": dict(state["verdicts"])}
    seen = set()
    for row in verdicts:
        line_id = row["line_id"]
        key = (row["date"], line_id)
        if key in seen:
            raise ValueError(f"duplicate date/line_id verdict: {key}")
        seen.add(key)
        if row["verdict"] not in ("ok", "bad"):
            raise ValueError(f"unknown verdict: {row['verdict']}")
        offered = state["offered"].get(line_id)
        if not offered or offered["speaker"] != row["speaker"]:
            raise ValueError(f"unoffered or wrong-speaker verdict: {line_id}")
        prior = new["verdicts"].get(line_id)
        if prior and prior != row:
            raise ValueError(f"already reviewed take cannot be replaced: {line_id}")
        new["verdicts"][line_id] = dict(row)
    return new


def add_round(state, selection, *, round_number, per_speaker, seed):
    """Freeze round assignment; never mutate or discard earlier offers/verdicts."""
    key = str(round_number)
    if key in state["rounds"]:
        raise ValueError(f"round {round_number} already exists")
    if round_number != len(state["rounds"]) + 1:
        raise ValueError("rounds must be created sequentially")
    offered = dict(state["offered"])
    for row in selection["selected"]:
        line_id = row["line_id"]
        if line_id in offered:
            raise ValueError(f"already offered take: {line_id}")
        offered[line_id] = {"speaker": row["speaker"], "round": round_number,
                            "output_sha256": row["output_sha256"]}
    return {**state, "offered": offered,
            "rounds": {**state["rounds"], key: {
                "seed": seed, "per_speaker": per_speaker,
                "line_ids": [row["line_id"] for row in selection["selected"]],
                "exhausted": selection["exhausted"]}}}


def _digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def ledger_items(ledger_path, *, input_root=REPO / "input", output_root=REPO / "output"):
    """Read completed ledger takes; join missing production fields from game map."""
    ledger = json.loads(Path(ledger_path).read_text(encoding="utf-8"))
    if not isinstance(ledger, dict):
        raise ValueError("production ledger must be a speaker map")
    catalogue = None
    result = []
    for speaker, entries in sorted(ledger.items()):
        if not isinstance(entries, dict):
            raise ValueError(f"invalid production ledger speaker: {speaker}")
        for line_id, take in sorted(entries.items()):
            if not isinstance(take, dict) or take.get("rejected") or not take.get("output_sha256"):
                continue
            if not {"rel_path", "seconds", "variant"}.issubset(take):
                if catalogue is None:
                    from mapping.path_map import by_line_id
                    catalogue = by_line_id(input_root=input_root, output_root=output_root)
                entry = catalogue.get(line_id)
                if entry is None or entry.speaker != speaker or entry.verdict != "translate":
                    raise ValueError(f"ledger identity missing/mismatched in path map: {speaker}/{line_id}")
                from mapping.variant_profiles import resolve_line_dsp_variant
                rel_path, seconds = entry.rel_path, entry.seconds
                variant = resolve_line_dsp_variant(rel_path, speaker=speaker)
            else:
                rel_path, seconds, variant = take["rel_path"], take["seconds"], take["variant"]
            rel = Path(rel_path)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"unsafe output path: {rel_path}")
            output = Path(output_root) / "sound/vo" / rel
            english = Path(input_root) / "sound/vo" / rel
            if not output.is_file() or not english.is_file():
                raise ValueError(f"missing production or English audio: {line_id}")
            result.append({"speaker": speaker, "line_id": line_id, "rel_path": rel.as_posix(),
                           "seconds": float(seconds), "variant": variant,
                           "output_sha256": take["output_sha256"],
                           "english_audio": str(english.resolve()),
                           "hungarian_audio": str(output.resolve()),
                           "english_text": take.get("english", ""),
                           "hungarian_text": take.get("hungarian", "")})
    return result


def _cards(selection):
    return [{"id": row["line_id"], "speaker": row["speaker"],
             "kind": row["variant"], "english_audio": row["english_audio"],
             "hungarian_audio": row["hungarian_audio"],
             "english_text": row["english_text"], "hungarian_text": row["hungarian_text"]}
            for row in selection]


def measure_take(hungarian_path, english_path, expected_seconds):
    """Return read-only audio measurements and a compact note; never score acceptance."""
    hungarian = inspect_audio_file(hungarian_path, target_seconds=expected_seconds)
    english = inspect_audio_file(english_path)
    measurements = {"hungarian": hungarian, "english": english,
                    "expected_seconds": expected_seconds}
    errors = []
    for name, metric in (("Hungarian", hungarian), ("English", english)):
        if not metric.get("readable"):
            reason = ("missing file" if not metric.get("exists") else
                      f"unreadable audio: {metric.get('error') or 'decode failed'}")
            errors.append(f"{name} {reason}")
    if errors:
        measurements["error"] = "; ".join(errors)
        return measurements, f"Audio measurement error: {measurements['error']}"
    ratio = hungarian["duration_ratio"]
    slot = (f"{expected_seconds:.2f}s slot ({ratio:.0%})" if ratio is not None
            else "slot unavailable")
    note = (f"{hungarian['duration_s']:.2f}s vs {slot} · "
            f"clip {hungarian['clipping_ratio']:.1%} · "
            f"silence {hungarian['leading_silence_s']:.2f}/"
            f"{hungarian['trailing_silence_s']:.2f}s · "
            f"~{hungarian['approx_lufs']:.1f} LUFS (EN ~{english['approx_lufs']:.1f})")
    return measurements, note


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--round", type=int, required=True)
    parser.add_argument("--per-speaker", type=int, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--verdicts", type=Path, help="explicit owner TSV: date, speaker, line_id, verdict, note")
    parser.add_argument("--input-root", type=Path, default=REPO / "input")
    parser.add_argument("--output-root", type=Path, default=REPO / "output")
    parser.add_argument("--measure", action="store_true", help="add read-only audio measurements to card notes")
    args = parser.parse_args(argv)
    try:
        root = args.root.resolve()
        if (root == (REPO / "output").resolve() or (REPO / "output").resolve() in root.parents):
            raise ValueError("--root cannot be inside output/")
        if args.round < 1 or args.per_speaker < 1:
            raise ValueError("round and per-speaker must be positive")
        state_path = root / "round-state.json"
        state = load_state(state_path)
        items = ledger_items(args.ledger, input_root=args.input_root, output_root=args.output_root)
        indexed = {row["line_id"]: row for row in items}
        for line_id, offer in state["offered"].items():
            row = indexed.get(line_id)
            if row is None or row["speaker"] != offer["speaker"] or row["output_sha256"] != offer["output_sha256"]:
                raise ValueError(f"previously offered take absent or changed: {line_id}")
            if _digest(Path(row["hungarian_audio"])) != offer["output_sha256"]:
                raise ValueError(f"previously offered take bytes changed: {line_id}")
        if args.verdicts:
            state = ingest_verdicts(state, read_verdicts(args.verdicts))
        for row in items:
            row["offered"] = row["line_id"] in state["offered"]
        key = str(args.round)
        if key in state["rounds"]:
            previous = state["rounds"][key]
            if (previous["seed"], previous["per_speaker"]) != (args.seed, args.per_speaker):
                raise ValueError("existing round cannot change its seed or count")
            selected = [indexed[line_id] for line_id in previous["line_ids"]]
            exhausted = previous["exhausted"]
        else:
            if (root / f"round-{args.round}-selection.json").exists() or (
                    root / f"round-{args.round}-cards.json").exists():
                raise ValueError("round files exist without their round-state entry")
            choice = select_round(items, round_number=args.round,
                                  per_speaker=args.per_speaker, seed=args.seed)
            selected, exhausted = choice["selected"], choice["exhausted"]
            for row in selected:
                if _digest(Path(row["hungarian_audio"])) != row["output_sha256"]:
                    raise ValueError(f"production take hash mismatch: {row['line_id']}")
            state = add_round(state, choice, round_number=args.round,
                              per_speaker=args.per_speaker, seed=args.seed)
        selection_path = root / f"round-{args.round}-selection.json"
        cards_path = root / f"round-{args.round}-cards.json"
        # Do not overwrite an already-published selection with a different one.
        selection = {"round": args.round, "seed": args.seed,
                     "per_speaker": args.per_speaker,
                     "selected": [{key: value for key, value in row.items() if key != "offered"}
                                  for row in selected],
                     "exhausted": exhausted}
        cards = _cards(selected)
        if args.measure:
            for card, row in zip(cards, selected):
                _, card["notes"] = measure_take(row["hungarian_audio"], row["english_audio"],
                                                row["seconds"])
        for path, content in ((selection_path, selection), (cards_path, cards)):
            if path.is_file() and json.loads(path.read_text(encoding="utf-8")) != content:
                raise ValueError(f"published round file differs: {path}")
        root.mkdir(parents=True, exist_ok=True)
        for path, content in ((selection_path, selection), (cards_path, cards)):
            if not path.is_file():
                path.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        save_state(state_path, state)
        estimate = summarise([{**row, "verdict": state["verdicts"].get(row["line_id"], {}).get("verdict")}
                              for row in items])
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"qa rounds failed: {error}\n")
    print(f"selected={len(selected)} exhausted={json.dumps(exhausted, sort_keys=True)}")
    print(f"estimate={json.dumps(estimate, sort_keys=True)}")
    for path in (selection_path, cards_path, state_path):
        print(f"written: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
