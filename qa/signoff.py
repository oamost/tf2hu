"""Append-only, page-bound audition judgments; never a measured PASS verdict.

Only record an owner-ear judgment after the owner explicitly gives it. This
module preserves that judgment, not evidence of a mechanical gate passing.

Two independent decision scopes live here. ``SignoffStore`` keeps the legacy
owner-ear model/donor judgments unchanged. ``ProductionDecisionStore`` records
explicit recipe and take decisions keyed to exact text/model/donor/recipe and,
for takes, exact audio bytes. ``HistoricalTakeEvidence`` exposes the frozen
2026-10-27 captured takes read-only; its historical recipe is unknown and it can
only veto the exact captured speaker, line, model and audio bytes.
"""
import argparse
import csv
from datetime import date as Date
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
from typing import NamedTuple


COLUMNS = ("date", "speaker", "verdict", "basis", "model_sha256",
           "page_sha256", "seed", "note")
VERDICTS = ("accept", "reject")
BASES = ("owner-ear", "owner-ear-veto-donor", "gate")
DEFAULT_RECORD = Path(__file__).with_name("audition_signoff.tsv")

PRODUCTION_COLUMNS = ("version", "date", "scope", "speaker", "line_id",
                      "line_hash", "model_sha256", "voice_donor", "recipe_hash",
                      "audio_sha256", "page_sha256", "verdict", "note")
PRODUCTION_VERSION = "1"
PRODUCTION_SCOPES = ("recipe", "take")
PRODUCTION_VALIDATION_STATES = ("validated", "unvalidated",
                                "forced-write-failed", "unknown")
PRODUCTION_STATUSES = ("true", "false")
PRODUCTION_SIDECAR_COLUMNS = ("speaker", "line_id", "line_hash", "recipe_hash",
                              "model_sha256", "voice_donor", "audio_sha256",
                              "take", "audition_only", "preview", "validation")
DEFAULT_PRODUCTION_RECORD = Path(__file__).with_name("production_decisions.tsv")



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


class HistoricalTakeEvidence:
    """Read-only adapter over the frozen 2026-10-27 captured owner review.

    The source is parsed once per instance. Every record keeps the originally
    captured speaker, line, model, audio and page bytes plus the owner's verdict
    and verbatim note (including the unresolved SPY-0571 bad/"perfect" conflict).
    The recipe and text identity were never captured, so they stay unknown. This
    adapter never reads installed models, never writes, and never becomes a
    sign-off by itself.
    """

    def __init__(self, path=None):
        from qa import diagnostic_selection
        source = diagnostic_selection.OWNER_REVIEW if path is None else path
        self.path = Path(source)
        document = diagnostic_selection.frozen_selection(self.path)
        records = []
        index = {}
        for row in document["judgments"]:
            captured_speaker, _, line_id = row["id"].partition(":")
            if captured_speaker != row["speaker"] or not line_id:
                raise ValueError("historical take ID does not match its speaker")
            record = {
                "id": row["id"],
                "speaker": row["speaker"],
                "line_id": line_id,
                "model_sha256": row["model_sha256"],
                "audio_sha256": row["audio_sha256"],
                "english_audio_sha256": row["english_audio_sha256"],
                "page_sha256": row["page_sha256"],
                "verdict": row["verdict"],
                "note": row["note"],
                "captured": True,
                "recipe_hash": None,
                "recipe_known": False,
            }
            key = (record["speaker"], line_id, record["model_sha256"],
                   record["audio_sha256"])
            if key in index:
                raise ValueError("duplicate captured take evidence")
            index[key] = record
            records.append(record)
        self._records = tuple(records)
        self._index = index
        self.unjudged = tuple(document["unjudged"])
        self.conflicts = tuple(document["conflicts"])

    @property
    def records(self):
        return tuple(dict(record) for record in self._records)

    def record_for(self, speaker, line_id, model_sha256, audio_sha256):
        """Exact captured-take lookup; any mismatch is simply not this take."""
        _speaker(speaker)
        _line_id(line_id)
        _sha256(model_sha256)
        _sha256(audio_sha256)
        record = self._index.get((speaker, line_id, model_sha256, audio_sha256))
        return None if record is None else dict(record)

    def take_verdict_for(self, speaker, line_id, model_sha256, audio_sha256):
        record = self.record_for(speaker, line_id, model_sha256, audio_sha256)
        return None if record is None else record["verdict"]

    def rejected_exact(self, speaker, line_id, model_sha256, audio_sha256):
        return self.take_verdict_for(speaker, line_id, model_sha256,
                                     audio_sha256) == "bad"


def _speaker(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", value):
        raise ValueError("invalid speaker identity")
    return value


def _line_id(value):
    if (not isinstance(value, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value)):
        raise ValueError("invalid line identity")
    return value


def _donor(value):
    if value == "":
        return value
    return _speaker(value)


def _plain(value):
    if not isinstance(value, str):
        raise ValueError("expected a plain text field")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("field must be a single TSV-safe plain line")
    return value


def _validate_production(row):
    if set(row) != set(PRODUCTION_COLUMNS) or any(not isinstance(value, str)
                                                  for value in row.values()):
        raise ValueError("production decision must contain exactly the declared "
                         "text columns")
    if row["version"] != PRODUCTION_VERSION:
        raise ValueError("unknown production decision version: " + row["version"])
    if Date.fromisoformat(row["date"]).isoformat() != row["date"]:
        raise ValueError("date must be YYYY-MM-DD")
    if row["scope"] not in PRODUCTION_SCOPES:
        raise ValueError("unknown production decision scope: " + row["scope"])
    _speaker(row["speaker"])
    _line_id(row["line_id"])
    for key in ("line_hash", "model_sha256", "recipe_hash", "page_sha256"):
        _sha256(row[key])
    _donor(row["voice_donor"])
    if row["scope"] == "take":
        _sha256(row["audio_sha256"])
    elif row["audio_sha256"] != "":
        raise ValueError("recipe decisions must not bind take audio bytes")
    if row["verdict"] not in VERDICTS:
        raise ValueError("unknown verdict: " + row["verdict"])
    _plain(row["note"])


def _read_production(text):
    if not text:
        return []
    if not text.endswith("\n"):
        raise ValueError("production decision record must end in a newline")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t", strict=True)
    if tuple(reader.fieldnames or ()) != PRODUCTION_COLUMNS:
        raise ValueError("production decision header does not match the declared "
                         "version; refusing to migrate an existing ledger")
    rows = list(reader)
    for row in rows:
        _validate_production(row)
    return rows


def _status(row, key):
    value = row[key]
    if value not in PRODUCTION_STATUSES:
        raise ValueError(f"audition {key} status is missing or unknown")
    return value == "true"


def _take_path(audition_dir, value):
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError("take must be a relative POSIX path")
    relative = PurePosixPath(value)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise ValueError("take must stay inside the audition directory")
    candidate = audition_dir
    for part in relative.parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise ValueError("take path must not contain symlinks")
    resolved = candidate.resolve()
    root = audition_dir.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError("take must stay inside the audition directory")
    if not resolved.is_file():
        raise ValueError("take bytes are missing from the audition directory")
    return resolved


def _production_evidence(audition_dir, speaker, line_id):
    """Derive identities from the bound sidecar and the actual take bytes."""
    audition_dir = Path(audition_dir)
    _speaker(speaker)
    _line_id(line_id)
    sidecar = audition_dir / "audition.tsv"
    with sidecar.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", strict=True)
        fieldnames = tuple(reader.fieldnames or ())
        if len(fieldnames) != len(set(fieldnames)):
            raise ValueError("audition.tsv has duplicate column names")
        missing = [name for name in PRODUCTION_SIDECAR_COLUMNS
                   if name not in fieldnames]
        if missing:
            raise ValueError("audition.tsv lacks production evidence columns: "
                             + ", ".join(missing))
        rows = list(reader)
    for row in rows:
        if None in row:
            raise ValueError("audition.tsv row has more cells than its header")
        if any(value is None for value in row.values()):
            raise ValueError("audition.tsv row has fewer cells than its header")
    matches = [row for row in rows
               if row["speaker"] == speaker and row["line_id"] == line_id]
    if len(matches) != 1:
        raise ValueError("audition.tsv must contain exactly one row for "
                         f"{speaker}/{line_id}")
    row = matches[0]
    declared_audio = _sha256(row["audio_sha256"])
    take = _take_path(audition_dir, row["take"])
    actual_audio = hashlib.sha256(take.read_bytes()).hexdigest()
    if actual_audio != declared_audio:
        raise ValueError("take bytes differ from the bound audition sidecar")
    validation = row["validation"]
    if validation not in PRODUCTION_VALIDATION_STATES:
        raise ValueError("audition validation status is missing or unknown")
    return {
        "line_id": line_id,
        "line_hash": _sha256(row["line_hash"]),
        "recipe_hash": _sha256(row["recipe_hash"]),
        "model_sha256": _sha256(row["model_sha256"]),
        "voice_donor": _donor(row["voice_donor"]),
        "audio_sha256": actual_audio,
        "take": row["take"],
        "audition_only": _status(row, "audition_only"),
        "preview": _status(row, "preview"),
        "validation": validation,
    }


class ProductionDecisionStore:
    """Append-only recipe/take decisions, separate from model/donor sign-offs.

    The historical adapter is parsed once here so every eligibility evaluation
    sees the same frozen captured evidence. Model and donor decisions stay in
    ``SignoffStore``; this store refuses those scopes.

    Production rows are held in an indexed per-instance snapshot: ``latest`` is
    an exact-context lookup and never reparses the TSV. The snapshot is built by
    the constructor and ``refresh()``; callers must call ``refresh()`` before a
    planning pass or batch after an external owner update. There is no mtime or
    stat shortcut and no global frozen-history cache. ``rows()`` returns copies
    of the current snapshot and never leaks mutable internal rows.
    """

    def __init__(self, path=DEFAULT_PRODUCTION_RECORD, *, historical_path=None):
        self.path = Path(path)
        self.historical = HistoricalTakeEvidence(historical_path)
        self._rows = ()
        self._index = {}
        self.refresh()

    def refresh(self):
        """Re-read and content-validate the source, rebuilding the index.

        Explicit only: external edits stay invisible until this call so a
        planning or batch pass has one consistent decision snapshot.
        """
        rows = []
        if self.path.exists():
            with self.path.open(encoding="utf-8", newline="") as handle:
                fcntl.flock(handle, fcntl.LOCK_SH)
                rows = _read_production(handle.read())
        self._install(rows)
        return len(self._rows)

    def _install(self, rows):
        index = {}
        for row in rows:
            key = (row["scope"], row["speaker"], row["line_id"],
                   row["line_hash"], row["model_sha256"], row["voice_donor"],
                   row["recipe_hash"], row["audio_sha256"])
            current = index.get(key)
            # File order is append order, so a same-date later row wins.
            if current is None or row["date"] >= current["date"]:
                index[key] = dict(row)
        self._rows = tuple(dict(row) for row in rows)
        self._index = index

    def rows(self):
        """Copy of the current snapshot; call ``refresh`` for external edits."""
        return [dict(row) for row in self._rows]

    def latest(self, scope, *, speaker, line_id, line_hash, model_sha256,
               voice_donor="", recipe_hash, audio_sha256=None):
        """Latest dated matching record from the snapshot; order breaks ties."""
        if scope not in PRODUCTION_SCOPES:
            raise ValueError("unknown production decision scope: " + str(scope))
        _speaker(speaker)
        _line_id(line_id)
        _sha256(line_hash)
        _sha256(model_sha256)
        _donor(voice_donor)
        _sha256(recipe_hash)
        if scope == "take":
            if audio_sha256 is None:
                raise ValueError("take decisions require exact audio bytes")
            _sha256(audio_sha256)
        else:
            if audio_sha256 is not None:
                raise ValueError("recipe decisions do not bind take audio bytes")
            audio_sha256 = ""
        row = self._index.get((scope, speaker, line_id, line_hash,
                               model_sha256, voice_donor, recipe_hash,
                               audio_sha256))
        return None if row is None else dict(row)

    def append(self, *, audition_dir, speaker, line_id, scope, date, verdict,
               note=""):
        """Record one decision; identities never come from the caller."""
        audition_dir = Path(audition_dir)
        _speaker(speaker)
        _line_id(line_id)
        if scope not in PRODUCTION_SCOPES:
            raise ValueError("unknown production decision scope: " + str(scope))
        if verdict not in VERDICTS:
            raise ValueError("unknown verdict: " + str(verdict))
        page_sha256 = _bound_page(audition_dir)
        evidence = _production_evidence(audition_dir, speaker, line_id)
        if verdict == "accept":
            if evidence["audition_only"]:
                raise ValueError("diagnostic-only audition cannot be "
                                 "production-approved")
            if evidence["validation"] != "validated":
                raise ValueError("unvalidated or failed sample cannot be "
                                 "production-approved")
            if scope == "take" and evidence["preview"]:
                raise ValueError("explicit preview sample cannot be approved as "
                                 "a production take")
        row = dict(version=PRODUCTION_VERSION, date=date, scope=scope,
                   speaker=speaker, line_id=line_id,
                   line_hash=evidence["line_hash"],
                   model_sha256=evidence["model_sha256"],
                   voice_donor=evidence["voice_donor"],
                   recipe_hash=evidence["recipe_hash"],
                   audio_sha256=(evidence["audio_sha256"]
                                 if scope == "take" else ""),
                   page_sha256=page_sha256, verdict=verdict, note=note)
        _validate_production(row)
        if (verdict == "accept" and scope == "take"
                and self.historical.rejected_exact(
                    speaker, line_id, evidence["model_sha256"],
                    evidence["audio_sha256"])):
            raise ValueError("captured take was historically rejected; an "
                             "explicit historical judgment revision is required")
        # a+ never truncates or replaces an existing byte of decision history.
        with self.path.open("a+", encoding="utf-8", newline="") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            text = handle.read()
            existing = _read_production(text)
            if _bound_page(audition_dir) != page_sha256:
                raise ValueError("audition evidence changed; rebuild audition page")
            if _production_evidence(audition_dir, speaker, line_id) != evidence:
                raise ValueError("audition evidence changed; rebuild audition page")
            if row in existing:
                raise ValueError(f"duplicate production decision: "
                                 f"{scope}/{speaker}/{line_id}")
            writer = csv.DictWriter(handle, fieldnames=PRODUCTION_COLUMNS,
                                    delimiter="\t", lineterminator="\n")
            if not text:
                writer.writeheader()
            writer.writerow(row)
            handle.flush()
            os.fsync(handle.fileno())
            self._install(existing + [row])
        return row


class ProductionEligibility(NamedTuple):
    """Two distinct permissions; neither replaces the caller's model verdict.

    ``generation_permitted`` is the production render permission: a new render
    under an accepted recipe and a ready model, but not under a pending/rejected
    recipe or an explicit preview. Isolated previews use their separate caller
    path and never appear here as permitted. ``eligible`` is the final-artifact
    permission and additionally requires an accepted exact take. A recipe
    acceptance never approves a model or a take.
    """

    model_state: str
    recipe_state: str
    take_state: str
    take_source: str
    generation_permitted: bool
    eligible: bool
    reason: str


def evaluate_production_eligibility(store, *, speaker, line_id, line_hash,
                                    model_sha256, voice_donor="", recipe_hash,
                                    audio_sha256=None, model_ready,
                                    explicit_preview=False):
    """Pure read of production decisions plus exact captured-take evidence.

    Model readiness stays the caller's verdict (including donor vetoes). A recipe
    acceptance never approves a model or a preview, a take acceptance never
    approves a recipe, and a rejected take never resumes through recipe
    acceptance. Historical bad bytes veto only their exact capture and never
    become a model, donor or future-recipe rejection.
    """
    _speaker(speaker)
    _line_id(line_id)
    _sha256(line_hash)
    _sha256(model_sha256)
    _donor(voice_donor)
    _sha256(recipe_hash)
    if audio_sha256 is not None:
        _sha256(audio_sha256)
    if not isinstance(model_ready, bool):
        raise TypeError("model_ready must be an explicit bool")
    if not isinstance(explicit_preview, bool):
        raise TypeError("explicit_preview must be an explicit bool")
    key = dict(speaker=speaker, line_id=line_id, line_hash=line_hash,
               model_sha256=model_sha256, voice_donor=voice_donor,
               recipe_hash=recipe_hash)
    recipe_row = store.latest("recipe", **key)
    recipe_state = ("pending" if recipe_row is None
                    else "rejected" if recipe_row["verdict"] == "reject"
                    else "accepted")
    take_row = (store.latest("take", **key, audio_sha256=audio_sha256)
                if audio_sha256 is not None else None)
    captured_bad = (audio_sha256 is not None
                    and store.historical.rejected_exact(
                        speaker, line_id, model_sha256, audio_sha256))
    if captured_bad:
        take_state, take_source = "rejected", "historical"
    elif take_row is not None:
        take_state = "rejected" if take_row["verdict"] == "reject" else "accepted"
        take_source = "record"
    else:
        take_state, take_source = "pending", "none"
    model_state = "ready" if model_ready else "not-ready"
    generation_permitted = (model_state == "ready"
                            and recipe_state == "accepted"
                            and not explicit_preview)
    eligible = generation_permitted and take_state == "accepted"
    if explicit_preview:
        reason = "explicit preview never becomes production approval"
    elif captured_bad:
        reason = ("captured take was rejected for exactly these speaker, line, "
                  "model and audio bytes")
    elif take_state == "rejected":
        reason = "exact take was explicitly rejected"
    elif recipe_state == "rejected":
        reason = "recipe was explicitly rejected for this context"
    elif recipe_state == "pending":
        reason = "no production decision for this recipe"
    elif (take_state == "pending" and audio_sha256 is None
          and generation_permitted):
        reason = "generation permitted; no take bytes evaluated for acceptance"
    elif take_state == "pending" and audio_sha256 is not None:
        reason = "no production decision for these exact take bytes"
    elif model_state != "ready":
        reason = "model is not ready for production"
    else:
        reason = "recipe, take and model are production-eligible"
    return ProductionEligibility(model_state=model_state,
                                 recipe_state=recipe_state,
                                 take_state=take_state,
                                 take_source=take_source,
                                 generation_permitted=generation_permitted,
                                 eligible=eligible, reason=reason)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audition-dir", type=Path, required=True)
    parser.add_argument("--record", type=Path,
                        help="decision TSV (defaults by selected mode)")
    parser.add_argument("--date", required=True, help="Owner judgment date, YYYY-MM-DD")
    parser.add_argument("--speaker", required=True)
    parser.add_argument("--verdict", choices=VERDICTS, required=True)
    parser.add_argument("--scope", choices=PRODUCTION_SCOPES,
                        help="record an explicit production recipe or take decision")
    parser.add_argument("--line-id", help="required for --scope recipe|take")
    parser.add_argument("--basis", choices=BASES,
                        help="legacy model/donor sign-off basis")
    parser.add_argument("--seed", type=int,
                        help="legacy model/donor audition seed")
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    if args.scope is not None:
        if args.basis is not None or args.seed is not None:
            parser.error("--basis and --seed apply only to legacy sign-offs and "
                         "cannot be used with --scope")
        if not args.line_id:
            parser.error("--line-id is required with --scope")
        try:
            store = ProductionDecisionStore(
                args.record if args.record is not None else DEFAULT_PRODUCTION_RECORD)
            row = store.append(audition_dir=args.audition_dir,
                               speaker=args.speaker, line_id=args.line_id,
                               scope=args.scope, date=args.date,
                               verdict=args.verdict, note=args.note)
        except (OSError, ValueError, csv.Error) as error:
            parser.error(str(error))
        if args.scope == "recipe":
            implication = ("Recipe decision recorded; this does not accept a "
                           "production take or model. Take approval is a separate "
                           "decision.")
        else:
            implication = ("Exact take decision recorded; this does not approve "
                           "the model or any other take.")
        print(f"Production decision scope={args.scope} speaker={args.speaker} "
              f"line_id={args.line_id} verdict={args.verdict}: {implication}",
              file=sys.stderr)
    else:
        if args.line_id is not None:
            parser.error("--line-id is valid only with --scope recipe|take")
        if args.basis is None or args.seed is None:
            parser.error("legacy sign-offs require both --basis and --seed; use "
                         "--scope recipe|take for production decisions")
        try:
            store = SignoffStore(
                args.audition_dir,
                args.record if args.record is not None else DEFAULT_RECORD)
            row = store.append(date=args.date, speaker=args.speaker,
                               verdict=args.verdict, basis=args.basis,
                               seed=args.seed, note=args.note)
        except (OSError, ValueError, csv.Error) as error:
            parser.error(str(error))
    print(json.dumps(row, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
