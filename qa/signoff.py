"""Append-only, page-bound audition judgments; never a measured PASS verdict.

Only record an owner-ear judgment after the owner explicitly gives it. This
module preserves that judgment, not evidence of a mechanical gate passing.
"""
import argparse
import csv
from datetime import date as Date
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re


COLUMNS = ("date", "speaker", "verdict", "basis", "model_sha256",
           "page_sha256", "seed", "note")
VERDICTS = ("accept", "reject")
BASES = ("owner-ear", "owner-ear-veto-donor", "gate")
DEFAULT_RECORD = Path(__file__).with_name("audition_signoff.tsv")


def _sha256(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("expected a lowercase SHA-256 from audition evidence")
    return value


def _bound_page(audition_dir):
    """Require the rendered page to match the exact sidecar and selection bytes."""
    page = (audition_dir / "listen.html").read_bytes()
    try:
        if page.count(b"tf2hu-audition-binding:") != 1:
            raise ValueError("missing or duplicate binding")
        matches = re.findall(rb"<!-- tf2hu-audition-binding: ([^<>\r\n]*) -->", page)
        if len(matches) != 1:
            raise ValueError("malformed binding")

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate binding key")
                result[key] = value
            return result

        binding = json.loads(matches[0], object_pairs_hook=unique)
        if (not isinstance(binding, dict) or
                set(binding) != {"schema", "audition_sha256", "selection_sha256"} or
                type(binding["schema"]) is not int or binding["schema"] != 1):
            raise ValueError("incomplete binding")
        for filename, key in (("audition.tsv", "audition_sha256"),
                              ("selection.json", "selection_sha256")):
            expected = _sha256(binding[key])
            if hashlib.sha256((audition_dir / filename).read_bytes()).hexdigest() != expected:
                raise ValueError(f"{filename} differs from rendered page")
    except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
        raise ValueError("audition page/evidence binding invalid; rebuild audition page") from exc
    return hashlib.sha256(page).hexdigest()


def _validate(row):
    if set(row) != set(COLUMNS) or any(not isinstance(v, str) for v in row.values()):
        raise ValueError("sign-off must contain exactly the declared text columns")
    if Date.fromisoformat(row["date"]).isoformat() != row["date"]:
        raise ValueError("date must be YYYY-MM-DD")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", row["speaker"]):
        raise ValueError("invalid speaker identity")
    if row["verdict"] not in VERDICTS:
        raise ValueError("unknown verdict: " + row["verdict"])
    if row["basis"] not in BASES:
        raise ValueError("unknown basis: " + row["basis"])
    if row["speaker"] == "pyro" and row["basis"] != "owner-ear":
        raise ValueError("Pyro acceptance is owner-ear only, never a measured gate")
    if row["basis"] == "owner-ear-veto-donor" and (
            row["speaker"] != "bot_worker" or row["verdict"] != "reject"):
        raise ValueError("donor veto requires a bot_worker reject verdict")
    _sha256(row["model_sha256"])
    _sha256(row["page_sha256"])
    if not re.fullmatch(r"0|[1-9][0-9]*", row["seed"]):
        raise ValueError("seed must be a non-negative integer")
    if any(char in row["note"] for char in "\r\n\t"):
        raise ValueError("note must be a single TSV-safe line")


def _read(text):
    if not text.endswith("\n"):
        raise ValueError("sign-off record must end in a newline")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t", strict=True)
    if reader.fieldnames != list(COLUMNS):
        raise ValueError("sign-off header does not match declared columns")
    rows = list(reader)
    for row in rows:
        _validate(row)
    return rows


def _model_hash(audition_dir, speaker):
    """Use page sidecars only; never inspect or modify the model store."""
    hashes = set()
    sidecar = audition_dir / "audition.tsv"
    if sidecar.is_file():
        with sidecar.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t", strict=True)
            if not {"speaker", "model_sha256"}.issubset(reader.fieldnames or ()):
                raise ValueError("audition.tsv is missing speaker/model_sha256 columns")
            for row in reader:
                if row["speaker"] == speaker:
                    hashes.add(_sha256(row["model_sha256"]))
    if not hashes:
        raise ValueError("no audition model hash in bound sidecar for speaker: " + speaker)
    gate_path = audition_dir / "gate-verdicts.json"
    if gate_path.is_file():
        document = json.loads(gate_path.read_text(encoding="utf-8"))
        models = document.get("model_sha256")
        if not isinstance(models, dict):
            raise ValueError("gate-verdicts.json is missing its model_sha256 map")
        if speaker in models:
            hashes.add(_sha256(models[speaker]))
    if not hashes:
        raise ValueError("no audition model hash for speaker: " + speaker)
    if len(hashes) != 1:
        raise ValueError("conflicting audition model hashes for speaker: " + speaker)
    return hashes.pop()


class SignoffStore:
    """Read/write a tracked TSV against a caller-selected audition directory.

    ``verdict_for`` returns the latest dated row plus ``stale``, or None if
    unreviewed. A stale judgment remains historical truth, not current approval.
    """

    def __init__(self, audition_dir, path=DEFAULT_RECORD):
        self.audition_dir = Path(audition_dir)
        self.path = Path(path)

    def rows(self):
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8", newline="") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH)
            return _read(handle.read())

    def verdict_for(self, speaker):
        rows = [row for row in self.rows() if row["speaker"] == speaker]
        if not rows:
            return None
        latest = max(enumerate(rows), key=lambda item: (item[1]["date"], item[0]))[1]
        try:
            current = hashlib.sha256((self.audition_dir / "listen.html").read_bytes()).hexdigest()
        except FileNotFoundError:
            current = None
        return {**latest, "stale": latest["page_sha256"] != current}

    def owner_ear_acceptance_for(self, speaker, model_sha256):
        """Read the latest owner's ear verdict for these exact model bytes.

        Page freshness is not consulted: the recorded judgment is bound to the
        model hash, while ``verdict_for`` handles page-specific review state.
        """
        _sha256(model_sha256)
        rows = [row for row in self.rows() if row["speaker"] == speaker]
        if not rows:
            return None
        latest = max(enumerate(rows), key=lambda item: (item[1]["date"], item[0]))[1]
        if (latest["verdict"] == "accept" and latest["basis"] == "owner-ear"
                and latest["model_sha256"] == model_sha256):
            return {"basis": latest["basis"], "date": latest["date"]}
        return None

    def donor_veto_for(self, speaker, model_sha256):
        """Whether the latest judgment for this speaker and donor bytes is a veto."""
        _sha256(model_sha256)
        rows = [row for row in self.rows() if row["speaker"] == speaker
                and row["model_sha256"] == model_sha256]
        if not rows:
            return False
        latest = max(enumerate(rows), key=lambda item: (item[1]["date"], item[0]))[1]
        return latest["verdict"] == "reject" and latest["basis"] == "owner-ear-veto-donor"

    def append(self, *, date, speaker, verdict, basis, seed, note=""):
        """Append once; neither hashes nor a gate PASS can be caller-supplied."""
        if not isinstance(seed, int) or isinstance(seed, bool):
            raise ValueError("seed must be a non-negative integer")
        page_sha256 = _bound_page(self.audition_dir)
        row = dict(date=date, speaker=speaker, verdict=verdict, basis=basis,
                   model_sha256=_model_hash(self.audition_dir, speaker),
                   page_sha256=page_sha256,
                   seed=str(seed), note=note)
        _validate(row)
        # Lock the append target so simultaneous callers cannot bypass uniqueness.
        # a+ never truncates or replaces an existing byte of judgment history.
        with self.path.open("a+", encoding="utf-8", newline="") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            text = handle.read()
            existing = _read(text) if text else []
            if _bound_page(self.audition_dir) != page_sha256 or _model_hash(self.audition_dir, speaker) != row["model_sha256"]:
                raise ValueError("audition evidence changed; rebuild audition page")
            if row in existing:
                raise ValueError(f"duplicate sign-off: {date}/{speaker}")
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t",
                                    lineterminator="\n")
            if not text:
                writer.writeheader()
            writer.writerow(row)
            handle.flush()
            os.fsync(handle.fileno())
        return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audition-dir", type=Path, required=True)
    parser.add_argument("--record", type=Path, default=DEFAULT_RECORD)
    parser.add_argument("--date", required=True, help="Owner judgment date, YYYY-MM-DD")
    parser.add_argument("--speaker", required=True)
    parser.add_argument("--verdict", choices=VERDICTS, required=True)
    parser.add_argument("--basis", choices=BASES, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    store = SignoffStore(args.audition_dir, args.record)
    row = store.append(date=args.date, speaker=args.speaker, verdict=args.verdict,
                       basis=args.basis, seed=args.seed, note=args.note)
    print(json.dumps(row, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
