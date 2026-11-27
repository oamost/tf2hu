"""Apply the owner's dashboard review (state/review/review.db) to the pipeline, per speaker.

    python -m run.apply_review plan     --speaker heavy      # classify the rejected clips by their comments -> fixes (planned)
    python -m run.apply_review keep     --speaker heavy      # "maradjon az angol": rule=copy (mapping/keep_original.tsv + state/lines.tsv)
    python -m run.apply_review f5       --speaker heavy      # F5 candidates (alt_tts_env python)
    python -m run.apply_review drama3   --speaker heavy      # Drama 3 candidates with fresh seeds / varied tags (venv python)
    python -m run.apply_review select   --speaker heavy      # Whisper + low-band scoring, install the best candidate (rvc_env python)
    python -m run.apply_review rvc      --speaker heavy      # RVC re-conversion of the replaced clips (venv python)
    python -m run.apply_review record   --speaker heavy      # write the applied fixes to the database (the dashboard shows them)
    bash run/apply_review.sh heavy                           # all of it, in order, with the right interpreters

Comment classes (Hungarian, case-insensitive):  "maradjon az (eredeti) angol" -> keep_original;  "drama 3" -> drama3 (never F5);
"f5" -> f5;  tag / emotion / shouting complaints -> drama3_tags (varied tags);  everything else that asks for a new take -> drama3.
Accepted clips are never touched.  The owner's rejection is final for the old take: the verifier must not swap it back, so the
new take is installed by this module and the old one is kept under ``<tts dir>/_takes/review/``.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import wave
from pathlib import Path

from common import paths
from run.tts_batch import output_path, read_rows, relative_clip, row_key

DB = paths.STATE / "review" / "review.db"
WORK = paths.STATE / "review" / "fix_work"
KEEP_FILE = paths.ROOT / "mapping" / "keep_original.tsv"
D3_ATTEMPTS = (61, 62, 63)
F5_SEEDS = (41, 42, 43, 44)
LONG_RATIO = 1.35
LOW_CAP, LOW_SUSPECT = 0.20, 0.69   # energy share below 300 Hz: accepted takes median 0.09, p90 0.34, p99 0.69; thin takes ~0.02. Credit up to 0.20; above p99 = rumble or distortion


# --------------------------------------------------------------------------- database
def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB, timeout=30)
    con.execute("""CREATE TABLE IF NOT EXISTS fixes(
        clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, action TEXT NOT NULL, original_comment TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, applied_at TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS fix_log(clip_id TEXT NOT NULL, applied_at TEXT NOT NULL, action TEXT NOT NULL DEFAULT '',
        original_comment TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '', PRIMARY KEY(clip_id, applied_at))""")
    cols = {r[1] for r in con.execute("PRAGMA table_info(fix_log)")}
    for name in ("action", "original_comment", "detail"):
        if name not in cols:
            con.execute(f"ALTER TABLE fix_log ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
    con.execute("""INSERT OR IGNORE INTO fix_log(clip_id, applied_at, action, original_comment, detail)
                   SELECT clip_id, applied_at, action, original_comment, detail FROM fixes""")
    con.execute("""CREATE TABLE IF NOT EXISTS finals(
        clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, finalized_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')""")
    return con


def now() -> str:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return stamp[:-2] + ":" + stamp[-2:]   # +01:00 (the dashboard parses both, the colon form is portable)


def classify(comment: str) -> str:
    low = comment.lower()
    if re.search(r"angol", low) and re.search(r"maradjon|marad\b", low) and "angolul" not in low:
        return "keep_original"
    if "drama" in low:
        return "drama3"
    if "f5" in low:
        return "f5"
    if re.search(r"\btag|érzelem|kiabál", low):
        return "drama3_tags"
    return "drama3"


def rejected(speaker: str) -> list[tuple[str, str]]:
    """(clip id, comment) of the clips the owner rejected and that are not finalized."""
    con = connect()
    rows = con.execute("""SELECT clip_id, comment FROM verdicts WHERE speaker=? AND verdict='reject'
                          AND clip_id NOT IN (SELECT clip_id FROM finals) ORDER BY clip_id""", (speaker,)).fetchall()
    con.close()
    return rows


def lines_of(speaker: str) -> dict[str, dict]:
    """The lines table rows of a speaker by dashboard id (empty ids -> NS-<sha1>)."""
    return {row_key(r): r for r in read_rows(paths.STATE / "lines.tsv") if r["speaker"] == speaker and row_key(r)}


def planned(speaker: str) -> dict[str, list[tuple[str, str]]]:
    by: dict[str, list[tuple[str, str]]] = {}
    for clip_id, comment in rejected(speaker):
        by.setdefault(classify(comment), []).append((clip_id, comment))
    return by


def write_fix(con: sqlite3.Connection, clip_id: str, speaker: str, action: str, comment: str, detail: str, status: str = "applied") -> None:
    stamp = now()
    con.execute("INSERT OR REPLACE INTO fix_log(clip_id, applied_at, action, original_comment, detail) VALUES(?,?,?,?,?)",
                (clip_id, stamp, action, comment, detail))   # fix history + the epoch boundary of the listening counter
    con.execute("""INSERT INTO fixes(clip_id, speaker, action, original_comment, detail, status, applied_at) VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(clip_id) DO UPDATE SET action=?, original_comment=?, detail=?, status=?, applied_at=?""",
                (clip_id, speaker, action, comment, detail, status, stamp, action, comment, detail, status, stamp))


# --------------------------------------------------------------------------- steps
def step_plan(speaker: str) -> None:
    by = planned(speaker)
    for action, items in sorted(by.items()):
        print(f"{action:14s} {len(items)}")
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / f"{speaker}.plan.json").write_text(json.dumps({a: i for a, i in by.items()}, ensure_ascii=False, indent=1), encoding="utf-8")


def step_keep(speaker: str) -> None:
    by, lines = planned(speaker), lines_of(speaker)
    items = by.get("keep_original", [])
    if not items:
        print("keep_original: nothing")
        return
    existing = {r["path"] for r in read_rows(KEEP_FILE)} if KEEP_FILE.is_file() else set()
    new_rows = []
    for clip_id, comment in items:
        row = lines.get(clip_id)
        if row is None:
            print(f"keep_original: {clip_id} not in lines.tsv")
            continue
        if row["path"] not in existing:
            new_rows.append((row["path"], speaker, row["id"], "owner review: the English original stays"))
    if new_rows:
        header_needed = not KEEP_FILE.is_file()
        with KEEP_FILE.open("a", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            if header_needed:
                w.writerow(("path", "speaker", "id", "note"))
            w.writerows(new_rows)
    keep_paths = {lines[i]["path"] for i, _ in items if i in lines}
    # patch the current lines table (mapping/lines.py applies the same override when it is regenerated)
    table = paths.STATE / "lines.tsv"
    with table.open(encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t"); header = next(reader); rows = list(reader)
    ip, ir = header.index("path"), header.index("rule")
    changed = 0
    for r in rows:
        if r[ip] in keep_paths and r[ir] != "copy":
            r[ir] = "copy"; changed += 1
    tmp = table.with_suffix(".tsv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(header) + "\n")
        for r in rows:
            fh.write("\t".join(r) + "\n")
    os.replace(tmp, table)
    con = connect()
    for clip_id, comment in items:
        if clip_id in lines:
            write_fix(con, clip_id, speaker, "keep_original", comment,
                      "Az angol eredeti marad: rule=copy (mapping/keep_original.tsv), a csomagba bájtazonosan kerül; az RVC és a mastering kihagyja.")
    con.commit(); con.close()
    print(f"keep_original: {len(items)} clips, lines.tsv rows changed: {changed}, new override rows: {len(new_rows)}")


def tag_variants(row: dict, comment: str, k: int) -> str:
    """The tts_text of candidate ``k`` for a clip with a tag / emotion complaint."""
    text = (row.get("tts_text") or "").strip()
    tags = re.findall(r"\[[^\]]+\]", text)
    body = re.sub(r"^(\s*\[[^\]]+\])+\s*", "", text)
    low = comment.lower()
    if "kiabál" in low or "elég érzelem" in low:
        options = [f"[angry][shouting] {body.upper()}", f"[shouting][angry] {body.rstrip('!.')}!!", "[excited][shouting] " + body]
    elif "több érzelem" in low:
        options = ["[delighted][excited] " + body, "[excited] " + body, "[delighted][shouting] " + body]
    else:   # tag variation asked ("tagek variálása"): other direction tags around the same words
        options = ["[shouting] " + body, "[angry][shouting] " + body, "[determined][shouting] " + body]
    return options[k % len(options)]


def work_ids(speaker: str, actions: tuple[str, ...]) -> list[tuple[str, str, str]]:
    by = planned(speaker)
    return [(i, c, a) for a in actions for i, c in by.get(a, [])]


def step_drama3(speaker: str) -> None:
    items = work_ids(speaker, ("drama3", "drama3_tags"))
    lines = lines_of(speaker)
    items = [(i, c, a) for i, c, a in items if i in lines and lines[i]["rule"] == "tts"]
    print(f"drama3 candidates: {len(items)} clips x {len(D3_ATTEMPTS)} attempts")
    WORK.mkdir(parents=True, exist_ok=True)
    ids_file = WORK / f"{speaker}.d3_ids.txt"
    ids_file.write_text("".join(f"{i}\n" for i, _, _ in items), encoding="utf-8")
    py = sys.executable
    for k, attempt in enumerate(D3_ATTEMPTS):
        tmp = WORK / f"{speaker}.d3_lines_{attempt}.tsv"
        all_rows = read_rows(paths.STATE / "lines.tsv")
        variants = {i: c for i, c, a in items if a == "drama3_tags"}
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            fh.write("\t".join(all_rows[0].keys()) + "\n")
            for r in all_rows:
                if r["speaker"] == speaker and row_key(r) in variants:
                    r = dict(r, tts_text=tag_variants(r, variants[row_key(r)], k))
                fh.write("\t".join(r.values()) + "\n")
        done_marker = WORK / f"{speaker}.d3_done_{attempt}"
        if done_marker.exists():
            print(f"attempt {attempt}: already done"); continue
        # the table carries the row ids; tts_batch matches --only-ids against the row id column (NS ids have none: those are never retaken)
        cmd = [py, "-m", "run.tts_batch", "--speaker", speaker, "--lines", str(tmp), "--only-ids", str(ids_file), "--attempt", str(attempt),
               "--batch-size", "48", "--threads", "8", "--cpu-expert-layers", "10"]
        print("run:", " ".join(cmd[2:]), flush=True)
        rc = subprocess.run(cmd, check=False).returncode
        print(f"attempt {attempt}: rc={rc}")
        for i, _, _ in items:
            wav = output_path(speaker, lines[i]["path"])
            if wav.is_file():
                dest = WORK / "cands" / i
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copy2(wav, dest / f"d3_a{attempt}.wav")
        done_marker.write_text(now())
    # whatever the last run left as the final file is just one more candidate: put the ORIGINAL (rejected) take back for now
    subprocess.run([py, "-m", "run.restore_missing", "--speaker", speaker], check=False)


def step_f5(speaker: str) -> None:
    from run import fallback_run as fr
    items = [(i, c) for i, c, _ in work_ids(speaker, ("f5",))]
    lines = lines_of(speaker)
    state, root = paths.STATE, paths.TTS
    rows = read_rows(state / "lines.tsv")
    reference = fr.reference_for_speaker(speaker, state_root=state, tts_root=root, mode="native", lines=rows, duration=fr.duration_of)
    if reference is None:
        raise SystemExit("no native reference for F5")
    synth = fr._default_synth(None)
    print(f"f5 candidates: {len(items)} clips x {len(F5_SEEDS)} seeds, reference {reference.id}")
    for i, _ in items:
        row = lines.get(i)
        if row is None or row["rule"] != "tts":
            continue
        dest = WORK / "cands" / i
        dest.mkdir(parents=True, exist_ok=True)
        orig = float(row.get("original_duration_sec") or 0) or None
        for seed in F5_SEEDS:
            out = dest / f"f5_s{seed}.wav"
            if out.is_file():
                continue
            synth(text=row.get("tts_text") or row.get("hungarian"), out_wav=out, reference=reference.path,
                  reference_text=reference.text, seed=seed, target_seconds=orig)
        print(f"  {i}: {len(list(dest.glob('f5_s*.wav')))} f5 candidates", flush=True)


# --------------------------------------------------------------------------- scoring + install
def wav_stats(path: Path) -> tuple[float, float]:
    """(seconds, share of the spectral energy below 300 Hz): a thin, head-voice take has almost none of it."""
    import numpy as np
    with wave.open(str(path), "rb") as fh:
        n, rate, width, ch = fh.getnframes(), fh.getframerate(), fh.getsampwidth(), fh.getnchannels()
        data = np.frombuffer(fh.readframes(n), dtype=np.int16 if width == 2 else np.int32).astype(np.float64)
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    seconds = len(data) / rate
    frame, hop = 1024, 512
    if len(data) < frame:
        return seconds, 0.0
    win = np.hanning(frame)
    spec = np.abs(np.array([np.fft.rfft(data[i:i + frame] * win) for i in range(0, len(data) - frame, hop)])) ** 2
    freq = np.fft.rfftfreq(frame, 1 / rate)
    return seconds, float(spec[:, freq < 300].sum() / (spec.sum() + 1e-9))


def step_select(speaker: str) -> None:
    from run import tts_verify as verify
    lines = lines_of(speaker)
    plan = {i: (c, a) for i, c, a in work_ids(speaker, ("drama3", "drama3_tags", "f5"))}
    engine = verify.whisper_transcriber()
    results: dict[str, dict] = {}
    for clip_id, (comment, action) in plan.items():
        cdir = WORK / "cands" / clip_id
        cands = sorted(cdir.glob("*.wav")) if cdir.is_dir() else []
        if not cands or clip_id not in lines:
            continue
        row = lines[clip_id]
        orig = float(row.get("original_duration_sec") or 0) or None
        hyps = engine([str(p) for p in cands])
        scored = []
        for path, hyp in zip(cands, hyps):
            ev = verify.evaluate(row["hungarian"], hyp)
            seconds, low = wav_stats(path)
            ratio = (seconds / orig) if orig else 1.0
            scored.append({"file": path.name, "wer": ev["wer"], "metric": ev.get("metric"), "verdict": ev["verdict"], "hyp": ev["hyp_text"], "ref": ev["ref_text"],
                           "low": round(low, 4), "seconds": round(seconds, 3), "ratio": round(ratio, 3)})
        thin = "vékony" in comment.lower()
        def key(s):
            base = (0 if s["verdict"] == "ok" else 1, 1 if s["low"] > LOW_SUSPECT else 0, 1 if s["ratio"] > LONG_RATIO else 0)
            low = min(s["low"], LOW_CAP)   # a deeper voice is better only up to the natural range
            return base + ((-low, s["wer"]) if thin else (s["wer"], -low))
        scored.sort(key=key)
        results[clip_id] = {"best": scored[0], "all": scored, "thin": thin, "action": action, "comment": comment}
        print(f"{clip_id} {action:12s} best={scored[0]['file']} verdict={scored[0]['verdict']} wer={scored[0]['wer']:.2f} low={scored[0]['low']:.3f} ({len(scored)} cands)", flush=True)
    (WORK / f"{speaker}.select.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    # install: the rejected take goes to _takes/review/, the chosen candidate becomes the final file
    state_rows: dict[str, list[tuple]] = {"verify": [], "fallback": []}
    for clip_id, res in results.items():
        row = lines[clip_id]
        final = output_path(speaker, row["path"])
        keep_dir = final.parent / "_takes" / "review"
        keep_dir.mkdir(parents=True, exist_ok=True)
        old_marker = keep_dir / f"{final.stem}.rejected.wav"
        if final.is_file() and not old_marker.exists():
            shutil.copy2(final, old_marker)
        src = WORK / "cands" / clip_id / res["best"]["file"]
        tmp = final.with_name(final.name + ".review.tmp")
        shutil.copy2(src, tmp)
        os.replace(tmp, final)
        b = res["best"]
        attempt = 70 + (int(re.search(r"(\d+)\.wav$", b["file"]).group(1)) if re.search(r"\d+\.wav$", b["file"]) else 0)
        state_rows["verify"].append((clip_id, str(final), b["ref"], b["hyp"], f"{b['wer']:.4f}", b.get("metric") or "wer", b["verdict"], attempt, "", 0))
        if b["file"].startswith("f5"):
            state_rows["fallback"].append((clip_id, "f5", attempt, "native_imre", f"{b['seconds']:.3f}", f"{float(row.get('original_duration_sec') or 0):.3f}"))
    for table, key in (("tts_verify", "verify"), ("fallback_run", "fallback")):
        if not state_rows[key]:
            continue
        path = paths.STATE / table / f"{speaker}.tsv"
        with path.open("a", encoding="utf-8", newline="") as fh:
            for r in state_rows[key]:
                fh.write("\t".join(str(x) for x in r) + "\n")
    print(f"installed {len(results)} takes")


def step_rvc(speaker: str) -> None:
    ids = [i for i, _, _ in work_ids(speaker, ("drama3", "drama3_tags", "f5"))]
    lines = lines_of(speaker)
    rows = read_rows(paths.STATE / "lines.tsv")
    tmp = WORK / f"{speaker}.rvc_lines.tsv"
    wanted = set(ids)
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(rows[0].keys()) + "\n")
        for r in rows:
            if r["speaker"] == speaker and row_key(r) in wanted:
                fh.write("\t".join(r.values()) + "\n")
    cmd = [sys.executable, "-m", "pipeline.rvc_batch", "--speaker", speaker, "--lines", str(tmp)]
    print("run:", " ".join(cmd[2:]), flush=True)
    rc = subprocess.run(cmd, check=False).returncode
    print(f"rvc_batch rc={rc}")
    if rc != 0:
        raise SystemExit(rc)


def step_record(speaker: str) -> None:
    sel_path = WORK / f"{speaker}.select.json"
    sel = json.loads(sel_path.read_text(encoding="utf-8")) if sel_path.is_file() else {}
    lines = lines_of(speaker)
    con = connect()
    n = 0
    for clip_id, res in sel.items():
        b, row = res["best"], lines.get(clip_id, {})
        rel = relative_clip(row["path"]) if row else ""
        low_rvc = None
        conv = paths.CONVERTED / speaker / (rel + ".wav")
        if conv.is_file():
            low_rvc = wav_stats(conv)[1]
        engine = "F5-TTS fallback (anyanyelvi referencia)" if b["file"].startswith("f5") else "Drama 3"
        what = {"drama3": "új Drama 3 take friss seeddel", "drama3_tags": "új Drama 3 take más tagekkel / hangsúllyal", "f5": "F5-TTS fallback"}[res["action"]]
        detail = (f"{what}: {len(res['all'])} jelölt közül a legjobb ({b['file']}), motor: {engine}. Whisper: {b['verdict']} (WER {b['wer']:.2f}); "
                  f"alsó-sáv arány {b['low']:.3f}" + (f", az RVC után {low_rvc:.3f}" if low_rvc is not None else "") +
                  f"; hossz {b['seconds']:.2f} s (eredeti ×{b['ratio']:.2f}). A régi, elutasított take: _takes/review/. Az RVC újrakonvertálva.")
        write_fix(con, clip_id, speaker, res["action"], res["comment"], detail)
        n += 1
    con.commit(); con.close()
    print(f"recorded {n} fixes")


def deliverable_files(speaker: str, row: dict, kept: bool) -> dict[str, Path]:
    """The files that make up the clip as delivered: the English original (kept), or the Hungarian take and its RVC conversion."""
    rel = relative_clip(row["path"])
    if kept:
        return {"original": paths.INPUT / row["path"]}
    files = {"tts": output_path(speaker, row["path"]), "rvc": paths.CONVERTED / speaker / (rel + ".wav")}
    return {k: v for k, v in files.items() if v.is_file()}


def sha256_of(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def step_finalize(speaker: str) -> None:
    """Finalize the accepted clips and the applied keep-original fixes: locked in the dashboard, content hashes recorded.

    Run by the LLM after a review wave, on the owner's report - the owner cannot finalize from the dashboard."""
    con = connect()
    lines = lines_of(speaker)
    done = {r[0] for r in con.execute("SELECT clip_id FROM finals")}
    todo: list[tuple[str, str]] = [(i, "accepted") for (i,) in con.execute(
        "SELECT clip_id FROM verdicts WHERE speaker=? AND verdict='accept'", (speaker,))]
    todo += [(i, "keep_original") for (i,) in con.execute(
        """SELECT f.clip_id FROM fixes f LEFT JOIN verdicts v ON v.clip_id=f.clip_id
           WHERE f.speaker=? AND f.action='keep_original' AND f.status='applied' AND (v.updated_at IS NULL OR v.updated_at<=f.applied_at)""", (speaker,))]
    n = 0
    for clip_id, source in todo:
        if clip_id in done or clip_id not in lines:
            continue
        files = {k: sha256_of(p) for k, p in deliverable_files(speaker, lines[clip_id], source == "keep_original").items()}
        con.execute("INSERT INTO finals(clip_id, speaker, finalized_at, source, files) VALUES(?,?,?,?,?)",
                    (clip_id, speaker, now(), source, json.dumps(files)))
        done.add(clip_id); n += 1
    con.commit(); con.close()
    print(f"finalized {n} clips of {speaker}")


def step_unfinalize(speaker: str) -> None:
    """Unlock clips again (explicit owner request only): UNFINALIZE_IDS=ID,ID,..."""
    ids = [i for i in os.environ.get("UNFINALIZE_IDS", "").split(",") if i]
    if not ids:
        raise SystemExit("set UNFINALIZE_IDS=ID1,ID2 (only on the owner's explicit request)")
    con = connect()
    con.executemany("DELETE FROM finals WHERE clip_id=? AND speaker=?", [(i, speaker) for i in ids])
    con.commit(); con.close()
    print(f"unfinalized {len(ids)} clips")


def step_finals_check(speaker: str) -> None:
    """Verify that the delivered files of every finalized clip are still byte-identical to what was finalized."""
    con = connect()
    lines = lines_of(speaker)
    bad = 0
    for clip_id, source, files in con.execute("SELECT clip_id, source, files FROM finals WHERE speaker=?", (speaker,)).fetchall():
        row = lines.get(clip_id)
        if row is None:
            continue
        now_files = deliverable_files(speaker, row, source == "keep_original")
        for name, digest in json.loads(files).items():
            if name not in now_files or sha256_of(now_files[name]) != digest:
                print(f"CHANGED {clip_id} {name}"); bad += 1
    con.close()
    print(f"finals check {speaker}: {bad} changed files")
    if bad:
        raise SystemExit(1)


STEPS = {"finalize": step_finalize, "unfinalize": step_unfinalize, "finals-check": step_finals_check, "plan": step_plan, "keep": step_keep, "drama3": step_drama3, "f5": step_f5, "select": step_select, "rvc": step_rvc, "record": step_record}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=sorted(STEPS))
    parser.add_argument("--speaker", required=True)
    args = parser.parse_args(argv)
    STEPS[args.step](args.speaker)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
