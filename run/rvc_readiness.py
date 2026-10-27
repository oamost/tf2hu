"""Read-only, hash-bound readiness inventory for production RVC voices."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mapping.reference_set import PRODUCTION_SPEAKERS
from qa.rvc_roundtrip import CRITERIA_VERSION
from run.generate_dub import _hash_file, plan_speaker


DEFAULT_MODEL_STORE = Path("/prod/audiomodels/tf2hu")


def _reject_nonfinite(value: str):
    raise ValueError(f"non-finite JSON value: {value}")


def _evidence(directory: Path, planned_hash: str | None) -> dict:
    """Describe the selected bundle; never substitute a stored PASS for live bytes."""
    result = {"model_hash": planned_hash, "gate_status": None,
              "gate_criteria_version": None, "validation_identity": None,
              "train_idx0_mean": None, "holdout_idx0_mean": None,
              "min_envelope": None, "blocked_reason": None}
    model, provenance = directory / "model.pth", directory / "provenance.txt"
    if not model.is_file():
        result["blocked_reason"] = f"missing model: {model}"
        return result
    if not provenance.is_file():
        result["blocked_reason"] = f"missing provenance: {provenance}"
        return result
    try:
        record = json.loads(provenance.read_text(encoding="utf-8"),
                            parse_constant=_reject_nonfinite)
        if not isinstance(record, dict):
            raise ValueError("expected JSON object")
    except (OSError, UnicodeError, ValueError) as error:
        result["blocked_reason"] = f"unreadable provenance: {provenance} ({error})"
        return result

    validation = record.get("validation")
    validation = validation if isinstance(validation, dict) else {}
    gate = validation.get("gate")
    gate = gate if isinstance(gate, dict) else {}
    result["gate_status"] = gate.get("status")
    result["gate_criteria_version"] = gate.get("criteria_version")
    result["validation_identity"] = validation.get("validation_identity")
    result["train_idx0_mean"] = gate.get("train_idx0_mean")
    result["holdout_idx0_mean"] = gate.get("holdout_idx0_mean")
    clips = validation.get("clips")
    if isinstance(clips, list):
        envelopes = [clip["envelope"] for clip in clips
                     if isinstance(clip, dict) and isinstance(clip.get("envelope"), (int, float))]
        if envelopes:
            result["min_envelope"] = min(envelopes)

    # Recheck live bytes after planning: a training queue may replace the model
    # between resolution and reading provenance. The planner intentionally has
    # no digest for an unaccepted donor, so this also explains donor failures.
    try:
        actual = _hash_file(model)
    except OSError as error:
        result["blocked_reason"] = f"unreadable model: {model} ({error})"
        return result
    result["model_hash"] = actual
    if planned_hash is not None and planned_hash != actual:
        result["blocked_reason"] = "model changed during readiness check"
    elif record.get("model_hash") != actual:
        result["blocked_reason"] = "recorded model hash does not match current model bytes"
    elif not validation:
        result["blocked_reason"] = "missing validation verdict"
    elif validation.get("model_hash") != actual:
        result["blocked_reason"] = "validation model hash does not match current model bytes"
    elif validation.get("status") == "ERROR":
        result["blocked_reason"] = f"validation ERROR: {validation.get('error') or 'no detail recorded'}"
    elif gate.get("status") == "PASS" and gate.get("criteria_version") != CRITERIA_VERSION:
        result["blocked_reason"] = (f"gate criteria {gate.get('criteria_version') or 'missing'} "
                                    f"is not current ({CRITERIA_VERSION})")
    elif validation.get("passed") is not True or gate.get("status") != "PASS":
        result["blocked_reason"] = f"validation gate is {gate.get('status') or 'missing'} (not PASS)"
    return result


def _validator_identity() -> str | None:
    """The validator identity the retrain guard would compare against now.

    ``run/rvc_retrain`` is the only place that decides whether a stored PASS was
    produced by the validator we have today; asking it here keeps one definition
    instead of a second copy. It spawns two interpreters, so it is called once.
    """
    try:
        from run.rvc_retrain import current_validation_identity
        return current_validation_identity()
    except Exception:  # noqa: BLE001 - readiness must degrade, never crash
        return None


def _owner_ear_acceptance(speaker: str, model_hash: str | None, record) -> dict | None:
    """The owner's ear verdict for these exact bytes, or nothing.

    Production already enforces this basis for the owner of the bytes
    (``run/generate_dub.resolve_model``); readiness must report the same answer
    or it lies about what a run would accept. A borrowed donor voice still needs
    its own measured PASS, which the caller enforces by never asking here.
    """
    if not model_hash:
        return None
    from qa.signoff import DEFAULT_RECORD, SignoffStore

    try:
        store = SignoffStore(Path(__file__).resolve().parents[1], record or DEFAULT_RECORD)
        return store.owner_ear_acceptance_for(speaker, model_hash)
    except (OSError, ValueError, UnicodeError):
        # An unusable judgement record must not upgrade a model; the measured
        # reason stays visible.
        return None


def readiness(model_store: str | Path = DEFAULT_MODEL_STORE,
              speakers=None, *, current_identity: str | None = None,
              signoff_record: str | Path | None = None) -> list[dict]:
    """Return sorted production speaker verdicts, using the production planner.

    Two facts are reported per speaker and never conflated. ``ready`` is what
    production itself enforces (``plan_speaker`` plus a hash-bound PASS under the
    current gate criteria). ``revalidation_due`` is the stricter retrain-guard
    view: the stored verdict was produced by different validator code or
    dependencies, so ``run/rvc_retrain`` would re-validate before adopting it.
    ``revalidation_due`` is ``None`` when the current validator identity could not
    be established, which is not the same as "not due".
    """
    store = Path(model_store)
    rows = []
    for speaker in sorted(PRODUCTION_SPEAKERS if speakers is None else speakers):
        plan = plan_speaker(speaker, require_rvc=True, model_store=store,
                            signoff_record=signoff_record)
        donor = plan["voice_donor"]
        identity = donor or speaker
        evidence = _evidence(store / identity, plan["rvc_model_hash"])
        stored_identity = evidence["validation_identity"]
        if current_identity is None:
            due = None
        else:
            due = stored_identity != current_identity
        reason = evidence.pop("blocked_reason") or plan["blocked_reason"]
        if reason is None and not plan["rvc_ready"]:
            reason = f"planner did not accept RVC model for {identity}"
        basis = "gate" if reason is None else None
        if reason is not None and donor is None and plan["rvc_ready"]:
            acceptance = _owner_ear_acceptance(speaker, evidence["model_hash"],
                                               signoff_record)
            if acceptance:
                reason, basis = None, acceptance["basis"]
        rows.append({"speaker": speaker, "ready": reason is None,
                     "identity_source": donor or "own", "blocked_reason": reason,
                     "revalidation_due": due, "acceptance_basis": basis,
                     **evidence})
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-store", type=Path, default=DEFAULT_MODEL_STORE)
    parser.add_argument("--json", action="store_true", help="stable machine-readable report")
    parser.add_argument("--require-all", action="store_true", help="exit 1 unless every voice is ready")
    parser.add_argument("--signoff-record", type=Path,
                        help="owner judgement record consulted for the ear basis")
    args = parser.parse_args(argv)
    rows = readiness(args.model_store, current_identity=_validator_identity(),
                     signoff_record=args.signoff_record)
    passed = sum(row["ready"] for row in rows)
    due = sum(1 for row in rows if row["revalidation_due"])
    unknown = sum(1 for row in rows if row["revalidation_due"] is None)
    if args.json:
        print(json.dumps({"rows": rows, "summary": {"ready": passed, "total": len(rows),
                                                    "revalidation_due": due,
                                                    "revalidation_unknown": unknown}},
                         sort_keys=True, indent=2))
    else:
        width = max((len(row["speaker"]) for row in rows), default=0)

        def metric(value):
            return f"{value:.3f}" if isinstance(value, (int, float)) else "-"

        def due_tag(value):
            return {True: "STALE", False: "current", None: "unknown"}[value]

        for row in rows:
            print(f"{row['speaker']:<{width}}  {'READY' if row['ready'] else 'BLOCKED':7} "
                  f"identity={row['identity_source']:<11} hash={row['model_hash'] or '-'} "
                  f"gate={row['gate_status'] or '-'} "
                  f"criteria={row['gate_criteria_version'] or '-'} "
                  f"validator={due_tag(row['revalidation_due']):7} "
                  f"basis={row['acceptance_basis'] or '-':9} "
                  f"train={metric(row['train_idx0_mean'])} "
                  f"holdout={metric(row['holdout_idx0_mean'])} "
                  f"min_envelope={metric(row['min_envelope'])} "
                  f"reason={row['blocked_reason'] or '-'}")
        print(f"{passed}/{len(rows)} ready; "
              f"{sum(1 for row in rows if row['ready'] and row['revalidation_due'] is False)} "
              "ready under the current validator"
              + (f", {unknown} undetermined" if unknown else ""))
    return int(args.require_all and passed != len(rows))


if __name__ == "__main__":
    raise SystemExit(main())
