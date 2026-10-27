"""Execute the bound steps of the declared workflow, never treating review as rendering."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import uuid

from run import catalog_db


def _commands(row: dict, *, dataset_root: Path, model_store: Path,
              audition_root: Path) -> list[list[str]] | None:
    python = sys.executable
    if row["step"] == "rvc_identity_retrain":
        speakers = sorted(name for name, issues in row["speaker_evidence"].items() if issues)
        if not speakers:
            return None
        command = [python, "-m", "run.rvc_retrain", *speakers,
                   "--dataset-root", str(dataset_root), "--model-root", str(model_store)]
        for speaker in speakers:
            if speaker in row["adoptable_speakers"]:
                command.extend(("--adopt", f"{speaker}={model_store / speaker}"))
        return [command]
    if row["step"] == "owner_identity_audition":
        if row["status"] == "ON":
            return []  # Page exists; only the owner can finish this step.
        return [[python, "-m", "run.audition", "--count", "10", "--root", str(audition_root),
                 "--model-store", str(model_store)],
                [python, "-m", "qa.audition_identity", "--root", str(audition_root),
                 "--out", str(audition_root / "identity.json")],
                [python, "-m", "run.audition", "--skip-render", "--root", str(audition_root),
                 "--model-store", str(model_store)]]
    return None


def _record_pass(conn: sqlite3.Connection, row: dict) -> None:
    # The row is from a freshly derived plan, not from pre-execution evidence.
    graph_hash = catalog_db._json_hash([asdict(step) for step in catalog_db.WORKFLOW_STEPS])
    run_id = f"step-dispatch:{uuid.uuid4().hex}"
    with conn:
        # The identity dispatch has no game-installation input. Empty game
        # metadata explicitly means not measured, not a fabricated game hash.
        conn.execute('INSERT INTO "run" VALUES (?, ?, ?, ?, ?)',
                     (run_id, "", "", graph_hash, "passed"))
        conn.execute("INSERT INTO step_run VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (run_id, row["step"], row["input_hash"], row["parameters_hash"],
                      row["code_hash"], None, "passed"))


def dispatch(conn: sqlite3.Connection, *, dataset_root: str | Path = catalog_db.ROOT / "bin/staging/rvc/dataset",
             model_store: str | Path = Path("/prod/audiomodels/tf2hu"),
             audition_root: str | Path = catalog_db.ROOT / "bin/staging/audition",
             signoff_path: str | Path = catalog_db.ROOT / "qa/audition_signoff.tsv",
             execute: bool = False, command_runner=None) -> int:
    """Walk graph order; only successful, verified work gets a passed row."""
    paths = dict(dataset_root=Path(dataset_root), model_store=Path(model_store),
                 audition_root=Path(audition_root), signoff_path=Path(signoff_path))
    runner = command_runner or (lambda command: subprocess.run(command, check=False).returncode)
    initial = catalog_db.derive_workflow_plan(conn, **paths)
    for declaration in catalog_db.WORKFLOW_STEPS:
        row = next(item for item in (catalog_db.derive_workflow_plan(conn, **paths) if execute else initial)
                   if item["step"] == declaration.name)
        if row["status"] == "OFF":
            continue
        if row["status"] == "BLOCKED":
            print(f"{row['step']}: BLOCKED: {row['reason']}")
            if execute:
                return 1
            continue
        current_identity = (row["step"] == "rvc_identity_retrain"
                            and bool(row["speaker_evidence"])
                            and not any(row["speaker_evidence"].values())
                            and row["evidence_status"] not in ("FORCED", "BLOCKED"))
        current_audition = (row["step"] == "owner_identity_audition"
                            and row["evidence_status"] == "OFF")
        if current_identity or current_audition:
            print(f"{row['step']}: evidence current; verification only (no rebuild)")
            if execute:
                _record_pass(conn, row)
            continue
        commands = _commands(row, **{key: paths[key] for key in ("dataset_root", "model_store", "audition_root")})
        if commands is None:
            print(f"{row['step']}: {row['status']}: no binding ({row['reason']})")
            if execute:
                return 1
            continue
        print(f"{row['step']}: {row['status']}: {row['reason']}")
        for command in commands:
            print("  " + shlex.join(command))
        if not execute:
            continue
        for command in commands:
            try:
                code = runner(command)
            except (OSError, subprocess.SubprocessError) as error:
                print(f"{row['step']}: command failed: {error}")
                return 1
            if code != 0:
                print(f"{row['step']}: command failed (exit {code})")
                return code
        fresh = next(item for item in catalog_db.derive_workflow_plan(conn, **paths)
                     if item["step"] == row["step"])
        if row["step"] == "rvc_identity_retrain":
            if fresh["evidence_status"] in ("FORCED", "BLOCKED") or any(fresh["speaker_evidence"].values()):
                print("rvc_identity_retrain: promoted identity evidence still stale; no success recorded")
                return 1
        elif fresh["evidence_status"] == "ON":
            print("owner_identity_audition: awaiting owner sign-offs; no success recorded")
            return 1
        elif fresh["evidence_status"] != "OFF":
            print(f"owner_identity_audition: evidence incomplete: {fresh['reason']}; no success recorded")
            return 1
        _record_pass(conn, fresh)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true", help="show commands without writing or running")
    mode.add_argument("--dry-run", action="store_true", help="same as --plan")
    mode.add_argument("--execute", action="store_true", help="execute bound graph steps")
    parser.add_argument("--db", default=str(catalog_db.DEFAULT_DB_PATH))
    parser.add_argument("--dataset-root", default=str(catalog_db.ROOT / "bin/staging/rvc/dataset"))
    parser.add_argument("--model-store", default="/prod/audiomodels/tf2hu")
    parser.add_argument("--audition-root", default=str(catalog_db.ROOT / "bin/staging/audition"))
    parser.add_argument("--signoff-path", default=str(catalog_db.ROOT / "qa/audition_signoff.tsv"))
    args = parser.parse_args(argv)
    uri = f"file:{Path(args.db).resolve()}?mode={'rw' if args.execute else 'ro'}"
    try:
        conn = sqlite3.connect(uri, uri=True)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            return dispatch(conn, dataset_root=args.dataset_root, model_store=args.model_store,
                            audition_root=args.audition_root, signoff_path=args.signoff_path,
                            execute=args.execute)
        finally:
            conn.close()
    except sqlite3.Error as error:
        print(f"workflow ledger unavailable: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
