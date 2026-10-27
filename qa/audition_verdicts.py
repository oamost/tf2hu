"""Validate audition clipboard findings against rendered takes before owner sign-off.

The clipboard TSV does not carry model identity. Capture the model hash alongside
the export and pass --model-sha256 speaker=hash for every flagged speaker; without
this independent provenance, stale flags cannot be distinguished from fresh ones.
Recommendations are proposals, never substitutes for the owner's own judgment.
"""

import argparse
import csv
from datetime import date as Date
import json
from pathlib import Path
import re
import sys

from qa.signoff import DEFAULT_RECORD, SignoffStore, VERDICTS


FLAG_COLUMNS = ("id", "speaker", "kind", "verdict", "preference", "note")
TAKE_COLUMNS = ("line_id", "speaker", "model_sha256", "voice_donor")
HASH = re.compile(r"[0-9a-f]{64}\Z")


def _rows(path, required):
    with Path(path).open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", strict=True)
        if reader.fieldnames is None or not set(required).issubset(reader.fieldnames):
            raise ValueError(f"{path}: expected columns {', '.join(required)}")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError(f"{path}: duplicate columns")
        rows = list(reader)
    for index, row in enumerate(rows, 2):
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"{path} row {index}: malformed TSV row")
    return rows


def summarise_flags(flags, takes):
    """Pure, sorted per-speaker counts; every provided finding needs current hash proof.

    Accept is recommended only when every take is explicitly marked ok. A bad
    line recommends reject; incomplete judgment recommends pending, never accept.
    """
    indexed, groups = {}, {}
    for number, row in enumerate(takes, 2):
        label = f"audition.tsv row {number} ({row.get('speaker')}:{row.get('line_id')})"
        speaker, line_id = row.get("speaker"), row.get("line_id")
        if not speaker or not line_id:
            raise ValueError(f"{label}: missing speaker/line id")
        key = (speaker, line_id)
        if key in indexed:
            raise ValueError(f"{label}: duplicate line id (first at row {indexed[key][0]})")
        model = row.get("model_sha256")
        if not isinstance(model, str) or not HASH.fullmatch(model):
            raise ValueError(f"{label}: missing/invalid model hash")
        indexed[key] = number, row
        group = groups.setdefault(speaker, {"model": set(), "donor": set(), "lines": set()})
        group["model"].add(model)
        group["donor"].add(row.get("voice_donor", ""))
        group["lines"].add(line_id)
    for speaker, group in sorted(groups.items()):
        if len(group["model"]) != 1 or len(group["donor"]) != 1:
            for number, row in enumerate(takes, 2):
                if row.get("speaker") == speaker and (row.get("model_sha256") != sorted(group["model"])[0]
                        or row.get("voice_donor", "") != sorted(group["donor"])[0]):
                    raise ValueError(f"audition.tsv row {number} ({speaker}:{row.get('line_id')}): conflicting model hash/donor")

    seen, judgments = set(), {}
    for number, row in enumerate(flags, 2):
        label = f"flags row {number} ({row.get('id')})"
        identity = row.get("id")
        if not isinstance(identity, str) or ":" not in identity:
            raise ValueError(f"{label}: invalid id")
        prefix, line_id = identity.split(":", 1)
        if prefix != row.get("speaker") or not line_id:
            raise ValueError(f"{label}: speaker mismatch between id and speaker column")
        key = (prefix, line_id)
        if key not in indexed:
            if any(item[1] == line_id for item in indexed):
                raise ValueError(f"{label}: speaker mismatch with audition take")
            raise ValueError(f"{label}: unknown id")
        if key in seen:
            raise ValueError(f"{label}: duplicate line id")
        seen.add(key)
        take = indexed[key][1]
        if "variant" in take and row.get("kind") != "identity-" + take["variant"]:
            raise ValueError(f"{label}: kind mismatch with audition take")
        if row.get("verdict") not in ("ok", "bad", ""):
            raise ValueError(f"{label}: unknown verdict {row.get('verdict')!r}")
        model = row.get("model_sha256")
        if not isinstance(model, str) or not HASH.fullmatch(model):
            raise ValueError(f"{label}: missing/invalid export model hash; supply captured --model-sha256")
        if model != take["model_sha256"]:
            raise ValueError(f"{label}: superseded model hash (export {model}, take {take['model_sha256']})")
        judgments[key] = row

    result = {}
    for speaker, group in sorted(groups.items()):
        marked = [judgments[(speaker, line_id)] for line_id in sorted(group["lines"])
                  if (speaker, line_id) in judgments]
        ok = sum(row["verdict"] == "ok" for row in marked)
        bad_lines = [{"line_id": row["id"].split(":", 1)[1], "note": row.get("note", "")}
                     for row in marked if row["verdict"] == "bad"]
        total, bad = len(group["lines"]), len(bad_lines)
        unjudged = total - ok - bad
        result[speaker] = dict(speaker=speaker, total=total, judged=ok + bad,
                               unjudged=unjudged, ok=ok, bad=bad,
                               bad_lines=bad_lines, model_sha256=next(iter(group["model"])),
                               voice_donor=next(iter(group["donor"])),
                               recommendation=("reject" if bad else "pending" if unjudged else "accept"))
    return result


def signoff_commands(summary, *, date, seed, overrides=None):
    """Return append kwargs and explicit refusals; no sign-off is written here."""
    commands, refusals = {}, {}
    overrides = overrides or {}
    for speaker, data in sorted(summary.items()):
        override = overrides.get(speaker) or {}
        reasons = []
        if data["bad"]:
            reasons.append("bad: " + ", ".join(item["line_id"] for item in data["bad_lines"]))
        if data["unjudged"]:
            reasons.append(f"{data['unjudged']} unjudged")
        if reasons and (not isinstance(override.get("note"), str) or not override["note"].strip()
                        or override.get("verdict") not in VERDICTS):
            refusals[speaker] = "; ".join(reasons) + "; explicit verdict and explanatory override note required"
            continue
        verdict = override.get("verdict", data["recommendation"])
        if verdict not in VERDICTS:
            refusals[speaker] = "no unambiguous accept/reject verdict"
            continue
        if not date or not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            refusals[speaker] = "explicit YYYY-MM-DD date and non-negative selection seed required"
            continue
        try:
            if Date.fromisoformat(date).isoformat() != date:
                raise ValueError
        except (ValueError, TypeError):
            refusals[speaker] = "invalid YYYY-MM-DD date"
            continue
        note = override.get("note") or f"{data['ok']}/{data['total']} lines judged ok"
        donor = data["voice_donor"]
        if donor and verdict == "accept":
            # An accepted borrowed voice is a plain owner-ear acceptance, not a
            # veto of the donor; the record must still say whose voice it was.
            note = f"{note} (borrowed {donor} model)"
        if any(char in note for char in "\r\n\t"):
            refusals[speaker] = "note must be a single TSV-safe line"
            continue
        # qa.signoff reserves owner-ear-veto-donor for a bot_worker rejection.
        basis = ("owner-ear-veto-donor"
                 if donor and speaker == "bot_worker" and verdict == "reject" else "owner-ear")
        commands[speaker] = dict(date=date, speaker=speaker, verdict=verdict,
                                 basis=basis, seed=seed, note=note)
    return {"commands": commands, "refusals": refusals}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audition-dir", required=True, type=Path)
    parser.add_argument("--flags", required=True, type=Path)
    parser.add_argument("--model-sha256", action="append", default=[], metavar="SPEAKER=HASH",
                        help="model hash captured with the flags, not inferred from current take")
    parser.add_argument("--date", help="owner judgment date (required to emit sign-off kwargs)")
    parser.add_argument("--record", type=Path, default=DEFAULT_RECORD)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write-signoffs", action="store_true",
                        help="append only when every speaker is fully and unambiguously judged")
    args = parser.parse_args(argv)
    try:
        if not args.audition_dir.is_dir():
            raise ValueError(f"{args.audition_dir}: audition has not rendered; no sidecar exists")
        binding = {}
        for item in args.model_sha256:
            speaker, sep, digest = item.partition("=")
            if not sep or not speaker or speaker in binding or not HASH.fullmatch(digest):
                raise ValueError(f"invalid/duplicate --model-sha256 binding: {item}")
            binding[speaker] = digest
        flags = _rows(args.flags, FLAG_COLUMNS)
        for number, row in enumerate(flags, 2):
            row["model_sha256"] = binding.get(row["speaker"], "")
        takes = _rows(args.audition_dir / "audition.tsv", TAKE_COLUMNS)
        selection = json.loads((args.audition_dir / "selection.json").read_text(encoding="utf-8"))
        expected = {(speaker, line["line_id"]) for speaker, lines in selection["speakers"].items()
                    for line in lines}
        actual = {(row["speaker"], row["line_id"]) for row in takes}
        if actual != expected:
            raise ValueError("selection.json does not match audition.tsv rendered lines")
        summary = summarise_flags(flags, takes)
        decisions = signoff_commands(summary, date=args.date, seed=selection["seed"])
        document = {"summary": summary, **decisions}
        if args.write_signoffs:
            if decisions["refusals"]:
                raise ValueError("write refused: " + "; ".join(
                    f"{who}: {reason}" for who, reason in decisions["refusals"].items()))
            if not decisions["commands"]:
                raise ValueError("write refused: no audition speakers")
            # Check evidence before the first append, not after writing partial history.
            store = SignoffStore(args.audition_dir, args.record)
            if not (args.audition_dir / "listen.html").is_file():
                raise ValueError("write refused: listen.html missing")
            for who, command in decisions["commands"].items():
                from qa.signoff import _model_hash, _validate
                if _model_hash(args.audition_dir, who) != summary[who]["model_sha256"]:
                    raise ValueError(f"write refused: {who}: sign-off model differs from rendered take")
                _validate({**{key: "" for key in ("date", "speaker", "verdict", "basis", "model_sha256", "page_sha256", "seed", "note")},
                           **{k: str(v) for k, v in command.items()},
                           "model_sha256": summary[who]["model_sha256"], "page_sha256": "0" * 64})
                if any(row["date"] == command["date"] and row["speaker"] == who for row in store.rows()):
                    raise ValueError(f"write refused: duplicate date/speaker {command['date']}/{who}")
            for command in decisions["commands"].values():
                store.append(**command)
        if args.json:
            print(json.dumps(document, sort_keys=True, indent=2))
        else:
            print("speaker       judged unjudged ok bad recommendation model        donor refusal")
            for who, item in summary.items():
                print(f"{who:13} {item['judged']:>6} {item['unjudged']:>8} {item['ok']:>2} "
                      f"{item['bad']:>3} {item['recommendation']:14} "
                      f"{item['model_sha256'][:12]} {item['voice_donor'] or '-':5} "
                      f"{decisions['refusals'].get(who, '-')}")
            if decisions["commands"]:
                print("append kwargs: " + json.dumps(decisions["commands"], sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        print(f"audition verdicts: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
