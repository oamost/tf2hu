"""Deterministic catalog loader and content-addressed workflow ledger."""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from functools import lru_cache
import hashlib
import json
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
    depends_on: tuple[str, ...]
    optional: bool = False


WORKFLOW_STEPS = (
    WorkflowStep("bootstrap", ()),
    WorkflowStep("extract_input", ("bootstrap",)),
    WorkflowStep("verify_translation", ("extract_input",)),
    WorkflowStep("train_rvc", ("extract_input", "verify_translation")),
    WorkflowStep("synthesize_dub", ("verify_translation", "train_rvc")),
    WorkflowStep("carry_nonverbal", ("extract_input",)),
    WorkflowStep("qa_gate", ("synthesize_dub", "carry_nonverbal")),
    WorkflowStep("install_overlay", ("qa_gate",), True),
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
        translation_rows.append((row["path"], row["hungarian"], row.get("tags", ""),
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
            conn.executemany("INSERT INTO translation VALUES (?, ?, ?, ?) ON CONFLICT(line_id) DO UPDATE SET hungarian=excluded.hungarian, tags=excluded.tags, source_hash=excluded.source_hash", translations)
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


def derive_workflow_plan(conn: sqlite3.Connection, *,
                         step_fingerprints: dict[str, tuple[str, str, str]] | None = None,
                         enabled_optional: set[str] | None = None,
                         blockers: dict[str, str] | None = None) -> list[dict]:
    step_fingerprints = step_fingerprints or {}
    enabled_optional = enabled_optional or set()
    blockers = blockers or {}
    result = []
    stale_upstream: set[str] = set()
    for number, step in enumerate(WORKFLOW_STEPS, 1):
        fp = step_fingerprints.get(step.name, _fingerprint_for(step.name))
        match = conn.execute("SELECT 1 FROM step_run WHERE step_name=? AND input_hash=? AND parameters_hash=? AND code_hash=? AND status='passed' LIMIT 1", (step.name, *fp)).fetchone()
        upstream_stale = any(dep in stale_upstream for dep in step.depends_on)
        reason = ""
        if step.name in blockers:
            status, reason = "BLOCKED", blockers[step.name]
        elif any(dep in {item["step"] for item in result if item["status"] == "BLOCKED"} for dep in step.depends_on):
            status, reason = "BLOCKED", f"blocked by upstream step {next(dep for dep in step.depends_on if dep in {item['step'] for item in result if item['status'] == 'BLOCKED'})}"
        elif step.optional:
            status = "ON" if step.name in enabled_optional else "OFF"
            reason = "enabled by user" if status == "ON" else "disabled by user"
        elif match and not upstream_stale:
            status, reason = "OFF", f"up to date (hash {fp[0][:12]} matches)"
        else:
            status = "FORCED"
            reason = "stale: no matching step_run in ledger"
        if status in ("FORCED", "ON", "BLOCKED"):
            stale_upstream.add(step.name)
        result.append({"number": number, "step": step.name, "depends_on": step.depends_on,
                       "optional": step.optional, "status": status, "reason": reason,
                       "togglable": step.optional and status != "BLOCKED",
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
