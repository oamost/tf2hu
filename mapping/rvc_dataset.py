"""Stage manifest audio for RVC training (48 kHz mono s16, pinned RVC v2/48k).

The staged ``index.tsv`` is the dataset manifest: one row per training slice
linking the exact source utterance (``speaker``/``path``/``source_sha256``) to
the decoded WAV slice (``wav_path``/``sha256``) and, once an experiment was bound
with ``--experiment``, to its feature/F0 artifacts (``feature_*``, ``f0a_*``,
``f0b_*``) with content hashes; ``artifact_status`` stays empty when nothing was
inspected, so an unchecked row never claims ``missing`` or ``bound``.
``exclusions.tsv`` records every rejected manifest row with a fixed category and
the exact reason, so filtering stays auditable.  Both files are serialization
only; no audio bytes are embedded.  ``owner`` is always the manifest's explicit
speaker label (or the frozen sf12 owner mapping) and is the literal ``unknown``
when the label is absent - it is never inferred from a path, filename or voice
similarity.  Rows whose owner stays ``unknown`` are withheld from staging and
recorded in ``exclusions.tsv`` as ``category="unknown"``; they are never staged
under a guessed owner.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mapping.reference_set import voice_owner_for_path
from mapping.train_manifest import identity_exclusion_reason
from mapping.context import split_annotation

DEFAULT_RATE = 48000

UNKNOWN_OWNER = "unknown"
UNKNOWN_SPEAKERS = frozenset({"", "unknown", "unattributed", "unidentified", "none", "?"})
OWNER_BASES = ("manifest_speaker", "reference_set_path_rule", "unknown")
# Fixed categories so exclusion counts stay comparable across runs.  Currently
# emitted: dropped, owner-rejected, variant, missing-source, corrupt, unknown.
# too-short/duplicate are part of the contract for consumers but the staging
# gate has no producer for them yet.
EXCLUSION_CATEGORIES = ("dropped", "corrupt", "too-short", "duplicate",
                        "owner-rejected", "variant", "missing-source", "unknown")
EXCLUSION_FIELDS = ("speaker", "path", "role", "owner", "owner_basis",
                    "category", "reason", "source_sha256")
# RVC preprocessing names its artifacts after the dataset WAV stem, so the
# recorded stem is the join key; paths are relative to the experiment directory.
FEATURE_DIRECTORIES = {"v1": "3_feature256", "v2": "3_feature768"}
F0_COARSE_DIR, F0_NSF_DIR, F0_SUFFIX = "2a_f0", "2b-f0nsf", ".wav.npy"
ARTIFACT_FIELDS = ("feature_path", "feature_sha256", "f0a_path", "f0a_sha256",
                   "f0b_path", "f0b_sha256")
# Permitted ``artifact_status`` values on a materialised index; the staging
# writer emits "" when no experiment was inspected, otherwise the
# ``bind_artifacts`` result, so an unchecked row never claims absence.
ARTIFACT_STATUSES = ("missing", "incomplete", "bound")
INDEX_FIELDS = ("speaker", "path", "role", "wav_path", "bytes", "sha256",
                "seconds", "source_sha256", "sample_rate",
                "source_id", "source_group", "source_reason",
                "owner", "owner_basis",
                "feature_path", "feature_sha256", "f0a_path", "f0a_sha256",
                "f0b_path", "f0b_sha256", "artifact_status")
HASH = re.compile(r"[0-9a-f]{64}")


def source_id(speaker, path):
    """Stable utterance identity carried by every slice and artifact row."""
    return f"{speaker}/{path}"


def owner_record(speaker, path):
    """Return ``(owner, basis)``; an unusable label stays explicitly unknown."""
    label = str(speaker or "").strip()
    if label.lower() in UNKNOWN_SPEAKERS:
        return UNKNOWN_OWNER, "unknown"
    owner = voice_owner_for_path(str(path or ""), label)
    return owner, ("manifest_speaker" if owner == label
                   else "reference_set_path_rule")


def sanitize(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value.replace("/", "_").replace("\\", "_")).strip("._") or "clip"


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def probe(path):
    data = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate,channels,sample_fmt,bits_per_sample", "-show_entries", "format=duration", "-of", "json", str(path)], text=True)
    obj = json.loads(data); stream = obj["streams"][0]
    bits = int(stream.get("bits_per_sample") or (16 if stream.get("sample_fmt") == "s16" else 0))
    return int(stream["channels"]), bits, int(stream["sample_rate"]), float(obj["format"]["duration"])


def validate_wav(path, rate, seconds):
    try: channels, bits, actual_rate, duration = probe(path)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError) as exc: return [f"probe failed: {exc}"]
    errors = []
    if channels != 1: errors.append(f"channels={channels}, expected 1")
    if bits != 16: errors.append(f"bits={bits}, expected 16")
    if actual_rate != rate: errors.append(f"sample_rate={actual_rate}, expected {rate}")
    if abs(duration - seconds) > 0.15: errors.append(f"duration={duration:.3f}, expected {seconds:.3f} +/- 0.15")
    return errors


def stem_collisions(rows):
    """Map (speaker, role, stem) -> how many distinct sources want that name.

    The same recording exists as both ``.mp3`` and ``.wav`` with different
    content and duration, so stripping the suffix silently merged two clips into
    one file and dropped one of them from training.
    """
    counts = {}
    for row in rows:
        if row["role"] not in ("train", "holdout"): continue
        key = (row["speaker"], row["role"], sanitize(Path(row["path"]).with_suffix("").as_posix()))
        counts[key] = counts.get(key, 0) + 1
    return counts


def output_stem(row, collisions):
    """Deterministic file stem; the source suffix disambiguates a shared stem."""
    stem = sanitize(Path(row["path"]).with_suffix("").as_posix())
    if collisions.get((row["speaker"], row["role"], stem), 0) < 2: return stem
    suffix = sanitize(Path(row["path"]).suffix.lstrip("."))
    return f"{stem}_{suffix}" if suffix else stem


def build_speech_probes(manifest_rows, catalogue_rows, speaker):
    """Select deterministic, metadata-only diagnostic speech clips.

    This protocol is diagnostic and does not replace production acceptance.
    """
    by_path = {row.get("id", row.get("path")): row for row in catalogue_rows}
    candidates = []
    for row in manifest_rows:
        path = row["path"]
        if row["role"] not in ("train", "holdout") or row["speaker"] != speaker:
            continue
        if identity_exclusion_reason(path, row["speaker"]):
            continue
        text = by_path.get(path)
        if not text or text.get("verdict") != "translate":
            continue
        english, _ = split_annotation(str(text.get("english", "")))
        words = re.findall(r"[A-Za-z]+(?:['’-][A-Za-z]+)*", english)
        if len(words) < 4:
            continue
        try:
            seconds = float(row["seconds"])
        except (TypeError, ValueError):
            continue
        if not 1.5 <= seconds <= 8.0:
            continue
        candidates.append((path, row, english))
    candidates.sort(key=lambda item: item[0])
    collisions = stem_collisions(manifest_rows)
    train = [x for x in candidates if x[1]["role"] == "train"]
    holdout = [x for x in candidates if x[1]["role"] == "holdout"]
    selected = []
    used_groups = set()
    for role_rows, needed in ((train, 3), (holdout, 2)):
        count = 0
        for path, row, english in role_rows:
            group = row["group"]
            if group in used_groups:
                continue
            used_groups.add(group)
            selected.append({"role": row["role"], "name": output_stem(row, collisions) + ".wav",
                             "path": path, "group": group, "english": english})
            count += 1
            if count == needed:
                break
        if count < needed:
            role = "train" if role_rows is train else "holdout"
            return {"status": "BLOCKED", "reason": f"need {needed} {role} clips; found {count}",
                    "eligible_train": len(train), "eligible_holdout": len(holdout), "clips": []}
    return {"status": "READY", "reason": "", "eligible_train": len(train),
            "eligible_holdout": len(holdout), "clips": selected}


def exclusion_category(reason):
    """Map an exact rejection message to a stable, countable category."""
    detail = str(reason or "")
    if detail.startswith("missing source"):
        return "missing-source"
    if detail.startswith("voice owned by"):
        return "owner-rejected"
    if "robot-processed" in detail or "MvM variant" in detail:
        return "variant"
    if detail.startswith("source performer unknown"):
        return "unknown"
    return "corrupt"


def exclusion_record(source_root, row, owner, basis, category, reason):
    """One auditable rejection; the exact reason is preserved verbatim."""
    if category not in EXCLUSION_CATEGORIES:
        raise ValueError(f"unknown exclusion category: {category}")
    source = Path(source_root) / row["path"]
    try:
        digest = sha256(source) if source.is_file() else ""
    except OSError:
        digest = ""
    return {"speaker": row["speaker"], "path": row["path"], "role": row["role"],
            "owner": owner, "owner_basis": basis, "category": category,
            "reason": reason, "source_sha256": digest}


def exclusion_counts(exclusions):
    counts = {}
    for item in exclusions:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    return {category: counts[category] for category in sorted(counts)}


def stage_one(row, source_root, dataset, output, prior, collisions, rate, force):
    """Stage one manifest row. Returns (record, issue); either may be None."""
    role = row["role"]
    speaker, rel, seconds = row["speaker"], row["path"], float(row["seconds"])
    source = source_root / rel
    if not source.is_file(): return None, f"missing source: {source}"
    dest = dataset / sanitize(speaker) / role / (output_stem(row, collisions) + ".wav")
    dest.parent.mkdir(parents=True, exist_ok=True)
    source_hash = sha256(source); key = dest.relative_to(output).as_posix()
    old = prior.get(key)
    reusable = (not force and old and old.get("source_sha256") == source_hash and old.get("sample_rate") == str(rate) and dest.is_file() and not validate_wav(dest, rate, seconds))
    if not reusable:
        temp = dest.with_name(f"{dest.name}.{os.getpid()}.partial.wav")
        try:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-ac", "1", "-ar", str(rate), "-c:a", "pcm_s16le", "-y", str(temp)], check=True)
            errors = validate_wav(temp, rate, seconds)
            if errors:
                temp.unlink(missing_ok=True); return None, f"{rel}: " + "; ".join(errors)
            os.replace(temp, dest)
        except Exception as exc:
            temp.unlink(missing_ok=True); return None, f"{rel}: conversion failed: {exc}"
    errors = validate_wav(dest, rate, seconds)
    if errors: return None, f"{rel}: " + "; ".join(errors)
    owner, basis = owner_record(speaker, rel)
    # ``artifact_status`` stays empty: no experiment was inspected here, so the
    # row must not assert that feature/F0 artifacts are absent.
    return {"speaker": speaker, "path": rel, "role": role, "wav_path": key,
            "bytes": str(dest.stat().st_size), "sha256": sha256(dest),
            "seconds": row["seconds"], "source_sha256": source_hash,
            "sample_rate": str(rate), "source_id": source_id(speaker, rel),
            "source_group": row.get("group", ""), "source_reason": row.get("reason", ""),
            "owner": owner, "owner_basis": basis,
            "feature_path": "", "feature_sha256": "", "f0a_path": "", "f0a_sha256": "",
            "f0b_path": "", "f0b_sha256": "", "artifact_status": ""}, None


def artifact_paths(record, version="v2", f0=True):
    """Experiment-relative feature/F0 paths for one decoded slice stem."""
    if version not in FEATURE_DIRECTORIES:
        raise ValueError(f"unknown RVC feature version: {version}")
    stem = Path(record["wav_path"]).stem
    paths = {"feature": f"{FEATURE_DIRECTORIES[version]}/{stem}.npy"}
    if f0:
        paths["f0a"] = f"{F0_COARSE_DIR}/{stem}{F0_SUFFIX}"
        paths["f0b"] = f"{F0_NSF_DIR}/{stem}{F0_SUFFIX}"
    return paths


def bind_artifacts(records, experiment, version="v2", f0=True):
    """Bind decoded slices to their RVC feature/F0 artifacts with content hashes.

    Absent artifacts stay empty instead of being guessed; ``artifact_status`` is
    ``bound`` only when every requested artifact exists and is hashed.
    """
    experiment = Path(experiment)
    bound = []
    for record in records:
        updated = dict(record)
        for field in ARTIFACT_FIELDS:
            updated[field] = ""
        paths = artifact_paths(record, version, f0)
        for kind, relative in paths.items():
            target = experiment / relative
            updated[f"{kind}_path"] = relative
            if target.is_file():
                updated[f"{kind}_sha256"] = sha256(target)
        complete = all(updated[f"{kind}_sha256"] for kind in paths)
        updated["artifact_status"] = "bound" if complete else "incomplete"
        bound.append(updated)
    return bound


def source_trace(rows):
    """Map every recorded slice/artifact path to the row holding its source identity."""
    trace = {}
    for row in rows:
        for kind in ("slice", "feature", "f0a", "f0b"):
            relative = row.get("wav_path" if kind == "slice" else f"{kind}_path") or ""
            if relative:
                trace[(kind, relative)] = row
    return trace


def index_errors(rows):
    """Report manifest rows that cannot prove a source identity or fake a hash."""
    errors = []
    for position, row in enumerate(rows, 1):
        label = f"row {position} ({row.get('wav_path') or row.get('path') or '?'})"
        speaker, path = (row.get("speaker") or "").strip(), (row.get("path") or "").strip()
        if not speaker:
            errors.append(f"{label}: speaker not recorded")
        if not path:
            errors.append(f"{label}: source path not recorded")
        if row.get("source_id") != source_id(speaker, path):
            errors.append(f"{label}: source_id does not match speaker/path")
        for field in ("sha256", "source_sha256"):
            if not HASH.fullmatch(row.get(field) or ""):
                errors.append(f"{label}: {field} is not a sha256 digest")
        owner = (row.get("owner") or "").strip()
        if not owner:
            errors.append(f"{label}: owner not recorded")
        elif owner != UNKNOWN_OWNER and path:
            expected = owner_record(speaker, path)
            if owner != expected[0] or row.get("owner_basis") != expected[1]:
                errors.append(f"{label}: owner disagrees with recorded source identity")
        elif owner == UNKNOWN_OWNER and row.get("owner_basis") != "unknown":
            errors.append(f"{label}: unknown owner must not carry a guessing basis")
        if row.get("owner_basis") not in OWNER_BASES:
            errors.append(f"{label}: owner_basis={row.get('owner_basis')!r} is not a known basis")
        stem = Path(row.get("wav_path") or "").name.rsplit(".", 1)[0]
        for kind in ("feature", "f0a", "f0b"):
            relative = row.get(f"{kind}_path") or ""
            digest = row.get(f"{kind}_sha256") or ""
            if digest and not HASH.fullmatch(digest):
                errors.append(f"{label}: {kind}_sha256 is not a sha256 digest")
            artifact_stem = Path(relative).name
            artifact_stem = artifact_stem[:-len(".npy")] if artifact_stem.endswith(".npy") else artifact_stem
            artifact_stem = artifact_stem[:-len(".wav")] if artifact_stem.endswith(".wav") else artifact_stem
            if relative and stem and artifact_stem != stem:
                errors.append(f"{label}: {kind}_path does not belong to the slice stem")
        status = row.get("artifact_status") or ""
        if status and status not in ARTIFACT_STATUSES:
            errors.append(f"{label}: artifact_status={status!r} is not a known status")
        if status == "bound":
            # Only the artifacts this producer actually recorded must be hashed:
            # a no-F0 (``--no-f0``) manifest legitimately has no f0a/f0b paths,
            # while ``feature`` is always required so an empty row cannot pass.
            required = ["feature"] + [kind for kind in ("f0a", "f0b")
                                      if row.get(f"{kind}_path")]
            if not all(row.get(f"{kind}_sha256") for kind in required):
                errors.append(f"{label}: bound artifacts are missing hashes")
    return errors


def write_index(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=INDEX_FIELDS, delimiter="\t",
                                lineterminator="\n", restval="")
        writer.writeheader()
        writer.writerows(rows)


def read_index(path):
    with Path(path).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_exclusions(path, exclusions):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=EXCLUSION_FIELDS, delimiter="\t",
                                lineterminator="\n", restval="")
        writer.writeheader()
        writer.writerows(exclusions)


def stage(manifest, source_root, output, rate=DEFAULT_RATE, force=False, jobs=8,
          experiment=None, version="v2", f0=True):
    manifest, source_root, output = Path(manifest), Path(source_root), Path(output)
    dataset, index_path = output / "dataset", output / "index.tsv"
    exclusions_path = output / "exclusions.tsv"
    prior = {}
    if index_path.exists():
        with index_path.open(newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"): prior[row["wav_path"]] = row
    with manifest.open(newline="", encoding="utf-8") as f: rows = list(csv.DictReader(f, delimiter="\t"))
    collisions = stem_collisions(rows)
    staged, counts, issues, exclusions = [], {}, [], []
    todo = []
    for row in rows:
        owner, basis = owner_record(row["speaker"], row["path"])
        if row["role"] not in ("train", "holdout"):
            exclusions.append(exclusion_record(
                source_root, row, owner, basis, "dropped",
                row.get("reason") or f"manifest role {row['role']!r}"))
            continue
        exclusion = identity_exclusion_reason(row["path"], row["speaker"])
        if exclusion:
            issues.append(f"{row['speaker']}/{row['path']}: skipped: {exclusion}")
            exclusions.append(exclusion_record(
                source_root, row, owner, basis, exclusion_category(exclusion), exclusion))
            continue
        if owner == UNKNOWN_OWNER:
            detail = "source performer unknown; not inferred from path or filename"
            issues.append(f"{row['speaker']}/{row['path']}: skipped: {detail}")
            exclusions.append(exclusion_record(
                source_root, row, owner, basis, "unknown", detail))
            continue
        todo.append(row)
    def work(row):
        return stage_one(row, source_root, dataset, output, prior, collisions, rate, force)
    if jobs > 1 and len(todo) > 1:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(work, todo))
    else:
        results = [work(row) for row in todo]
    for row, (record, issue) in zip(todo, results):
        if issue:
            issues.append(issue)
            owner, basis = owner_record(row["speaker"], row["path"])
            exclusions.append(exclusion_record(
                source_root, row, owner, basis, exclusion_category(issue), issue))
            continue
        staged.append(record)
        counts.setdefault(record["speaker"], {"train": 0, "holdout": 0})[record["role"]] += 1
    staged.sort(key=lambda r: (r["speaker"], r["path"], r["role"]))
    if experiment is not None:
        staged = bind_artifacts(staged, experiment, version, f0)
    exclusions.sort(key=lambda r: (r["speaker"], r["path"], r["role"], r["category"]))
    kept = {row["wav_path"] for row in staged}
    for role_dir in sorted(dataset.glob("*/*")):
        if role_dir.is_dir():
            for stale in role_dir.glob("*.wav"):
                if stale.relative_to(output).as_posix() not in kept: stale.unlink()
    output.mkdir(parents=True, exist_ok=True)
    write_index(index_path, staged)
    write_exclusions(exclusions_path, exclusions)
    return {"counts": counts, "rows": staged, "issues": issues,
            "exclusions": exclusions, "exclusion_counts": exclusion_counts(exclusions)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", default="mapping/train_manifest.tsv")
    p.add_argument("--source-root", default="input/sound/vo")
    p.add_argument("--output", default="bin/staging/rvc")
    p.add_argument("--sample-rate", type=int, default=DEFAULT_RATE, help="target Hz (default 48000, matching the v2/48k training config)")
    p.add_argument("--jobs", type=int, default=8, help="parallel ffmpeg conversions (default 8)")
    p.add_argument("--force", action="store_true")
    p.add_argument("--experiment", default=None, help="RVC experiment dir; when given, bind feature/F0 artifacts with hashes")
    p.add_argument("--version", choices=sorted(FEATURE_DIRECTORIES), default="v2")
    p.add_argument("--no-f0", action="store_true", help="the pinned experiment has no F0 artifacts")
    args = p.parse_args(argv)
    result = stage(args.manifest, args.source_root, args.output, args.sample_rate, args.force, args.jobs,
                   experiment=args.experiment, version=args.version, f0=not args.no_f0)
    for speaker, roles in sorted(result["counts"].items()): print(f"{speaker}\ttrain={roles['train']}\tholdout={roles['holdout']}\tseconds={sum(float(r['seconds']) for r in result['rows'] if r['speaker']==speaker):.3f}")
    for issue in result["issues"]: print(f"MISMATCH: {issue}", file=sys.stderr)
    print(f"index={Path(args.output) / 'index.tsv'} exclusions={Path(args.output) / 'exclusions.tsv'} "
          f"staged={len(result['rows'])} mismatches={len(result['issues'])} "
          f"excluded={dict(result['exclusion_counts'])}")
    return 1 if result["issues"] else 0


if __name__ == "__main__": raise SystemExit(main())
