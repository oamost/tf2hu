"""Stage manifest audio for RVC training (48 kHz mono s16, pinned RVC v2/48k)."""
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

from mapping.train_manifest import identity_exclusion_reason
from mapping.context import split_annotation

DEFAULT_RATE = 48000


def sanitize(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value.replace("/", "_").replace("\\", "_")).strip("._") or "clip"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""): h.update(block)
    return h.hexdigest()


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
    return {"speaker": speaker, "path": rel, "role": role, "wav_path": key,
            "bytes": str(dest.stat().st_size), "sha256": sha256(dest),
            "seconds": row["seconds"], "source_sha256": source_hash,
            "sample_rate": str(rate)}, None


def stage(manifest, source_root, output, rate=DEFAULT_RATE, force=False, jobs=8):
    manifest, source_root, output = Path(manifest), Path(source_root), Path(output)
    dataset, index_path = output / "dataset", output / "index.tsv"
    prior = {}
    if index_path.exists():
        with index_path.open(newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"): prior[row["wav_path"]] = row
    with manifest.open(newline="", encoding="utf-8") as f: rows = list(csv.DictReader(f, delimiter="\t"))
    collisions = stem_collisions(rows)
    staged, counts, issues = [], {}, []
    todo = []
    for row in rows:
        if row["role"] not in ("train", "holdout"):
            continue
        exclusion = identity_exclusion_reason(row["path"], row["speaker"])
        if exclusion:
            issues.append(f"{row['speaker']}/{row['path']}: skipped: {exclusion}")
        else:
            todo.append(row)
    def work(row):
        return stage_one(row, source_root, dataset, output, prior, collisions, rate, force)
    if jobs > 1 and len(todo) > 1:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(work, todo))
    else:
        results = [work(row) for row in todo]
    for record, issue in results:
        if issue: issues.append(issue); continue
        staged.append(record)
        counts.setdefault(record["speaker"], {"train": 0, "holdout": 0})[record["role"]] += 1
    staged.sort(key=lambda r: (r["speaker"], r["path"], r["role"]))
    kept = {row["wav_path"] for row in staged}
    for role_dir in sorted(dataset.glob("*/*")):
        if role_dir.is_dir():
            for stale in role_dir.glob("*.wav"):
                if stale.relative_to(output).as_posix() not in kept: stale.unlink()
    fields = ["speaker", "path", "role", "wav_path", "bytes", "sha256", "seconds", "source_sha256", "sample_rate"]
    output.mkdir(parents=True, exist_ok=True)
    with index_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, delimiter="\t", lineterminator="\n"); w.writeheader(); w.writerows(staged)
    return {"counts": counts, "rows": staged, "issues": issues}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", default="mapping/train_manifest.tsv")
    p.add_argument("--source-root", default="input/sound/vo")
    p.add_argument("--output", default="bin/staging/rvc")
    p.add_argument("--sample-rate", type=int, default=DEFAULT_RATE, help="target Hz (default 48000, matching the v2/48k training config)")
    p.add_argument("--jobs", type=int, default=8, help="parallel ffmpeg conversions (default 8)")
    p.add_argument("--force", action="store_true")
    args = p.parse_args(argv)
    result = stage(args.manifest, args.source_root, args.output, args.sample_rate, args.force, args.jobs)
    for speaker, roles in sorted(result["counts"].items()): print(f"{speaker}\ttrain={roles['train']}\tholdout={roles['holdout']}\tseconds={sum(float(r['seconds']) for r in result['rows'] if r['speaker']==speaker):.3f}")
    for issue in result["issues"]: print(f"MISMATCH: {issue}", file=sys.stderr)
    print(f"index={Path(args.output) / 'index.tsv'} staged={len(result['rows'])} mismatches={len(result['issues'])}")
    return 1 if result["issues"] else 0


if __name__ == "__main__": raise SystemExit(main())
