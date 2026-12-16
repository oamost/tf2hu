"""Segment-wise render of two-voice Mann Brothers rows in a repair round.

A mann_brothers row whose take texts carry ``<redmond>`` / ``<blutarch>`` is rendered as in
run.v3_two_voice_fix: one Drama 3 request per segment with that voice's reference, RVC with
that voice's model (redmond / blutarch), the voice isolator, and the segments concatenated
(crossfade) into the parent clip the normal master/measure/ready steps expect.

State files in the batch workdir (resumable via the chain's markers):
  tts.json       sub keys ``<id>-<label>-s<n>~<label>``
  texts.json     sub keys + parent keys ``<id>~<label>`` (fixed full text)
  gate.json      folded parent take entries (ok/bad/missing/dup)
  seg_gate.json  the per-segment gate entries (rvc/iso read this)
"""

from __future__ import annotations

import re
from pathlib import Path

from common import paths
from pipeline import two_voice
from pipeline.synthesis_request import Reference, Request, Sampling
from run import repair_dupcheck, repair_plan, v3_steps
from run import v3_two_voice_fix as tvf
from run.tts_batch import output_path, reference_decision, relative_clip, seed_for

MARKER = re.compile(r"<(redmond|blutarch)>")
TAG_BEFORE_MARKER = re.compile(r'((?:\[[^\]]*\]\s*)+)<(redmond|blutarch)>\s*')
TTS_CHUNK = tvf.TTS_CHUNK


def fix_tags(text: str) -> str:
    """Move the tag groups of ``[tags] <marker> sentence`` after the marker: ``<marker> [tags] sentence``."""
    return TAG_BEFORE_MARKER.sub(lambda m: f"<{m.group(2)}> {m.group(1).strip()} ", text or "")


def is_two_voice(ctx: v3_steps.Ctx, batch) -> bool:
    """True when any take text of the batch rows carries a redmond/blutarch marker."""
    for line_id in batch.ids:
        row = ctx.rows.get(line_id) or {}
        for label in repair_plan.LABELS:
            if MARKER.search(row.get(f"text_{label}") or ""):
                return True
    return False


def _plan(ctx: v3_steps.Ctx, batch) -> tuple[list[dict], list[str], list[dict]]:
    """(rows, take labels present in the batch, sub-rows for every take segment)."""
    rows = [dict(ctx.rows[i]) for i in batch.ids]
    labels = [lab for lab in repair_plan.LABELS
              if any((r.get(f"text_{lab}") or "").strip() for r in rows)]
    subs: list[dict] = []
    for row in rows:
        texts = {}
        for lab in labels:
            raw = row.get(f"text_{lab}") or ""
            if raw.strip():
                texts[lab] = fix_tags(raw)
        if texts:
            subs.extend(tvf.build_subs(row, texts))
    return rows, labels, subs


def _voices(ctx: v3_steps.Ctx) -> dict:
    voices, _reason = two_voice.select(ctx.table, ctx.english, paths.INPUT, reference_decision)
    return {v.name: v for v in voices}


def _usable_seg(wd: Path) -> dict:
    seg = v3_steps._wd_json(wd, "seg_gate.json")
    return {k: v for k, v in seg.items() if v.get("verdict") in ("ok", "bad")}


def step_tts(ctx: v3_steps.Ctx):
    def run(batch, wd: Path) -> None:
        wd.mkdir(parents=True, exist_ok=True)
        rows, labels, subs = _plan(ctx, batch)
        voice_by_name = _voices(ctx)
        done = v3_steps._wd_json(wd, "tts.json")
        texts_json = v3_steps._wd_json(wd, "texts.json")
        for row in rows:
            for lab in labels:
                raw = row.get(f"text_{lab}") or ""
                if raw.strip():
                    texts_json[f"{row['id']}~{lab}"] = fix_tags(raw)
        for sub in subs:
            texts_json[f"{sub['id']}~{sub['label']}"] = sub["text"]
        v3_steps._write(wd, "texts.json", texts_json)
        plans = []
        for sub in subs:
            key = f"{sub['id']}~{sub['label']}"
            if done.get(key, {}).get("ok") and Path(done[key]["path"]).is_file():
                continue
            target = output_path(sub["speaker"], sub["path"], ctx.root / "raw" / sub["label"])
            seed = seed_for(key, 0)
            voice = voice_by_name.get(sub["speaker"])
            refs = (Reference(audio_path=voice.audio_path, text=voice.text),) if voice else ()
            if not refs:                                  # voice-less segment (marker-less row): its own original clip
                row = next(r for r in rows if r["id"] == sub["parent"])
                used, english_text, _why = reference_decision(row, ctx.english, paths.INPUT)
                refs = (Reference(audio_path=str(paths.INPUT / row["path"]), text=english_text),) if used else ()
            request = Request(line_id=key, text=sub["text"], output_path=str(target), language="hu",
                              references=refs, sampling=Sampling(seed=seed))
            # the engine items are keyed by request.line_id and looked up by plan["row"]["id"]:
            # both must be the take key (see the 2026-12-12 live failure in v3_two_voice_fix)
            plans.append({"row": {"id": key}, "target": target, "used": bool(refs),
                          "reason": "repair_two_voice", "request": request, "ref_rows": [],
                          "line_id": sub["id"], "label": sub["label"]})
        for i in range(0, len(plans), TTS_CHUNK):
            done.update(ctx.tts_mod.synthesize(plans[i:i + TTS_CHUNK],
                                               staging_dir=ctx.root / "staging" / batch.id))
            v3_steps._write(wd, "tts.json", done)
        v3_steps._require(sum(1 for v in done.values() if v.get("ok")) / max(1, len(done)),
                          "audio from Drama 3")
    return run


def step_gate(ctx: v3_steps.Ctx):
    def run(batch, wd: Path) -> None:
        wd.mkdir(parents=True, exist_ok=True)
        v3_steps._gate(ctx, wd)
        rows, labels, subs = _plan(ctx, batch)
        scored = v3_steps._wd_json(wd, "gate.json")
        texts = v3_steps._wd_json(wd, "texts.json")
        missing = {"verdict": "missing", "hyp": "", "wer": 1.0, "duration_s": 0.0}
        seg = {f"{s['id']}~{s['label']}": scored.get(f"{s['id']}~{s['label']}", dict(missing))
               for s in subs}
        folded = {}
        for row in rows:
            for lab in labels:
                segs = sorted((s for s in subs if s["parent"] == row["id"] and s["label"] == lab),
                              key=lambda s: s["seg"])
                if not segs:
                    continue
                key = f"{row['id']}~{lab}"
                vs = [seg[f"{s['id']}~{lab}"] for s in segs]
                verdicts = [v.get("verdict") for v in vs]
                if any(vd == "missing" or vd not in ("ok", "bad") for vd in verdicts):
                    verdict = "missing"
                elif all(vd == "ok" for vd in verdicts):
                    verdict = "ok"
                else:
                    verdict = "bad"
                hyp = " ".join(v.get("hyp", "") for v in vs)
                entry = {"verdict": verdict, "hyp": hyp,
                         "wer": max(float(v.get("wer", 1.0)) for v in vs),
                         "duration_s": sum(float(v.get("duration_s", 0.0) or 0.0) for v in vs)}
                if verdict in ("ok", "bad"):
                    try:
                        original = float(ctx.rows[row["id"]].get("original_duration_sec") or 0.0)
                    except (KeyError, ValueError):
                        original = 0.0
                    why = repair_dupcheck.repeated(texts.get(key, ""), hyp, entry["duration_s"], original)
                    if why:
                        entry = {**entry, "verdict": "dup", "dup": why}
                folded[key] = entry
        v3_steps._write(wd, "seg_gate.json", seg)
        v3_steps._write(wd, "gate.json", folded)
    return run


def step_rvc(ctx: v3_steps.Ctx):
    def run(batch, wd: Path) -> None:
        rows, labels, subs = _plan(ctx, batch)
        usable = _usable_seg(wd)
        jobs_by_voice: dict[str, list[dict]] = {}
        for voice_name in sorted({s["speaker"] for s in subs
                                  if f"{s['id']}~{s['label']}" in usable}):
            jobs = []
            for label in labels:
                group = [s for s in subs if s["label"] == label and s["speaker"] == voice_name
                         and f"{s['id']}~{label}" in usable]
                if not group:
                    continue
                table = wd / f"lines_{label}_{voice_name}.tsv"
                table.write_text("id\tspeaker\tpath\ttts_text\n" + "".join(
                    f"{s['id']}\t{s['speaker']}\t{s['path']}\t{s['text']}\n" for s in group),
                    encoding="utf-8")
                jobs.append({"name": label, "lines": str(table),
                             "tts_root": str(ctx.root / "raw" / label),
                             "out_root": str(ctx.root / "converted" / label)})
            if jobs:
                jobs_by_voice[voice_name] = jobs
        for voice_name, jobs in jobs_by_voice.items():
            jobs_file = wd / f"rvc_jobs_{voice_name}.json"
            v3_steps._write(wd, jobs_file.name, jobs)
            base = [str(ctx.py["rvc"]), "-m", "pipeline.rvc_batch", "--speaker", voice_name]
            if ctx.run_cmd(base + ["--jobs", str(jobs_file),
                                   "--chunk-size", str(v3_steps.RVC_JOBS_CHUNK)]) == 0:
                continue
            for job in jobs:                                # fall back to per-label calls like v3_steps.step_rvc
                cmd = base + ["--lines", job["lines"], "--tts-root", job["tts_root"],
                              "--out-root", job["out_root"]]
                if ctx.run_cmd(cmd) != 0 and ctx.run_cmd(cmd + ["--chunk-size", "2"]) != 0:
                    raise RuntimeError(f"rvc_batch failed for label {job['name']} ({voice_name})")
    return run


def step_iso(ctx: v3_steps.Ctx):
    def run(batch, wd: Path) -> None:
        rows, labels, subs = _plan(ctx, batch)
        usable = _usable_seg(wd)
        for label in labels:
            voices = sorted({s["speaker"] for s in subs
                             if s["label"] == label and f"{s['id']}~{label}" in usable})
            for voice_name in voices:
                cmd = [str(ctx.py["iso"]), "-m", "pipeline.voice_isolator", "--speaker", voice_name,
                       "--src-root", str(ctx.root / "converted" / label),
                       "--dst-root", str(ctx.root / "final" / label),
                       "--state-root", str(ctx.root / "state" / label)]
                if ctx.run_cmd(cmd) != 0:
                    raise RuntimeError(f"voice_isolator failed for label {label} ({voice_name})")
            for row in rows:
                segs = sorted((s for s in subs if s["parent"] == row["id"] and s["label"] == label
                               and f"{s['id']}~{label}" in usable), key=lambda s: s["seg"])
                if not segs:
                    continue
                srcs = [ctx.root / "final" / label / s["speaker"] / (relative_clip(s["path"]) + ".wav")
                        for s in segs]
                missing = [p for p in srcs if not p.is_file()]
                if missing:
                    raise RuntimeError(f"repair two-voice: isolated segment missing: {missing[0]}")
                out = ctx.root / "final" / label / batch.speaker / (relative_clip(row["path"]) + ".wav")
                tvf.concat_wavs(srcs, out)
    return run
