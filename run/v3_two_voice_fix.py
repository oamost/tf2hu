"""Segment-wise rendering of the two-voice Mann Brothers clips (owner fix 2026-12-12).

The 28 ``mann_brothers`` lines are dialogues: ``<redmond>``/``<blutarch>`` markers split the
text into segments that must sound like two different men.  The normal pipeline synthesises
the whole line with two references but converts ONE clip with the single ``mann_brothers``
RVC model, which collapses both timbres into one voice - the owner rejected all 28 clips.

This tool renders every segment on its own: one Drama 3 request per segment with the
reference clip of that voice, one RVC/isolator/mastering pass per voice model, and the
mastered segments are concatenated (short crossfade) into the clip the dashboard and the
game pack expect.  Lines without markers (MB-0027/0028, the Zepheniah halves) keep their
single-voice path.  The batch keeps the normal markers, so ``run.v3_chain`` skips it once
``ready.done`` exists.

    python -m run.v3_two_voice_fix            # every two-voice fix batch of the frozen plan
"""

from __future__ import annotations

import argparse
import array
import csv
import json
import re
import wave
from pathlib import Path

from common import paths
from pipeline import two_voice
from pipeline.synthesis_request import Reference, Request, Sampling
from run import v3_chain, v3_rank, v3_steps
from run.tts_batch import output_path, reference_decision, relative_clip, seed_for

MARKER = re.compile(r"<(redmond|blutarch)>")
# Owner decision 2026-11-25 (pipeline/two_voice.py EXTRA_SPEAKERS): no clean Zepheniah reference
# clip exists, his half-lines are read with the row's own voice.  Segment-wise rendering gives
# every request one voice's reference, so the marker is dropped here and the segment's voice
# reads his sentences.  Keeping it broke Request.problems() ("unclosed scoped tag in the
# Hungarian") and failed 60 segments of MB-0027/0028 in the first live run (2026-12-12).
EXTRA_MARKER = re.compile(r"</?(?:" + "|".join(two_voice.EXTRA_SPEAKERS) + r")>")
TTS_CHUNK = 48          # same engine-call size as the normal step
FADE_MS = 100           # crossfade between two segments of one line


def segments(text: str, default_voice: str) -> list[tuple[str, str]]:
    """Split a dialogue on the speaker markers; the ``[tag]`` groups travel with the segment
    that follows them.  Text before the first marker and marker-less lines belong to
    ``default_voice``; empty pieces are dropped."""
    parts = MARKER.split(text or "")
    out: list[tuple[str, str]] = []
    if parts and parts[0].strip():
        out.append((default_voice, parts[0]))
    for i in range(1, len(parts), 2):
        if parts[i + 1].strip():
            out.append((parts[i], parts[i + 1]))
    return out or [(default_voice, text or "")]


def build_subs(row: dict, texts: dict[str, str]) -> list[dict]:
    """One sub-row per (take label, segment): unique id (``<row>-s<n>``), its own voice,
    its own output path.  ``texts`` maps label -> the full (marker) text of that take."""
    parent = Path(row["path"]).parent
    subs = []
    for label, text in texts.items():
        for idx, (voice, piece) in enumerate(segments(text, row.get("speaker") or "mann_brothers")):
            subs.append({"id": f"{row['id']}-{label}-s{idx}", "label": label, "seg": idx,
                         "speaker": voice, "parent": row["id"],
                         "text": EXTRA_MARKER.sub("", piece),
                         "path": f"{parent}/{row['id']}-{label}-s{idx}.mp3"})
    return subs


def concat_wavs(srcs: list[Path], out: Path, fade_ms: int = FADE_MS) -> None:
    """Concatenate mono 16-bit wavs with a linear crossfade at every seam."""
    clips: list[tuple[int, array.array]] = []
    for src in srcs:
        with wave.open(str(src), "rb") as fh:
            if fh.getnchannels() != 1 or fh.getsampwidth() != 2:
                raise ValueError(f"{src}: expected mono 16-bit wav")
            clips.append((fh.getframerate(), array.array("h", fh.readframes(fh.getnframes()))))
    rates = {rate for rate, _ in clips}
    if len(rates) > 1:
        raise ValueError(f"mixed sample rates: {sorted(rates)}")
    rate = clips[0][0]
    fade = int(rate * fade_ms / 1000)
    total = sum(len(buf) for _, buf in clips) - fade * (len(clips) - 1)
    out_buf = array.array("h", bytes(2 * total))
    offset = 0
    for i, (_, buf) in enumerate(clips):
        for j, sample in enumerate(buf):
            weight = 1.0
            if i > 0 and j < fade:
                weight = min(weight, j / fade)
            if i < len(clips) - 1 and j >= len(buf) - fade:
                weight = min(weight, (len(buf) - 1 - j) / fade)
            value = out_buf[offset + j] + int(sample * weight)
            out_buf[offset + j] = max(-32768, min(32767, value))
        offset += len(buf) - fade
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    with wave.open(str(tmp), "wb") as fh:
        fh.setnchannels(1); fh.setsampwidth(2); fh.setframerate(rate)
        fh.writeframes(out_buf.tobytes())
    tmp.replace(out)


def _wd_json(wd: Path, name: str) -> dict:
    f = wd / name
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def _write(wd: Path, name: str, data) -> None:
    tmp = wd / f"{name}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(wd / name)


def clear_verdicts(db: Path | None, ids) -> int:
    """Delete the review verdicts of the given clips.  Owner 2026-12-12: a fix batch
    regenerates its clips - new audio - so an old verdict (the reject of the old take)
    would misdescribe them; the clips go back to "not heard" (grey) in the dashboard.
    Finalized clips keep theirs (the locked view needs the take choice); verdict_log
    keeps the history.  No db file: nothing to do (tests without a review.db)."""
    ids = list(ids)
    if db is None or not db.is_file() or not ids:
        return 0
    import sqlite3
    q = ",".join("?" * len(ids))
    with sqlite3.connect(db, timeout=30) as con:
        cur = con.execute(f"DELETE FROM verdicts WHERE clip_id IN ({q})"
                          " AND clip_id NOT IN (SELECT clip_id FROM finals)", ids)
        con.commit()
        return cur.rowcount


def run_fix_batch(batch, ctx: v3_steps.Ctx, wd: Path, *, stop=lambda: False) -> dict:
    """Render one two-voice fix batch segment-wise; returns the summary (``stopped`` when asked)."""
    if v3_chain.is_ready(batch, ctx.root):
        return {"batch": batch.id, "skipped": "ready"}
    wd.mkdir(parents=True, exist_ok=True)
    rows = [dict(ctx.rows[i]) for i in batch.ids]
    texts_rows = v3_steps._batch_rows(ctx, wd, list(batch.ids))     # text_A .. text_O per line
    texts = {r["id"]: {lab: r[f"text_{lab}"] for lab in v3_steps.LABELS} for r in texts_rows}
    subs = [s for row in rows for s in build_subs(row, texts[row["id"]])]
    voices, reason = two_voice.select(ctx.table, ctx.english, paths.INPUT, reference_decision)
    voice_by_name = {v.name: v for v in voices}

    # ---- TTS: one request per segment with the reference of its own voice
    done, texts_json = _wd_json(wd, "tts.json"), _wd_json(wd, "texts.json")
    for row in rows:
        for lab, text in texts[row["id"]].items():
            texts_json[f"{row['id']}~{lab}"] = text
    plans = []
    for sub in subs:
        key = f"{sub['id']}~{sub['label']}"
        if done.get(key, {}).get("ok") and Path(done[key]["path"]).is_file():
            continue
        target = output_path(sub["speaker"], sub["path"], ctx.root / "raw" / sub["label"])
        texts_json[key] = sub["text"]
        seed = seed_for(key, 0)
        voice = voice_by_name.get(sub["speaker"])
        refs = (Reference(audio_path=voice.audio_path, text=voice.text),) if voice else ()
        if not refs:                                                # single-voice line: its own original clip
            row = next(r for r in rows if r["id"] == sub["parent"])
            used, english_text, why = reference_decision(row, ctx.english, paths.INPUT)
            refs = (Reference(audio_path=str(paths.INPUT / row["path"]), text=english_text),) if used else ()
        request = Request(line_id=key, text=sub["text"], output_path=str(target), language="hu",
                          references=refs, sampling=Sampling(seed=seed))
        # run.v3_tts.synthesize looks the engine result up by plan["row"]["id"], and engine
        # items are keyed by request.line_id: the two must be the same take key, or every
        # take records "no item returned by the engine" although the audio was installed
        # (the 2026-12-12 live failure: 1680 good takes recorded as failed, batch died at 0%).
        plans.append({"row": {"id": key}, "target": target, "used": bool(refs),
                      "reason": "two_voice_fix", "request": request, "ref_rows": [],
                      "line_id": sub["id"], "label": sub["label"]})
    _write(wd, "texts.json", texts_json)
    for i in range(0, len(plans), TTS_CHUNK):
        if stop():
            return {"batch": batch.id, "stopped": True}
        done.update(ctx.tts_mod.synthesize(plans[i:i + TTS_CHUNK], staging_dir=ctx.root / "staging" / batch.id))
        _write(wd, "tts.json", done)
    v3_steps._require(sum(1 for v in done.values() if v.get("ok")) / max(1, len(done)), "audio from Drama 3")

    # ---- gate (the same Whisper/CTC gate as a normal batch)
    v3_steps._gate(ctx, wd)
    gate = _wd_json(wd, "gate.json")
    usable = {k: v for k, v in gate.items() if v.get("verdict") in ("ok", "bad")}

    # ---- RVC + isolator per voice; then concat the segments per line and master the clip
    scored: dict[str, dict] = {}
    for label in v3_steps.LABELS:
        if stop():
            return {"batch": batch.id, "stopped": True}
        by_voice: dict[str, list[dict]] = {}
        for sub in subs:
            if sub["label"] == label and f"{sub['id']}~{label}" in usable:
                by_voice.setdefault(sub["speaker"], []).append(sub)
        for voice_name, group in sorted(by_voice.items()):
            table = wd / f"lines_{label}_{voice_name}.tsv"
            table.write_text("id\tspeaker\tpath\ttts_text\n" + "".join(
                f"{s['id']}\t{s['speaker']}\t{s['path']}\t{s['text']}\n" for s in group), encoding="utf-8")
            steps = [
                [str(ctx.py["rvc"]), "-m", "pipeline.rvc_batch", "--speaker", voice_name,
                 "--lines", str(table), "--tts-root", str(ctx.root / "raw" / label),
                 "--out-root", str(ctx.root / "converted" / label)],
                [str(ctx.py["iso"]), "-m", "pipeline.voice_isolator", "--speaker", voice_name,
                 "--src-root", str(ctx.root / "converted" / label), "--dst-root", str(ctx.root / "final" / label),
                 "--state-root", str(ctx.root / "state" / label)],
            ]
            for cmd in steps:
                if ctx.run_cmd(cmd) != 0:
                    raise RuntimeError(f"two-voice fix: {' '.join(cmd[:4])} failed")
        # concat the isolated segments of every line (crossfade), under the batch speaker
        for row in rows:
            segs = sorted((s for s in subs if s["parent"] == row["id"] and s["label"] == label
                           and f"{s['id']}~{label}" in usable), key=lambda s: s["seg"])
            if not segs:
                continue
            srcs = [ctx.root / "final" / label / s["speaker"] / (relative_clip(s["path"]) + ".wav") for s in segs]
            missing = [p for p in srcs if not p.is_file()]
            if missing:
                raise RuntimeError(f"two-voice fix: isolated segment missing: {missing[0]}")
            concat_wavs(srcs, ctx.root / "final" / label / batch.speaker / (relative_clip(row["path"]) + ".wav"))
        # master the concatenated clips: the parent ids ARE rows of state/lines.tsv (a segment
        # id is not - the segments exist only in this batch and have no English original of
        # their own), so preview_master finds the English reference, tempo-fits and level-
        # matches them, and reuses the existing eq/<speaker>.npy curve.  The old per-voice
        # "preview_master --ids <segment ids>" matched nothing in lines.tsv: "clips: 0", no
        # mastered file, and the batch halted (the 2026-12-12 live failure).
        ids = wd / f"ids_{label}.txt"
        ids.write_text("\n".join(r["id"] for r in rows) + "\n", encoding="utf-8")
        cmd = [str(ctx.py["main"]), "-m", "run.preview_master", "--speaker", batch.speaker,
               "--src", str(ctx.root / "final" / label), "--out", str(ctx.root / "mastered" / label),
               "--no-copy", "--ids", str(ids), "--eq-dir", str(ctx.root / "eq")]
        if ctx.run_cmd(cmd) != 0:
            raise RuntimeError(f"two-voice fix: preview_master failed for label {label}")
        for row in rows:
            segs = sorted((s for s in subs if s["parent"] == row["id"] and s["label"] == label
                           and f"{s['id']}~{label}" in usable), key=lambda s: s["seg"])
            if not segs:
                continue
            mastered = ctx.root / "mastered" / label / batch.speaker / (relative_clip(row["path"]) + ".wav")
            if not mastered.is_file():
                raise RuntimeError(f"two-voice fix: mastered clip missing: {mastered}")
            vs = [gate[f"{s['id']}~{label}"] for s in segs]
            scored[f"{row['id']}~{label}"] = {
                "verdict": "ok" if all(v.get("verdict") == "ok" for v in vs) else "bad",
                "hyp": " ".join(v.get("hyp", "") for v in vs),
                "wer": max(v["wer"] for v in vs),
                "duration_s": sum(v.get("duration_s", 0.0) for v in vs)}

    # ---- entries + dashboard merge + markers
    entries = {}
    for row in rows:
        mine = {k: v for k, v in scored.items() if k.split("~", 1)[0] == row["id"]}
        if not mine:
            continue
        rel = relative_clip(row["path"]) + ".wav"
        wavs = {lab: str(ctx.root / "mastered" / lab / batch.speaker / rel)
                for lab in v3_steps.LABELS if f"{row['id']}~{lab}" in scored}
        entries[row["id"]] = v3_rank.candidate_entry(row["id"], batch.speaker, mine,
                                                     float(row.get("original_duration_sec") or 0.0),
                                                     wavs, {lab: texts[row["id"]][lab] for lab in wavs})
    _write(wd, "entries.json", entries)
    v3_steps._require(sum(1 for e in entries.values() for t in e["takes"]
                          if Path(t["wav"]).is_file()) / max(1, sum(len(e["takes"]) for e in entries.values())),
                      "a mastered file")
    v3_steps.step_ready(ctx)(batch, wd)
    # the regenerated clips are new audio: the old verdicts would misdescribe them
    n = clear_verdicts(ctx.review_db, [r["id"] for r in rows])
    print(f"{batch.id}: verdicts cleared: {n}")
    for name in ("tts", "gate", "rvc", "iso", "master", "measure", "ready"):
        (wd / f"{name}.done").write_text("")
    return {"batch": batch.id, "lines": len(entries)}


def pending_batches(plan: list) -> list:
    """The two-voice fix batches of the frozen plan that are not finished yet."""
    return [b for b in plan if b.id.startswith("fix-mann_brothers") and not v3_chain.is_ready(b, paths.DATA / "v3")]


def main(argv=None) -> int:
    from run import v3_fixplan, v3_main
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", action="append", default=None, help="batch id (repeatable); default: every pending one")
    args = parser.parse_args(argv)
    mk = paths.STATE / "v3"
    ctx, _rows = v3_main._ctx(paths.DATA / "v3", paths.STATE / "review" / "candidates.json")
    plan = v3_fixplan.load(mk / "plan.json")
    wanted = args.batch or [b.id for b in pending_batches(plan)]
    for batch in plan:
        if batch.id not in wanted:
            continue
        wd = v3_chain.batch_dir(batch, ctx.root)
        print(batch.id, run_fix_batch(batch, ctx, wd, stop=lambda: False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
