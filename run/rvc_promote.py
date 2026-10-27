"""Install a checked candidate on the owner's ear alone.

Pyro cannot be gated by any instrument we have (T6.41: a textless mumble has no
lexical reference, so an ASR self-consistency gate would manufacture confidence).
The owner's ruling is that its acceptance is the ear, recorded as a hash-bound
sign-off. This module is the missing half of that ruling: it lets such an
accepted candidate replace the installed voice *without* inventing a gate PASS.

Refusals are deliberate and total:

* the candidate must be a checked bundle under ``_candidates/<speaker>/<identity>``
  whose provenance matches its own bytes;
* a hash-bound owner-ear acceptance must exist for exactly those bytes, and the
  latest verdict must be an accept;
* bytes that are already installed are not promoted twice.

The written provenance records the basis (``owner_ear``) and never a measured
verdict, so readiness and production can report *how* a voice was accepted.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_STORE = Path("/prod/audiomodels/tf2hu")
IDENTITY = re.compile(r"[0-9a-f]{64}")
SPEAKER = re.compile(r"[a-z][a-z0-9_]*")


def _hash_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def checked_candidate(speaker: str, candidate, *, model_store) -> tuple[Path, str, dict]:
    """The candidate's bytes, digest and record, or a refusal."""
    store = Path(model_store).absolute()
    directory = Path(candidate).absolute()
    identity = directory.name
    expected = store / "_candidates" / speaker
    if not IDENTITY.fullmatch(identity) or directory.parent != expected:
        raise ValueError(
            f"{speaker}: not a checked candidate bundle under {expected}/<identity>: {candidate}")
    # Inspect the original spelling: resolving first would hide a symlinked
    # component that points the promotion at different bytes.
    for item in (store, directory, *directory.parents):
        if item.is_symlink():
            raise ValueError(f"{speaker}: symlink in candidate path: {item}")
    model, provenance = directory / "model.pth", directory / "provenance.txt"
    if not (model.is_file() and provenance.is_file()):
        raise ValueError(f"{speaker}: candidate bundle is incomplete: {directory}")
    try:
        record = json.loads(provenance.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError(f"{speaker}: candidate provenance unreadable: {error}") from error
    digest = _hash_file(model)
    if not isinstance(record, dict) or record.get("model_hash") != digest:
        raise ValueError(f"{speaker}: candidate provenance does not match its model bytes")
    if not isinstance(record.get("dataset_hash"), str) or not record["dataset_hash"]:
        raise ValueError(f"{speaker}: candidate provenance carries no dataset hash")
    return directory, digest, record


def promote_ear_accepted(speaker: str, candidate, *,
                         model_store=DEFAULT_MODEL_STORE, record=None,
                         dry_run: bool = False) -> dict:
    """Replace the installed voice with an ear-accepted candidate bundle."""
    if not SPEAKER.fullmatch(speaker):
        raise ValueError(f"invalid speaker slug: {speaker}")
    directory, digest, provenance = checked_candidate(
        speaker, candidate, model_store=model_store)

    from qa.signoff import DEFAULT_RECORD, SignoffStore

    acceptance = SignoffStore(ROOT, record or DEFAULT_RECORD).owner_ear_acceptance_for(
        speaker, digest)
    if not acceptance:
        raise ValueError(
            f"{speaker}: no owner-ear acceptance for model {digest[:12]}…; "
            "listen to it and sign off first")
    store = Path(model_store).resolve()
    active = store / speaker
    if active.is_dir() and (active / "model.pth").is_file():
        if _hash_file(active / "model.pth") == digest:
            raise ValueError(f"{speaker}: these model bytes are already installed")
    if dry_run:
        return {"speaker": speaker, "model_sha256": digest, "basis": acceptance["basis"],
                "date": acceptance["date"], "dry_run": True, "candidate": str(directory)}

    from run.rvc_retrain import promote, write_record

    updated = dict(provenance)
    updated["owner_ear"] = {"basis": acceptance["basis"], "date": acceptance["date"],
                            "model_sha256": digest}
    updated["promotion"] = {"from": str(directory), "basis": acceptance["basis"]}
    write_record(directory / "provenance.txt", updated)
    promote(store, speaker, directory)
    return {"speaker": speaker, "model_sha256": digest, "basis": acceptance["basis"],
            "date": acceptance["date"], "installed": str(store / speaker)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speaker", required=True)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--model-store", type=Path, default=DEFAULT_MODEL_STORE)
    parser.add_argument("--record", type=Path,
                        help="owner judgement record (default: qa/audition_signoff.tsv)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = promote_ear_accepted(args.speaker, args.candidate,
                                      model_store=args.model_store,
                                      record=args.record, dry_run=args.dry_run)
    except ValueError as error:
        print(f"refused: {error}")
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
