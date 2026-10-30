"""Deterministic catalog loader and content-addressed workflow ledger."""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from functools import lru_cache
import hashlib
import json
import re
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from mapping import glossary, reference_set, roster
from mapping.build_lines import build

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = ROOT / "state/tf2hu.db"
SCHEMA_PATH = ROOT / "run/schema.sql"
EXPECTED_TABLES = ("class", "speaker", "voice_profile", "line", "context",
                   "translation", "glossary", "pronunciation", "model", "run",
                   "step_run", "dependency", "take", "qa_run", "qa_result",
                   "install_map")


@dataclass(frozen=True)
class WorkflowStep:
    name: str
    title: str
    depends_on: tuple[str, ...]
    inputs: tuple[str, ...]
    optional: bool = False


WORKFLOW_STEPS = (
    WorkflowStep("bootstrap", "Bootstrap dependencies", (), ("environment",)),
    WorkflowStep("extract_input", "Extract game input", ("bootstrap",), ("game index",)),
    WorkflowStep("verify_translation", "Verify translations", ("extract_input",), ("translation corpus",)),
    WorkflowStep("train_rvc", "Train RVC voices", ("extract_input", "verify_translation"), ("training manifest",)),
    WorkflowStep("rvc_identity_retrain", "Validate RVC identity models", ("train_rvc",),
                 ("staged dataset digest", "training identity", "promoted model hash")),
    WorkflowStep("owner_identity_audition", "Owner identity audition", ("rvc_identity_retrain",),
                 ("promoted model hash", "audition sidecars", "owner sign-offs")),
    WorkflowStep("synthesize_dub", "Synthesize Hungarian dub", ("verify_translation", "owner_identity_audition"), ("voice models",)),
    WorkflowStep("carry_nonverbal", "Carry nonverbal audio", ("extract_input",), ("nonverbal sources",)),
    WorkflowStep("qa_gate", "Quality gate", ("synthesize_dub", "carry_nonverbal"), ("finished takes",)),
    WorkflowStep("install_overlay", "Install Hungarian overlay", ("qa_gate",), ("QA verdicts",), True),
)

PRONUNCIATIONS = {
    "ÜberCharge": "Übertöltés",
    "Jarate": "Dzsárét",
    "Sandvich": "Szendvics",
    "Merasmus": "Merasmus",
    "Bombinomicon": "Bombinomicon",
    "Blutarch": "Blutarch",
    "Redmond": "Redmond",
    "Zepheniah": "Zepheniah",
    "Saxton Hale": "Szakston Hél",
    "Pauling": "Póling",
    "Wheatley": "Vítli",
    "MONOCULUS": "Monokulusz",
    "Eternaween": "Örökkéloween",
    "Mann Co.": "Mann Kó",
    "adjatok": "ad-ja-tok",
    "cimbora": "cim-bo-ra",
    "davay": "dáváj",
    "konnichiwa": "kon-ni-csi-vá",
    "Bonk!": "bonk",
    "Crit-a-Cola": "krit-a-kóla",
}


def _json_hash(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def connect(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_schema(conn: sqlite3.Connection, schema_path: str | Path = SCHEMA_PATH) -> None:
    schema = Path(schema_path).read_text(encoding="utf-8")
    existing = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if not set(EXPECTED_TABLES) <= existing:
        conn.executescript(schema)
    # Tracked migration 2026-10-30: catch up pre-scheme catalogs after the
    # corpus moved to the 11-column scheme. Fresh databases already have it.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(translation)")}
    for column, definition in (
            ("tts_text", "TEXT NOT NULL DEFAULT ''"),
            ("estimated_hu_syllables", "INTEGER NOT NULL DEFAULT 0"),
            ("required_syllables_per_second", "REAL NOT NULL DEFAULT 0"),
            ("timing_risk", "TEXT NOT NULL DEFAULT ''"),
            ("suggested_shorter_hungarian", "TEXT NOT NULL DEFAULT ''"),
            ("suggested_syllables_per_second", "REAL NOT NULL DEFAULT 0")):
        if column not in columns:
            conn.execute(f"ALTER TABLE translation ADD COLUMN {column} {definition}")
    conn.execute("PRAGMA foreign_keys = ON;")


def _translation_rows() -> list[dict[str, str]]:
    rows = []
    for path in sorted((ROOT / "translation").glob("*.tsv")):
        with path.open(encoding="utf-8", newline="") as stream:
            rows.extend(dict(row) for row in csv.DictReader(stream, delimiter="\t"))
    return sorted(rows, key=lambda row: row["path"])


@lru_cache(maxsize=1)
def _catalog_records() -> tuple[list, ...]:
    lines = {row["id"]: row for row in build()}
    manifest: dict[str, tuple[int, str]] = {}
    with (ROOT / "mapping/manifest_audio.tsv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            path = row["path"]
            if not path.startswith("sound/vo/"):
                raise ValueError(f"manifest audio path is outside sound/vo: {path}")
            manifest[path.removeprefix("sound/vo/")] = (int(row["bytes"]), row["crc32"].lower())

    class_rows = [(slug, roster.SPEAKERS[slug]) for slug in sorted(roster.CLASSES)]
    speaker_rows = [(slug, name, slug if slug in roster.CLASSES else None)
                    for slug, name in sorted((*roster.SPEAKERS.items(), (roster.SFX, "Sound effects")))]
    profiles = []
    for slug in sorted((*roster.SPEAKERS, roster.SFX)):
        profile = asdict(roster.PROFILES[slug]) if slug in roster.PROFILES else {
            "name": "Sound effects", "register": "none", "voice": "Nonverbal audio.",
            "habits": "Carry unchanged.", "non_verbal": True, "notes": ()}
        refs = []
        if slug in reference_set.PRODUCTION_SPEAKERS:
            refs = [asdict(clip) | {"audio_path": clip.clip_id}
                    for clip in reference_set.select_reference_clips(slug)]
        profiles.append((f"profile:{slug}", slug, _json_hash({"profile": profile, "reference_clips": refs})))

    line_rows = []
    contexts = []
    for line_id in sorted(manifest):
        try:
            row = lines[line_id]
        except KeyError as exc:
            raise ValueError(f"manifest audio path missing from line catalogue: {line_id}") from exc
        size, crc = manifest[line_id]
        speaker = row["speaker"]
        line_rows.append((line_id, speaker, row["verdict"], crc, size,
                          row["seconds"] if row["seconds"] > 0 else None,
                          row["english"], row["text_source"], f"profile:{speaker}"))
        if row["delivery"] or row["situation"] or row["situation_source"]:
            contexts.append((line_id, row["delivery"] or "neutral",
                             row["situation"] or "unspecified",
                             row["situation_source"] or "unknown"))
    translation_rows = []
    for row in _translation_rows():
        tts_text = row.get("tts_text", "") or ""
        syllables = int(float(row["estimated_hu_syllables"])) if row.get("estimated_hu_syllables") else 0
        required_rate = float(row["required_syllables_per_second"]) if row.get("required_syllables_per_second") else 0.0
        suggested_rate = float(row["suggested_syllables_per_second"]) if row.get("suggested_syllables_per_second") else 0.0
        translation_rows.append((row["path"], row["hungarian"], row.get("tags", ""),
                                  tts_text, syllables, required_rate,
                                  row.get("timing_risk", "") or "",
                                  row.get("suggested_shorter_hungarian", "") or "",
                                  suggested_rate,
                                  _json_hash(row)))
    return class_rows, speaker_rows, profiles, line_rows, contexts, translation_rows


def rebuild_catalog(db_path: str | Path = DEFAULT_DB_PATH, *,
                    model_store: str | Path = Path("/prod/audiomodels/tf2hu"),
                    reset_catalog_only: bool = False) -> dict[str, int]:
    conn = connect(db_path)
    try:
        init_schema(conn)
        with conn:
            classes, speakers, profiles, lines, contexts, translations = _catalog_records()
            # Update catalog facts in place: historical takes and install rows may
            # reference these identities and must not be erased by a rebuild.
            conn.executemany('INSERT INTO "class" VALUES (?, ?) ON CONFLICT(slug) DO UPDATE SET name=excluded.name', classes)
            conn.executemany("INSERT INTO speaker VALUES (?, ?, ?) ON CONFLICT(slug) DO UPDATE SET name=excluded.name, class_slug=excluded.class_slug", speakers)
            conn.executemany("INSERT INTO voice_profile VALUES (?, ?, ?) ON CONFLICT(profile_id) DO UPDATE SET speaker_slug=excluded.speaker_slug, profile_hash=excluded.profile_hash", profiles)
            conn.executemany("INSERT INTO line VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET speaker_slug=excluded.speaker_slug, verdict=excluded.verdict, source_crc32=excluded.source_crc32, source_bytes=excluded.source_bytes, seconds=excluded.seconds, english=excluded.english, text_source=excluded.text_source, voice_profile_id=excluded.voice_profile_id", lines)
            conn.executemany("INSERT INTO context VALUES (?, ?, ?, ?) ON CONFLICT(line_id) DO UPDATE SET delivery=excluded.delivery, situation=excluded.situation, situation_source=excluded.situation_source", contexts)
            conn.executemany(
                "INSERT INTO translation (line_id, hungarian, tags, tts_text, "
                "estimated_hu_syllables, required_syllables_per_second, "
                "timing_risk, suggested_shorter_hungarian, "
                "suggested_syllables_per_second, source_hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(line_id) DO UPDATE SET hungarian=excluded.hungarian, "
                "tags=excluded.tags, tts_text=excluded.tts_text, "
                "estimated_hu_syllables=excluded.estimated_hu_syllables, "
                "required_syllables_per_second=excluded.required_syllables_per_second, "
                "timing_risk=excluded.timing_risk, "
                "suggested_shorter_hungarian=excluded.suggested_shorter_hungarian, "
                "suggested_syllables_per_second=excluded.suggested_syllables_per_second, "
                "source_hash=excluded.source_hash", translations)
            # The catalog mirrors the tracked files: rows whose path left the
            # corpus are stale and must not survive a deterministic rebuild.
            current = {row[0] for row in translations}
            stale = [row_id for row_id in
                     (r[0] for r in conn.execute("SELECT line_id FROM translation"))
                     if row_id not in current]
            conn.executemany("DELETE FROM translation WHERE line_id = ?",
                             [(row_id,) for row_id in stale])
            gloss_rows = [(term, hu, _json_hash((term, hu, note)))
                          for term, hu, note in glossary.table_rows()]
            conn.executemany("INSERT INTO glossary VALUES (?, ?, ?) ON CONFLICT(term) DO UPDATE SET hungarian=excluded.hungarian, source_hash=excluded.source_hash", gloss_rows)
            pron_rows = [(term, rendering, _json_hash((term, rendering)))
                         for term, rendering in sorted(PRONUNCIATIONS.items())]
            conn.executemany("INSERT INTO pronunciation VALUES (?, ?, ?) ON CONFLICT(term) DO UPDATE SET rendering=excluded.rendering, source_hash=excluded.source_hash", pron_rows)
            store = Path(model_store)
            model_rows = []
            if store.is_dir():
                for provenance_path in sorted(store.glob("*/provenance.txt")):
                    speaker = provenance_path.parent.name
                    model_path = provenance_path.parent / "model.pth"
                    if speaker not in roster.PROFILES or not model_path.is_file():
                        continue
                    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
                    model_rows.append((f"rvc:{speaker}", f"profile:{speaker}",
                                       str((Path("/prod/audiomodels/tf2hu") / speaker / "model.pth").as_posix()),
                                       provenance["model_hash"], provenance["dataset_hash"]))
            conn.executemany("INSERT INTO model VALUES (?, ?, ?, ?, ?) ON CONFLICT(model_id) DO UPDATE SET voice_profile_id=excluded.voice_profile_id, store_path=excluded.store_path, model_hash=excluded.model_hash, training_hash=excluded.training_hash", model_rows)
        names = ("class", "speaker", "voice_profile", "line", "context", "translation",
                 "glossary", "pronunciation", "model")
        counts = {name: int(conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
                  for name in names}
        return counts
    finally:
        conn.close()


def _fingerprint_for(step_name: str) -> tuple[str, str, str]:
    return tuple(_json_hash({"step": step_name, "kind": kind})
                  for kind in ("inputs", "parameters", "code"))  # type: ignore[return-value]


def _identity_evidence(dataset_root: Path, model_store: Path) -> tuple[tuple[str, str, str], str | None, dict[str, str], dict[str, list[str]], tuple[str, ...]]:
    """Read-only, per-speaker identity binding; absence is different from corruption."""
    from run.rvc_train import dataset_hash, file_hash

    records = {}
    models = {}
    problems = []
    donors = {}
    speaker_evidence: dict[str, list[str]] = {}
    adoptable = []
    for speaker in sorted(reference_set.PRODUCTION_SPEAKERS):
        dataset = dataset_root / speaker
        try:
            digest = dataset_hash(dataset)
        except (OSError, ValueError) as error:
            raise ValueError(f"{speaker}: dataset evidence unavailable: {error}") from error
        donor = reference_set.voice_donor_for(speaker)
        if donor:
            donors[speaker] = (digest, donor)
            continue
        provenance = model_store / speaker / "provenance.txt"
        model = model_store / speaker / "model.pth"
        if not provenance.is_file() or not model.is_file():
            records[speaker] = (digest, None, None)
            speaker_evidence[speaker] = ["stale_by_provenance"]
            problems.append(f"{speaker}: promoted model or provenance missing")
            continue
        try:
            record = json.loads(provenance.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError(f"{speaker}: provenance unreadable: {error}") from error
        identity, promoted = record.get("training_identity"), record.get("model_hash")
        if not all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
                   for value in (identity, promoted, record.get("dataset_hash"))):
            # A record that predates the training-identity marker cannot be bound
            # to the dataset it came from, so it must never count as promoted.
            records[speaker] = (digest, None, None)
            speaker_evidence[speaker] = ["stale_by_provenance"]
            problems.append(f"{speaker}: provenance carries no training identity, dataset "
                            f"digest or model hash in the expected form; retrain required")
            continue
        validation = record.get("validation", {})
        records[speaker] = (digest, identity, promoted)
        issues = []
        if record["dataset_hash"] != digest:
            issues.append("stale_by_dataset")
        if file_hash(model) != promoted:
            issues.append("stale_by_provenance")
        if not isinstance(validation, dict) or validation.get("passed") is not True or validation.get("model_hash") != promoted:
            issues.append("unvalidated")
        speaker_evidence[speaker] = issues
        if "stale_by_dataset" not in issues and "stale_by_provenance" not in issues:
            adoptable.append(speaker)
        if "stale_by_provenance" in issues:
            problems.append(f"{speaker}: promoted model bytes differ from the recorded model hash")
        elif not isinstance(validation, dict):
            problems.append(f"{speaker}: validation verdict unreadable")
        elif record["dataset_hash"] != digest:
            problems.append(f"{speaker}: staged dataset digest differs from promoted model")
        elif validation.get("passed") is not True or validation.get("model_hash") != promoted:
            problems.append(f"{speaker}: promoted model lacks a matching validation pass")
        else:
            models[speaker] = promoted
    for speaker, (digest, donor) in sorted(donors.items()):
        records[speaker] = (digest, f"donor:{donor}", models.get(donor))
        if donor in models:
            models[speaker] = models[donor]
        else:
            problems.append(f"{speaker}: validated donor model missing for {donor}")
    return (_json_hash(records), _json_hash({"recipe": "rvc_identity_retrain"}),
            _json_hash({"code": "identity-evidence-v1"})), "; ".join(problems) or None, models, speaker_evidence, tuple(adoptable)


def _audition_evidence(audition_root: Path, signoff_path: Path, models: dict[str, str]) -> tuple[str, str]:
    """Return page state without treating an unreviewed page as owner acceptance."""
    from run.rvc_train import file_hash
    from qa.signoff import SignoffStore, _model_hash

    required = ("selection.json", "audition.tsv", "gate-verdicts.json", "listen.html")
    missing = [name for name in required if not (audition_root / name).is_file()]
    if missing:
        return "FORCED", "audition artifacts missing: " + ", ".join(missing)
    try:
        selection = json.loads((audition_root / "selection.json").read_text(encoding="utf-8"))
        gate = json.loads((audition_root / "gate-verdicts.json").read_text(encoding="utf-8"))
        if not isinstance(selection.get("speakers"), dict) or not isinstance(gate.get("model_sha256"), dict):
            raise ValueError("selection or gate sidecar has no speaker/model map")
        if set(selection["speakers"]) != set(models):
            return "FORCED", "audition selection does not cover the promoted model set"
        for speaker, promoted in models.items():
            if _model_hash(audition_root, speaker) != promoted or gate["model_sha256"].get(speaker) != promoted:
                return "FORCED", f"{speaker}: audition model hash differs from promoted model"
        page_hash = file_hash(audition_root / "listen.html")
        store = SignoffStore(audition_root, signoff_path)
        signed = {speaker: store.verdict_for(speaker) for speaker in models}
        if any(row is None for row in signed.values()):
            return "ON", "owner identity review pending for: " + ", ".join(
                speaker for speaker, row in signed.items() if row is None)
        for speaker, row in signed.items():
            if row["model_sha256"] != models[speaker] or row["page_sha256"] != page_hash or row["stale"]:
                return "FORCED", f"{speaker}: owner sign-off stale for promoted model or page"
        rejected = [speaker for speaker, row in signed.items() if row["verdict"] != "accept"]
        if rejected:
            return "BLOCKED", "owner rejected identity for: " + ", ".join(rejected)
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        return "BLOCKED", f"audition evidence unreadable: {error}"
    return "OFF", "owner accepted current promoted models on this audition page"


def _production_evidence(model_store: Path, *, production_record: Path | None = None,
                         production_store=None, signoff_record: Path) -> tuple[tuple[str, str, str], str | None]:
    """Fingerprint current planner eligibility; identity/page evidence is not recipe approval."""
    from qa.signoff import DEFAULT_PRODUCTION_RECORD, ProductionDecisionStore
    from run.generate_dub import plan_speaker

    if production_store is not None and production_record is not None:
        raise ValueError("provide only one of production_record or production_store")
    if production_store is None:
        production_store = ProductionDecisionStore(
            production_record or DEFAULT_PRODUCTION_RECORD)
    else:
        production_store.refresh()

    evidence = []
    blocked = []
    for speaker in sorted(reference_set.PRODUCTION_SPEAKERS):
        planned = plan_speaker(
            speaker, model_store=model_store, require_rvc=True,
            explicit_preview=False, signoff_record=signoff_record,
            production_store=production_store)
        pending = []
        for key in ("pending_lines", "pending_review_lines"):
            for line in planned.get(key, ()):
                decision = line.get("production", {})
                pending.append((line.get("line_id"), line.get("line_hash"),
                                line.get("recipe_hash"), decision.get("model_state"),
                                decision.get("recipe_state"), decision.get("take_state"),
                                decision.get("generation_permitted"), decision.get("eligible"),
                                key == "pending_review_lines"))
        evidence.append((speaker, bool(planned.get("rvc_ready")),
                         bool(planned.get("production_ready")), tuple(sorted(pending))))
        if not planned.get("rvc_ready"):
            blocked.append(f"{speaker}: {planned.get('blocked_reason') or 'RVC model is not production-ready'}")
        elif not planned.get("production_ready"):
            why = (planned.get("production_blocked_reason")
                   or "current production recipe or take is not approved")
            blocked.append(f"{speaker}: {why}")
    fingerprint = (_json_hash(evidence), _json_hash({"production": "current-planner-eligibility-v1"}),
                   _json_hash({"code": "production-graph-evidence-v1"}))
    return fingerprint, "; ".join(blocked) or None


def derive_workflow_plan(conn: sqlite3.Connection, *,
                          step_fingerprints: dict[str, tuple[str, str, str]] | None = None,
                          enabled_optional: set[str] | None = None,
                          blockers: dict[str, str] | None = None,
                          dataset_root: str | Path = ROOT / "bin/staging/rvc/dataset",
                          model_store: str | Path = Path("/prod/audiomodels/tf2hu"),
                          audition_root: str | Path = ROOT / "bin/staging/audition",
                          signoff_path: str | Path = ROOT / "qa/audition_signoff.tsv",
                          production_record: str | Path | None = None,
                          production_store=None,
                          signoff_record: str | Path = ROOT / "qa/signoff.tsv") -> list[dict]:
    step_fingerprints = step_fingerprints or {}
    enabled_optional = enabled_optional or set()
    blockers = blockers or {}
    evidence_status = {}
    models = {}
    speaker_evidence: dict[str, list[str]] = {}
    adoptable: tuple[str, ...] = ()
    try:
        retrain_fp, retrain_problem, models, speaker_evidence, adoptable = _identity_evidence(Path(dataset_root), Path(model_store))
        if retrain_problem:
            evidence_status["rvc_identity_retrain"] = ("FORCED", retrain_problem)
    except ValueError as error:
        retrain_fp = None
        evidence_status["rvc_identity_retrain"] = ("BLOCKED", str(error))
    if retrain_fp is not None and not retrain_problem and models:
        evidence_status["owner_identity_audition"] = _audition_evidence(
            Path(audition_root), Path(signoff_path), models)
    else:
        evidence_status["owner_identity_audition"] = ("BLOCKED", "validated promoted model set unavailable")
    try:
        production_fp, production_problem = _production_evidence(
            Path(model_store),
            production_record=Path(production_record) if production_record is not None else None,
            production_store=production_store, signoff_record=Path(signoff_record))
        if production_problem:
            evidence_status["synthesize_dub"] = ("BLOCKED", production_problem)
    except (OSError, ValueError, UnicodeError, csv.Error) as error:
        production_fp = (_json_hash({"unavailable": str(error)}),
                         _json_hash({"production": "unavailable"}),
                         _json_hash({"code": "production-graph-evidence-v1"}))
        evidence_status["synthesize_dub"] = (
            "BLOCKED", f"current production eligibility unavailable: {error}")
    from run.rvc_train import file_hash
    audition_files = ("selection.json", "audition.tsv", "gate-verdicts.json", "listen.html")
    try:
        artifact_hashes = {name: file_hash(Path(audition_root) / name)
                           for name in audition_files if (Path(audition_root) / name).is_file()}
    except OSError as error:
        evidence_status["owner_identity_audition"] = (
            "BLOCKED", f"audition artifacts unreadable: {error}")
        artifact_hashes = {}
    audition_fp = (_json_hash({"models": models, "dataset": retrain_fp[0] if retrain_fp else None,
                              "artifacts": artifact_hashes}),
                   _json_hash({"audition": "owner-ear"}), _json_hash({"code": "audition-evidence-v1"}))
    result = []
    stale_upstream: set[str] = set()
    for number, step in enumerate(WORKFLOW_STEPS, 1):
        fp = step_fingerprints.get(step.name, (retrain_fp if step.name == "rvc_identity_retrain"
                   else audition_fp if step.name == "owner_identity_audition" else _fingerprint_for(step.name)))
        if fp is None:
            fp = _fingerprint_for(step.name)
        if step.name == "synthesize_dub":
            fp = (_json_hash({"declared_inputs": fp[0], "production_evidence": production_fp[0]}),
                  fp[1], fp[2])
        match = conn.execute("SELECT 1 FROM step_run WHERE step_name=? AND input_hash=? AND parameters_hash=? AND code_hash=? AND status='passed' LIMIT 1", (step.name, *fp)).fetchone()
        upstream_stale = any(dep in stale_upstream for dep in step.depends_on)
        reason = ""
        if step.name in blockers:
            status, reason = "BLOCKED", blockers[step.name]
        elif step.name in evidence_status and evidence_status[step.name][0] == "BLOCKED":
            status, reason = evidence_status[step.name]
        elif step.name in evidence_status and evidence_status[step.name][0] == "FORCED":
            status, reason = evidence_status[step.name]
        elif any(dep in {item["step"] for item in result if item["status"] == "BLOCKED"} for dep in step.depends_on):
            status, reason = "BLOCKED", f"blocked by upstream step {next(dep for dep in step.depends_on if dep in {item['step'] for item in result if item['status'] == 'BLOCKED'})}"
        elif step.optional:
            status = "ON" if step.name in enabled_optional else "OFF"
            reason = "enabled by user" if status == "ON" else "disabled by user"
        elif step.name in evidence_status and evidence_status[step.name][0] == "ON":
            status, reason = evidence_status[step.name]
        elif step.name in evidence_status and evidence_status[step.name][0] == "OFF":
            if match and not upstream_stale:
                status, reason = evidence_status[step.name]
            else:
                status, reason = "FORCED", "stale: no matching audition step_run or upstream step is stale"
        elif match and not upstream_stale:
            status, reason = "OFF", f"up to date (hash {fp[0][:12]} matches)"
        else:
            status = "FORCED"
            reason = "stale: no matching step_run in ledger"
        if status in ("FORCED", "ON", "BLOCKED"):
            stale_upstream.add(step.name)
        result.append({"number": number, "step": step.name, "title": step.title,
                       "inputs": step.inputs, "depends_on": step.depends_on,
                       "optional": step.optional, "status": status, "reason": reason,
                        "togglable": step.optional and status != "BLOCKED",
                        "speaker_evidence": speaker_evidence if step.name == "rvc_identity_retrain" else {},
                        "adoptable_speakers": adoptable if step.name == "rvc_identity_retrain" else (),
                        "evidence_status": evidence_status.get(step.name, (None, ""))[0],
                        "input_hash": fp[0], "parameters_hash": fp[1], "code_hash": fp[2]})
    return result


def toggle_step(plan: list[dict], step_name: str, enabled: bool) -> list[dict]:
    entry = next((item for item in plan if item["step"] == step_name), None)
    if entry is None:
        raise ValueError(f"unknown workflow step: {step_name}")
    if entry["status"] == "FORCED" and not enabled:
        raise ValueError("cannot disable a FORCED step")
    if not entry["togglable"]:
        raise ValueError(f"step is not togglable: {step_name}")
    entry["status"] = "ON" if enabled else "OFF"
    entry["reason"] = "enabled by user" if enabled else "disabled by user"
    return plan


def render_ascii_workflow(plan: list[dict]) -> str:
    rows = [" #  STEP                 DEPENDS ON                              STATUS   REASON",
            "--- -------------------- --------------------------------------- -------- ----------------------------------------------"]
    for item in plan:
        deps = ", ".join(item["depends_on"]) or "—"
        rows.append(f"{item['number']:>2}  {item['step']:<20} {deps:<39} {item['status']:<8} {item['reason']}")
    return "\n".join(rows)


def force_rebuild(conn: sqlite3.Connection, step_name: str, *,
                  confirm_first: bool = False, confirm_second: bool = False) -> list[str]:
    if not (confirm_first and confirm_second):
        raise PermissionError("force-rebuild requires double confirmation")
    ordered = [step.name for step in WORKFLOW_STEPS]
    if step_name not in ordered:
        raise ValueError(f"unknown workflow step: {step_name}")
    downstream = {step_name}
    changed = True
    while changed:
        changed = False
        for step in WORKFLOW_STEPS:
            if step.name not in downstream and any(dep in downstream for dep in step.depends_on):
                downstream.add(step.name)
                changed = True
    invalidated = [name for name in ordered if name in downstream]
    with conn:
        conn.executemany("DELETE FROM step_run WHERE step_name=?", [(name,) for name in invalidated])
    return invalidated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--sqldiff-check", action="store_true")
    args = parser.parse_args(argv)
    if args.rebuild:
        print(json.dumps(rebuild_catalog(), sort_keys=True))
    if args.plan:
        conn = connect()
        try:
            init_schema(conn)
            print(render_ascii_workflow(derive_workflow_plan(conn)))
        finally:
            conn.close()
    if args.sqldiff_check:
        staging = ROOT / "bin/staging"
        staging.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=staging) as directory:
            first, second = Path(directory) / "first.db", Path(directory) / "second.db"
            rebuild_catalog(first)
            rebuild_catalog(second)
            result = subprocess.run(["sqldiff", str(first), str(second)],
                                    capture_output=True, text=True, check=False)
            if result.returncode or result.stdout:
                raise RuntimeError(f"sqldiff mismatch: {result.stderr}{result.stdout}")
            print("sqldiff: identical")
    if not (args.rebuild or args.plan or args.sqldiff_check):
        parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
