"""Render the owner's pre-production identity audition: ten lines per speaker.

The audition is deliberately isolated from production. It plans with an empty
ledger, renders into ``bin/staging/audition`` only, and never touches
``output/`` or the production ledger, so an audition take can never be mistaken
for an accepted line.

The gate is measured but not enforced here: every selected line is written so
the page is complete, and the real intelligibility score is recorded in the
sidecar TSV. Acceptance still belongs to the production run and to the owner's
ear; this script only produces something to listen to.

``--production-review`` is the one honest exception to the diagnostic-only
isolation: it renders through the real production encode path (``audition_only``
false, still isolated staging and still an explicit preview) and binds every row
to the ledger entry that produced those exact bytes. That evidence can support a
recipe decision only; it never approves a take or a model, and this script never
records a decision itself.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = ROOT / "bin/staging/audition"
VERDICT_SCHEMA = 2
DEFAULT_MODEL_STORE = Path("/prod/audiomodels/tf2hu")
PRODUCTION_TITLE_SUFFIX = "— production review (benchmark preview)"
PRODUCTION_NOTE = ("this evidence can support a recipe decision only; it never "
                   "approves a take or a model")


def _forced_accept(gate):
    """Wrap the real gate so a take is written, keeping the measurement."""

    def wrapped(items, **kwargs):
        result = gate(items, **kwargs)
        reports = result.get("reports") if isinstance(result, dict) else None
        if reports is not None:
            for report in reports:
                report["audition_passed"] = report.get("passed")
                report["passed"] = True
        return result

    return wrapped


def _take_path(output_root: Path, rel_path: str) -> Path:
    return Path(output_root) / "sound/vo" / rel_path


def _lineage(model_dir: Path) -> str:
    """What produced this model, from its own provenance record."""
    try:
        record = json.loads((Path(model_dir) / "provenance.txt").read_text())
    except (OSError, ValueError):
        return "provenance unreadable"
    command = record.get("command") or []
    if "--pretrain-g" in command:
        return "pretrained base fine-tune"
    return "trained from scratch"


def _converted_model_hashes(ledger_path: Path, speakers, selected: dict, *,
                            output_root: Path) -> dict[str, str]:
    """The model each take was really converted with, from the run's own ledger.

    The plan is computed before rendering and ``run_dub`` plans again, so the
    planned hash is not proof. The ledger entry is written by the conversion
    itself.
    """
    try:
        ledger = json.loads(Path(ledger_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError("audition ledger missing; render again") from exc
    hashes = {}
    for speaker in speakers:
        entries = ledger.get(speaker) or {}
        if not isinstance(entries, dict) or not entries:
            raise RuntimeError(f"{speaker}: audition ledger missing; render again")
        for row in selected[speaker]:
            evidence = entries.get(row["line_id"], {})
            path = _take_path(output_root, row["rel_path"])
            if (not isinstance(evidence, dict) or
                    not isinstance(evidence.get("rvc_model_hash"), str) or
                    not isinstance(evidence.get("output_sha256"), str) or
                    hashlib.sha256(path.read_bytes()).hexdigest() != evidence["output_sha256"]):
                raise RuntimeError(f"{speaker}:{row['line_id']}: ledger/take mismatch; render again")
        used = {entries[row["line_id"]].get("rvc_model_hash")
                for row in selected[speaker] if row["line_id"] in entries}
        used.discard(None)
        if len(used) > 1:
            raise RuntimeError(f"{speaker} was converted with more than one model: "
                               + ", ".join(sorted(used)))
        if used:
            hashes[speaker] = used.pop()
        elif entries:
            raise RuntimeError(f"{speaker}: the ledger cannot prove which model rendered it")
    return hashes


def _take_evidence(ledger_path: Path, speakers, selected: dict, *,
                   output_root: Path) -> dict[tuple[str, str], dict]:
    """The ledger entry that really produced each selected take's bytes.

    The entry is evidence only if its recorded output digest matches the bytes on
    disk, it carries both identities, and both equal the freshly planned row.
    Anything else is a refusal: an empty or invented column would let a stale
    render masquerade as current production-review evidence.
    """
    try:
        ledger = json.loads(Path(ledger_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError("audition ledger missing; render again") from exc
    evidence = {}
    for speaker in speakers:
        entries = ledger.get(speaker) or {}
        for row in selected[speaker]:
            line_id = row["line_id"]
            entry = entries.get(line_id) if isinstance(entries, dict) else None
            if not isinstance(entry, dict):
                raise RuntimeError(
                    f"{speaker}:{line_id}: no ledger entry proves these take bytes; "
                    "render again")
            path = _take_path(output_root, row["rel_path"])
            try:
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                raise RuntimeError(
                    f"{speaker}:{line_id}: take bytes unreadable; render again") from exc
            if entry.get("output_sha256") != actual:
                raise RuntimeError(
                    f"{speaker}:{line_id}: ledger/take mismatch; render again")
            for key in ("line_hash", "recipe_hash"):
                value = entry.get(key)
                if not isinstance(value, str) or not value:
                    raise RuntimeError(
                        f"{speaker}:{line_id}: ledger lacks {key}; render again")
                if value != row.get(key):
                    raise RuntimeError(
                        f"{speaker}:{line_id}: ledger {key} disagrees with the "
                        "current plan; render again")
            evidence[(speaker, line_id)] = {
                "line_hash": entry["line_hash"],
                "recipe_hash": entry["recipe_hash"],
                "audition_only": "true" if entry.get("audition_only") else "false",
                "preview": "true" if entry.get("preview") else "false",
            }
    return evidence


def _validation_state(verdict: dict | None) -> str:
    """One of the four states ``qa.signoff`` can read, and never optimistic.

    ``validated`` needs a real finished-audio measurement that passed without
    being force-written. A force-written take, or a measured take that failed, is
    a failure; a verdict without that measurement is merely unvalidated; no
    verdict proves nothing about these bytes.
    """
    if not verdict:
        return "unknown"
    if verdict.get("audition_forced_write"):
        return "forced-write-failed"
    measured = (verdict.get("measurement_status") == "measured"
                and verdict.get("measurement_scope")
                == "finished-audition-audio")
    if measured and verdict.get("passed") is False:
        return "forced-write-failed"
    if measured and verdict.get("passed") is True:
        return "validated"
    return "unvalidated"


def _production_review_problems(speakers, selected: dict, planned: dict,
                                models_now: dict, verdicts: dict) -> list[str]:
    """Why a production-review page cannot honestly be published, if anything."""
    problems = []
    for speaker in speakers:
        if planned[speaker].get("rvc_model_hash") != models_now[speaker]:
            problems.append(f"{speaker}: the ledger cannot prove the planned model")
        for row in selected[speaker]:
            verdict = verdicts.get(row["line_id"])
            if not verdict:
                problems.append(f"{speaker}:{row['line_id']}: no measured verdict")
            elif not (verdict.get("measurement_status") == "measured"
                      and verdict.get("measurement_scope")
                      == "finished-audition-audio"):
                problems.append(f"{speaker}:{row['line_id']}: no measured verdict "
                                "for these take bytes")
    return problems


def _speaker_summary(speaker: str, plan: dict, model_store: Path, lines: int,
                     count: int, verdicts: list[dict]) -> str:
    """One honest line the owner can read before judging a take.

    The gate figures are recomputed from *this speaker's* verdicts. The report's
    own ``mean_similarity`` covers every line in the run, so showing it here
    would attribute another speaker's score to this one.
    """
    plan = dict(plan)
    if plan.get("rvc_ready") and not plan.get("acceptance_reason"):
        from run.rvc_readiness import _evidence
        directory = Path(plan.get("rvc_model_dir") or
                         model_store / (plan.get("voice_donor") or speaker))
        # Older planner PASS records are not necessarily current-criteria PASS.
        if (directory / "provenance.txt").is_file():
            reason = _evidence(directory, plan.get("rvc_model_hash"))["blocked_reason"]
            if reason:
                plan.update(preview_only=True, blocked_reason=reason)
    parts = []
    if lines < count:
        parts.append(f"{lines} of {count} lines (only {lines} pending for this speaker)")
    else:
        parts.append(f"{lines} lines")
    if plan.get("preview_only"):
        parts.append(f"PREVIEW ONLY — not production-ready: {plan['blocked_reason']}")
    elif plan.get("acceptance_reason"):
        parts.append(plan["acceptance_reason"])
    model_hash = plan.get("rvc_model_hash") or ""
    if model_hash:
        parts.append(f"model {model_hash[:12]}")
    donor = plan.get("voice_donor")
    model_dir = plan.get("rvc_model_dir")
    parts.append(_lineage(Path(model_dir) if model_dir
                          else Path(model_store) / (donor or speaker)))
    if donor:
        parts.append(f"identity model borrowed from {donor}; lines keep their own voice and DSP")
    scores = [float(verdict["similarity"]) for verdict in verdicts
              if verdict.get("similarity") is not None]
    finite = [score for score in scores if math.isfinite(score)]
    if finite:
        parts.append(f"gate mean {sum(finite) / len(finite):.2f} "
                     f"min {min(finite):.2f} over {len(finite)} line(s)")
    if len(finite) != len(scores):
        parts.append(f"{len(scores) - len(finite)} line(s) with unusable scores")
    rejected = sum(1 for verdict in verdicts if not verdict.get("passed"))
    if rejected:
        parts.append(f"{rejected} line(s) production would reject")
    return " · ".join(parts)


def _load_identity(path: Path, *, take_hashes: dict | None = None,
                   model_hashes: dict | None = None) -> tuple[dict[str, dict], dict[str, dict]]:
    """Read a measured identity report: per-take scores and per-speaker reports.

    The report is written by ``qa.audition_identity``. A file that does not
    describe takes is an error rather than an empty result, so a broken
    measurement is visible instead of quietly leaving every card unscored.
    """
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    takes = document.get("takes") if isinstance(document, dict) else None
    if not isinstance(takes, list):
        raise ValueError(f"{path}: identity report has no 'takes' list")
    scores, stale_speakers = {}, set()
    for take in takes:
        if not isinstance(take, dict) or "line_id" not in take:
            raise ValueError(f"{path}: identity take without a line_id")
        scores[take["line_id"]] = {key: take.get(key) for key in
                                   ("score", "ceiling", "ratio_to_ceiling")}
        if (take_hashes is not None and
                (take["line_id"] not in take_hashes
                 or take["line_id"] not in (model_hashes or {})
                 or take.get("audio_sha256") != take_hashes.get(take["line_id"])
                 or take.get("model_sha256") != (model_hashes or {}).get(take["line_id"]))):
            scores[take["line_id"]] = {"score": None, "ceiling": None, "ratio_to_ceiling": None}
            stale_speakers.add(take.get("speaker"))
    speakers = document.get("speakers")
    if not isinstance(speakers, dict):
        raise ValueError(f"{path}: identity report has no per-speaker section")
    return scores, {speaker: report for speaker, report in speakers.items()
                    if speaker not in stale_speakers}


def _identity_summary(report: dict | None) -> str:
    """One clause for a speaker's model summary: measured identity and its bar."""
    if not isinstance(report, dict):
        return ""
    median = report.get("median")
    if not isinstance(median, (int, float)):
        return ""
    count = report.get("n") or 0
    bar = report.get("ceiling_leave_one_out")
    if isinstance(bar, (int, float)) and bar > 0:
        return (f"identity median {median:.3f} against a {bar:.3f} like-for-like "
                f"reference bar across {count} takes")
    return f"identity median {median:.3f} across {count} takes (no usable reference bar)"


def _gate_notes(verdicts: dict[str, dict]) -> dict[str, str]:
    notes = {}
    for line_id, verdict in verdicts.items():
        similarity = verdict.get("similarity")
        if similarity is None:
            continue
        note = f"gate {float(similarity):.2f}"
        if not verdict.get("passed"):
            note += " · below production threshold, shown for judgement only"
        if verdict.get("short_line"):
            note += " · short line"
        if verdict.get("audition_forced_write"):
            note += " · audition-forced write, not a production approval"
        if verdict.get("measurement_scope") == "finished-audition-audio":
            note += " · finished-audio ASR/timing diagnostic, not full production QA"
        if verdict.get("measurement_status") == "unavailable":
            note += " · measurement unavailable"
        if verdict.get("duration_ratio") is not None:
            note += f" · duration {verdict['duration_ratio']:.2f}× English"
        for problem in verdict.get("problems", []):
            if str(problem).startswith("duration"):
                note += f" · {problem}"
        notes[line_id] = note
    return notes


def _measure_takes(selected: dict, rendered: dict, *, transcriber=None) -> dict:
    """Recover diagnostics from all finished takes, without synthesizing again.

    This measures the bytes the owner hears, after FX/mastering. It is not the
    full production verifier and does not accept a model or an audition card.
    """
    from qa.audio_intel import intelligibility_report
    from qa.audio_qa import inspect_audio_file
    from run.generate_dub import _content_token_count

    if transcriber is None:
        from qa.verifier import _whisper_model
        model = _whisper_model()  # Cached, preinstalled offline snapshot only.

        def transcriber(path):
            segments, _ = model.transcribe(str(path), language="hu", beam_size=5,
                                          vad_filter=False, condition_on_previous_text=False)
            return " ".join(segment.text.strip() for segment in segments)

    verdicts = []
    for rows in selected.values():
        for row in rows:
            take = rendered[row["line_id"]]
            report = intelligibility_report(row["hungarian"], take, language="hu",
                                             transcriber=transcriber)
            metrics = inspect_audio_file(take, target_seconds=float(row.get("seconds", 0)))
            ratio = metrics.get("duration_ratio")
            short = _content_token_count(row["hungarian"]) < 3
            problems = list(report["problems"])
            unavailable = any(str(p).startswith("transcription error:") for p in problems)
            if not metrics.get("readable") or metrics.get("silent"):
                problems.append("finished audio unreadable or silent")
                unavailable = True
            timing_ok = ratio is not None and math.isfinite(ratio) and 0.35 <= ratio < 2.5
            if not timing_ok:
                problems.append("duration outside production bounds")
            verdicts.append({"line_id": row["line_id"], "similarity": report["similarity"],
                             "passed": not unavailable and timing_ok and (short or report["passed"]),
                             "short_line": short, "problems": problems,
                             "transcript": report["transcript"], "duration_ratio": ratio,
                             "measurement_status": "unavailable" if unavailable else "measured",
                             "measurement_scope": "finished-audition-audio",
                             "audio_sha256": hashlib.sha256(take.read_bytes()).hexdigest()})
    return {"verdicts": verdicts}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speakers", nargs="+")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--model-store", default=str(DEFAULT_MODEL_STORE),
                        help="trained-model store the summaries describe")
    parser.add_argument("--candidate-model", action="append", default=[],
                        metavar="SPEAKER=DIR",
                        help="audition this checked candidate bundle instead of the "
                             "installed model for that speaker (preview only)")
    parser.add_argument("--skip-render", action="store_true",
                        help="rebuild the page from takes already on disk")
    parser.add_argument("--measure-takes", action="store_true",
                        help="measure all finished audition takes with offline ASR and timing; "
                             "diagnostic only, never an owner or production approval")
    parser.add_argument("--production-review", action="store_true",
                        help="render through the production encode path and publish "
                             "ledger-bound production-review evidence; this can support a "
                             "recipe decision only and never approves a take or a model")
    parser.add_argument("--identity-json", default=None,
                        help="measured identity report from qa.audition_identity "
                             "(default: <root>/identity.json when it exists)")
    args = parser.parse_args(argv)
    if args.production_review and args.skip_render:
        parser.error("--production-review needs this run to render its own takes; "
                     "it cannot be combined with --skip-render")
    if args.production_review:
        # A production review without a finished-audio measurement would publish
        # rows nothing can validate, so the measurement is part of the mode.
        args.measure_takes = True

    from mapping.reference_set import PRODUCTION_SPEAKERS
    from mapping.sample_selection import (page_items, select_samples,
                                          selection_document)
    from qa.listening_page import write_page
    from run.generate_dub import (_default_intelligibility_gate, plan_speaker,
                                  run_dub)

    root = Path(args.root).resolve()
    output_root = root / "output"
    staging_root = root / "work"
    ledger_path = root / "ledger.json"
    model_store = Path(args.model_store)
    speakers = args.speakers or list(PRODUCTION_SPEAKERS)
    candidates: dict[str, str] = {}
    for value in args.candidate_model:
        name, separator, path = value.partition("=")
        if not separator or not name or not path:
            parser.error("--candidate-model must be SPEAKER=DIR")
        if name in candidates:
            parser.error(f"--candidate-model given twice for {name}")
        candidates[name] = path
    unknown = sorted(set(candidates) - set(speakers))
    if unknown:
        parser.error("--candidate-model names a speaker not auditioned: "
                     + ", ".join(unknown))

    planned, selected = {}, {}
    shortfalls: dict[str, int] = {}
    for speaker in speakers:
        plan = plan_speaker(speaker, require_rvc=True, ledger={}, output_root=output_root,
                            model_store=model_store, allow_unvalidated=True, seed=args.seed,
                            candidate_models=candidates or None)
        if (plan["blocked_reason"] and not plan.get("rvc_ready")
                and not plan.get("preview_only", False)):
            raise RuntimeError(f"{speaker}: {plan['blocked_reason']}")
        planned[speaker] = plan
        # A line keeps the voice owner it really has. Auditioning another
        # speaker's line on this card would judge a different model's identity.
        own_lines = [row for row in plan["pending_lines"]
                     if row.get("voice_speaker", speaker) == speaker]
        rows = select_samples(own_lines, count=args.count, seed=args.seed)
        if not rows:
            raise RuntimeError(f"{speaker}: no pending lines to audition")
        if len(rows) < args.count:
            shortfalls[speaker] = len(rows)
        selected[speaker] = rows

    root.mkdir(parents=True, exist_ok=True)
    ledger = (json.loads(ledger_path.read_text(encoding="utf-8"))
              if ledger_path.is_file() else {})
    selection_path = root / "selection.json"
    selection_draft = root / "selection.json.writing"
    try:
        selection_draft.write_text(
            json.dumps(selection_document(args.count, args.seed, selected), indent=1,
                       sort_keys=True) + "\n", encoding="utf-8")
        os.replace(selection_draft, selection_path)
    finally:
        selection_draft.unlink(missing_ok=True)

    if not args.skip_render:
        # A rerun resumes: the selection is fixed by (speaker, seed), but a take
        # the ledger already proves complete is not rendered again. ``run_dub``
        # refuses a requested line that is no longer pending, so the request has
        # to be narrowed to what is actually missing — otherwise an interrupted
        # audition could never be finished.
        wanted = {}
        for speaker in speakers:
            current = plan_speaker(speaker, require_rvc=True, model_store=model_store,
                                   output_root=output_root, seed=args.seed,
                                   allow_unvalidated=True, ledger=ledger,
                                   candidate_models=candidates or None)
            pending = {row["line_id"] for row in current["pending_lines"]}
            wanted[speaker] = [row["line_id"] for row in selected[speaker]
                               if row["line_id"] in pending]
        if any(wanted.values()):
            report = run_dub(speakers=speakers, output_root=output_root,
                             staging_root=staging_root, ledger_path=ledger_path,
                             model_store=model_store,
                             use_rvc=True, seed=args.seed,
                             line_ids=wanted,
                             gate=_forced_accept(_default_intelligibility_gate),
                             dry_run=False, allow_unvalidated=True,
                             audition_only=not args.production_review,
                             candidate_models=candidates or None)
            if report.get("failed_lines") or report.get("failed_batches"):
                gate_failures = (report.get("gate") or {}).get("failures", [])
                raise RuntimeError(
                    f"audition render failed for {report.get('failed_lines', 0)} lines: "
                    + json.dumps((report.get("failed_batches") or gate_failures)[:3])[:600])
        else:
            report = {}
    else:
        report = {}

    rendered = {}
    missing = []
    for speaker, rows in selected.items():
        for row in rows:
            path = _take_path(output_root, row["rel_path"])
            if path.is_file() and path.stat().st_size > 0:
                rendered[row["line_id"]] = path
            else:
                missing.append(f"{speaker}:{row['line_id']}")
    if missing:
        raise RuntimeError("audition takes missing: " + ", ".join(missing[:10]))

    gate = (_measure_takes(selected, rendered) if args.measure_takes
            else report.get("gate") or {})
    verdicts_path = root / "gate-verdicts.json"
    models_now = {speaker: planned[speaker].get("rvc_model_hash") or ""
                  for speaker in speakers}
    # Only the run's ledger can prove what rendered these exact take bytes.
    models_now.update(_converted_model_hashes(ledger_path, speakers, selected,
                                             output_root=output_root))
    if args.skip_render:
        # Asking for a specific candidate and then reusing older takes would
        # show the owner one model while naming another.
        stale_candidates = [speaker for speaker in candidates
                            if planned[speaker].get("rvc_model_hash") != models_now[speaker]]
        if stale_candidates:
            raise RuntimeError(
                "--skip-render cannot audition the requested candidate; existing "
                "takes were rendered with a different model for: "
                + ", ".join(sorted(stale_candidates)) + "; render again")
    reused_gate = not gate.get("verdicts") and verdicts_path.is_file()
    if reused_gate:
        # Rebuilding the page must not lose the measurement it was rendered with,
        # but a verdict from another model must not be shown under this one.
        saved = json.loads(verdicts_path.read_text())
        if saved.get("schema") != VERDICT_SCHEMA:
            raise RuntimeError(f"{verdicts_path} predates model binding; render again")
        stale = [speaker for speaker in speakers
                 if saved["model_sha256"].get(speaker) != models_now[speaker]]
        if stale:
            raise RuntimeError(
                "saved gate verdicts belong to a different model for: "
                + ", ".join(sorted(stale)) + "; render again instead of --skip-render")
        gate = {"verdicts": list(saved["verdicts"].values())
                if isinstance(saved["verdicts"], dict) else saved["verdicts"],
                "mean_similarity": None, "min_similarity": None}
    verdicts = {verdict["line_id"]: verdict
                for verdict in gate.get("verdicts", []) if "line_id" in verdict}
    for line_id, verdict in list(verdicts.items()):
        if line_id not in rendered:
            del verdicts[line_id]
            continue
        actual_hash = hashlib.sha256(rendered[line_id].read_bytes()).hexdigest()
        if reused_gate and verdict.get("audio_sha256") != actual_hash:
            if verdict.get("audio_sha256"):
                raise RuntimeError("saved gate verdict belongs to a different take; use --measure-takes")
            del verdicts[line_id]  # Legacy model-only evidence cannot prove this take's score.
            continue
        verdict["audio_sha256"] = actual_hash
        original = verdict.get("audition_passed")
        if original is not None:
            verdicts[line_id] = {**verdict,
                "passed": bool(verdict.get("passed")) and
                          (original is True or verdict.get("short_line") is True),
                "audition_forced_write": original is False}
    # Ledger identity is evidence for every run, not only review mode: the
    # columns must describe the bytes that were heard, never the plan's hope.
    evidence = _take_evidence(ledger_path, speakers, selected,
                              output_root=output_root)
    if args.production_review:
        problems = _production_review_problems(speakers, selected, planned,
                                               models_now, verdicts)
        if problems:
            raise RuntimeError("production review cannot publish: "
                               + "; ".join(problems[:6]))
    if verdicts:
        verdicts_path.write_text(
            json.dumps({"schema": VERDICT_SCHEMA, "seed": args.seed,
                        "model_sha256": models_now, "verdicts": list(verdicts.values())},
                       indent=1, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    notes = _gate_notes(verdicts)
    summaries = {}
    for speaker in speakers:
        planned_speaker = dict(planned[speaker])
        planned_speaker["rvc_model_hash"] = models_now[speaker]
        if planned[speaker].get("rvc_model_hash") != models_now[speaker]:
            planned_speaker.update(
                rvc_model_dir=None, preview_only=True, acceptance_reason=None,
                blocked_reason="rendered model different from current plan; "
                               "not production-ready; render again")
        elif planned[speaker].get("rvc_ready"):
            # Another speaker's line can block the whole plan; this card only
            # auditions lines this speaker actually voices.
            planned_speaker.update(preview_only=False, blocked_reason=None)
        summaries[speaker] = _speaker_summary(
            speaker, planned_speaker, model_store, len(selected[speaker]), args.count,
            [verdicts[row["line_id"]] for row in selected[speaker]
             if row["line_id"] in verdicts])

    identity_path = (Path(args.identity_json) if args.identity_json
                     else root / "identity.json")
    identity, identity_speakers = ({}, {})
    if identity_path.is_file():
        identity, identity_speakers = _load_identity(identity_path,
            take_hashes={key: hashlib.sha256(path.read_bytes()).hexdigest()
                         for key, path in rendered.items()},
            model_hashes={row["line_id"]: models_now[speaker]
                          for speaker, rows in selected.items() for row in rows})
    for speaker in speakers:
        clause = _identity_summary(identity_speakers.get(speaker))
        if clause:
            summaries[speaker] = f"{summaries.get(speaker, '')} · {clause}"
    items = page_items(selected, rendered=rendered, input_root=ROOT / "input",
                       speaker_names=speakers, identity=identity)
    for item in items:
        line_id = item["id"].split(":", 1)[1]
        item["notes"] = notes.get(line_id, "gate not measured — no production approval")
    title = f"TF2 Hungarian audition — {args.count} lines per speaker"
    if shortfalls:
        title += " (" + ", ".join(f"{speaker}: {count} available"
                                  for speaker, count in sorted(shortfalls.items())) + ")"
    if args.production_review:
        title += " " + PRODUCTION_TITLE_SUFFIX
    sidecar = root / "audition.tsv"
    sidecar_draft = root / "audition.tsv.writing"
    contents = io.StringIO(newline="")
    writer = csv.writer(contents, delimiter="\t", lineterminator="\n")
    writer.writerow(["speaker", "line_id", "variant", "seconds", "rel_path",
                     "hungarian", "english", "take", "model_sha256", "voice_donor",
                     "gate_similarity", "gate_passed_in_production", "short_line",
                     "measurement_status", "measurement_scope", "audio_sha256",
                     "line_hash", "recipe_hash", "audition_only", "preview",
                     "validation"])
    for speaker in speakers:
        hash_of_model = models_now[speaker]
        for row in selected[speaker]:
            verdict = verdicts.get(row["line_id"], {})
            proven = evidence[(speaker, row["line_id"])]
            writer.writerow([speaker, row["line_id"], row.get("variant", "base"),
                             row.get("seconds", ""), row["rel_path"],
                             row.get("hungarian", ""), row.get("english", ""),
                             # Relative to the audition root so a bound page can
                             # verify exactly these bytes from inside its own tree.
                             (Path("output/sound/vo") / row["rel_path"]).as_posix(),
                             hash_of_model,
                             planned[speaker].get("voice_donor") or "",
                             verdict.get("similarity", ""),
                             verdict.get("passed", ""), verdict.get("short_line", ""),
                             verdict.get("measurement_status", "measured" if verdict else "unavailable"),
                             verdict.get("measurement_scope", "render-gate" if verdict else ""),
                             hashlib.sha256(rendered[row["line_id"]].read_bytes()).hexdigest(),
                             proven["line_hash"], proven["recipe_hash"],
                             proven["audition_only"], proven["preview"],
                             _validation_state(verdict or None)])
    try:
        sidecar_draft.write_text(contents.getvalue(), encoding="utf-8", newline="")
        os.replace(sidecar_draft, sidecar)
    finally:
        sidecar_draft.unlink(missing_ok=True)
    page_draft = root / "listen.html.writing"
    try:
        write_page(items, page_draft, title=title, summary=summaries)
        binding = {"schema": 1,
                   "audition_sha256": hashlib.sha256(sidecar.read_bytes()).hexdigest(),
                   "selection_sha256": hashlib.sha256(selection_path.read_bytes()).hexdigest()}
        with page_draft.open("a", encoding="utf-8") as handle:
            handle.write("\n<!-- tf2hu-audition-binding: " + json.dumps(binding, sort_keys=True)
                         + " -->\n")
        page = root / "listen.html"
        os.replace(page_draft, page)
    finally:
        page_draft.unlink(missing_ok=True)
    result = {"page": str(page), "items": len(items),
              "selection": str(selection_path), "sidecar": str(sidecar),
              "shortfalls": shortfalls,
              "production_review": bool(args.production_review),
              "speakers": {speaker: len(selected[speaker])
                           for speaker in speakers}}
    if args.production_review:
        result["note"] = PRODUCTION_NOTE
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
