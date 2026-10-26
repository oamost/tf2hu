"""Strict, evidence-preserving repair for concatenated RVC provenance JSON."""

import argparse
import hashlib
import json
import os
from pathlib import Path


DIAGNOSTIC_KEYS = {"diagnostic", "model_hash", "results", "settings"}
TRAINING_KEYS = {"command", "dataset_hash", "model_hash", "training_identity"}


def _reject_constant(value):
    raise ValueError(f"non-finite JSON number is forbidden: {value}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _decode_stream(raw):
    text = raw.decode("utf-8")
    decoder = json.JSONDecoder(parse_constant=_reject_constant,
                               object_pairs_hook=_unique_object)
    values = []
    offset = 0
    while True:
        while offset < len(text) and text[offset].isspace():
            offset += 1
        if offset == len(text):
            break
        value, offset = decoder.raw_decode(text, offset)
        if not isinstance(value, dict):
            raise ValueError("each provenance JSON record must be an object")
        values.append(value)
    if not values:
        raise ValueError("provenance contains no JSON records")
    return values


def _model_hash(model_path):
    digest = hashlib.sha256()
    with Path(model_path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _validate_training(record, expected_hash):
    if not TRAINING_KEYS.issubset(record):
        raise ValueError("first record is not a complete training provenance record")
    if not isinstance(record["command"], list) or not isinstance(record["training_identity"], str):
        raise ValueError("first record has invalid training provenance fields")
    if not isinstance(record["dataset_hash"], str) or not record["dataset_hash"]:
        raise ValueError("first record has invalid dataset hash")
    if "diagnostics" in record and not isinstance(record["diagnostics"], list):
        raise ValueError("existing diagnostics must be a list")
    if record["model_hash"] != expected_hash:
        raise ValueError("training provenance model hash does not match model bytes")


def _validate_diagnostic(record, expected_hash):
    if set(record) != DIAGNOSTIC_KEYS:
        raise ValueError("unknown or incomplete appended provenance record")
    if not isinstance(record["diagnostic"], str) or not record["diagnostic"].strip():
        raise ValueError("appended record is not explicitly diagnostic evidence")
    if record["model_hash"] != expected_hash:
        raise ValueError("diagnostic model hash does not match model bytes")
    if not isinstance(record["results"], dict) or not isinstance(record["settings"], dict):
        raise ValueError("diagnostic results and settings must be objects")


def _write_backup(path, raw, digest):
    backup = path.with_name(f"provenance.original-{digest}.txt")
    if backup.exists():
        if backup.read_bytes() != raw:
            raise ValueError(f"backup conflict: {backup}")
        return backup
    descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            backup.unlink()
        except OSError:
            pass
        raise
    return backup


def repair(provenance_path, model_path, apply=False):
    """Validate the entire stream, optionally normalize it without losing evidence."""
    path = Path(provenance_path)
    raw = path.read_bytes()
    expected_hash = _model_hash(model_path)
    records = _decode_stream(raw)
    _validate_training(records[0], expected_hash)
    for record in records[1:]:
        _validate_diagnostic(record, expected_hash)

    if len(records) == 1:
        return {"changed": False, "backup": None, "diagnostics_added": 0}

    repaired = dict(records[0])
    repaired["diagnostics"] = repaired.get("diagnostics", []) + records[1:]
    encoded = (json.dumps(repaired, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")) + "\n").encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    if not apply:
        return {"changed": True, "backup": path.with_name(
            f"provenance.original-{digest}.txt"), "diagnostics_added": len(records) - 1}

    backup = _write_backup(path, raw, digest)
    partial = path.with_name(path.name + ".partial")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(partial, path)
    except BaseException:
        try:
            partial.unlink()
        except OSError:
            pass
        raise
    return {"changed": True, "backup": backup, "diagnostics_added": len(records) - 1}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provenance", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="write repair; default only inspects")
    args = parser.parse_args(argv)
    try:
        result = repair(args.provenance, args.model, apply=args.apply)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", **result},
                     default=str, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
