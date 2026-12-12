"""Pipeline v3 batch steps: tts -> gate -> rvc -> iso -> master -> measure -> ready (wired into run.v3_chain).

Layout under ``root`` (= $DATA/v3): raw/<label>/<speaker>/<rel>.wav (Drama 3 takes), converted/<label>, final/<label>, mastered/<label>
(RVC, isolator, mastering of every take), batches/<batch>/ (markers, tts.json, gate.json, entries.json).  Ten takes per line (labels A-J),
each with its own seed and its own word-swap variant of the line.
All external effects (engine, subprocesses) are injected so the wiring is testable without GPU.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from run.v3_plan import Batch
from run import v3_chain, v3_gate, v3_rank

LABELS = "ABCDEFGHIJKLMNO"      # A-J: the ten variant takes; K-O: five ORIGINAL takes (plain text, no swap, no alternative tags; owner 2026-12-09)
ORIGINAL_LABELS = "KLMNO"
VARIANT_LABELS = "ABCDEFGHIJ"
TAKES = [(lab, f"text_{lab}") for lab in LABELS]       # every take has its own text variant (original / swap candidates), see run.v3_plan.take_variants


@dataclass
class Ctx:
    root: Path                                   # $DATA/v3
    rows: dict[str, dict]                        # id -> v3 line row (run.v3_plan.merge_texts)
    py: dict[str, Path]                          # {"rvc": rvc_env python, "iso": isolator_env python, "main": venv python}
    english: dict = field(default_factory=dict)
    tts_mod: object = None                       # run.v3_tts (injected in tests)
    run_cmd: Callable[[list[str]], int] = staticmethod(lambda cmd: subprocess.run(cmd, check=False).returncode)
    candidates_json: Path | None = None          # state/review/candidates.json
    review_db: Path | None = None                # state/review/review.db: a fix batch clears the verdicts of the clips it regenerates
    table: list = field(default_factory=list)    # the full lines table (two-voice rows need it for their second reference)
    swaps: object = None                         # run.v3_swaps.SwapState: t
    plan: list | None = None                     # the frozen batch plan (run.v3_fixplan), set by run_chainhe live swap table (text_b is recomputed per batch)
    alts: dict = field(default_factory=dict)     # {text_a: (alt1, alt2)} alternative emotion tags (run.emotion_alts.load_alts): takes D/I and E/J
    ready_json: Path | None = None               # state/review/ready.json: per speaker "k / N köteg kész" for the dashboard
    check_files: bool = True                     # tests with fake subprocesses switch the mastered-file check off

    def dir(self, kind: str, label: str) -> Path:
        return self.root / kind / label


def _wd_json(wd: Path, name: str) -> dict:
    f = wd / name
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def _write(wd: Path, name: str, data) -> None:
    tmp = wd / f"{name}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, wd / name)


def _batch_rows(ctx: Ctx, wd: Path, ids: list[str]) -> list[dict]:
    """The rows of a batch with one text per take (``text_A`` .. ``text_J``).  With a live swap table every take gets its own
    variant of the line (the original, each candidate of each swappable word, their combinations; ten takes spread over them);
    the choice is written to variants.json on first use and then kept, so a resume after a pause renders the same texts even when
    the table has learned in between.  Without a swap table A-E carry text_a and F-J text_b."""
    rows = [dict(ctx.rows[i]) for i in ids]
    if ctx.swaps is None:
        for r in rows:
            for k, lab in enumerate(LABELS):
                r.setdefault(f"text_{lab}", r.get("text_b", r.get("text_a")) if 5 <= k < 10 else r.get("text_a"))
        return rows
    from run.v3_plan import emotion_variants, swap_pool
    saved, options, info = _wd_json(wd, "variants.json"), ctx.swaps.options(), {}
    for r in rows:
        prev = saved.get(r["id"])
        if prev:
            texts, takes, words = prev["texts"], prev["takes"], prev["words"]
        else:
            vs = emotion_variants(r["text_a"], options, ctx.alts, len(VARIANT_LABELS))
            texts = {lab: t for lab, (t, _) in zip(VARIANT_LABELS, vs)}
            takes = {lab: [list(c) for c in ch] for lab, (_, ch) in zip(VARIANT_LABELS, vs)}
            texts.update({lab: r["text_a"] for lab in ORIGINAL_LABELS})          # the original takes: the plain current text
            words = swap_pool(r["text_a"], options)
        for lab in LABELS:
            r[f"text_{lab}"] = texts[lab]
        r["text_b"] = texts["F"]
        r["swapped"] = ";".join(f"{a}>{b}" for a, b in takes["F"])
        info[r["id"]] = {"words": words, "takes": takes, "texts": texts}
    _write(wd, "variants.json", info)
    return rows


TTS_CHUNK = 48      # requests per Drama 3 engine call (the proven review-v2 size: one crashing request costs at most 2 x 48 takes)


def _synthesize(ctx: Ctx, batch: Batch, wd: Path, takes: list[tuple[str, str]], lines: list[str]) -> None:
    """Render every take; resumable: a take already rendered (tts.json ok + file present) is not rendered again, and tts.json
    is written after every engine call, so a pause or crash loses at most one chunk."""
    rows = _batch_rows(ctx, wd, lines)
    rowmap = {r["id"]: r for r in rows}
    plans = []
    for label, field_name in takes:
        sel = [r for r in rows if (r.get(field_name) or "").strip()]
        plans += ctx.tts_mod.plan_takes(sel, batch.speaker, [(label, field_name)], ctx.root / "raw", ctx.english, table=ctx.table)
    done = _wd_json(wd, "tts.json")
    texts = _wd_json(wd, "texts.json")
    for p in plans:                                   # the reference text of every planned take (also for the ones already done)
        texts[f"{p['line_id']}~{p['label']}"] = rowmap[p["line_id"]][dict(takes)[p["label"]]]
    _write(wd, "texts.json", texts)
    todo = [p for p in plans if not (done.get(f"{p['line_id']}~{p['label']}", {}).get("ok")
                                     and Path(done[f"{p['line_id']}~{p['label']}"]["path"]).is_file())]
    for i in range(0, len(todo), TTS_CHUNK):
        res = ctx.tts_mod.synthesize(todo[i:i + TTS_CHUNK], staging_dir=ctx.root / "staging" / batch.id)
        done.update(res)
        _write(wd, "tts.json", done)


def _gate(ctx: Ctx, wd: Path, only: set[str] | None = None) -> None:
    done, texts, scored = _wd_json(wd, "tts.json"), _wd_json(wd, "texts.json"), _wd_json(wd, "gate.json")
    takes = [{"take_id": k, "path": v["path"], "text": texts[k]} for k, v in done.items()
             if v.get("ok") and k not in scored and (only is None or k in only)]
    for k, v in done.items():
        if not v.get("ok") and k not in scored:
            scored[k] = {"verdict": "missing", "hyp": "", "wer": 1.0, "duration_s": 0.0}      # the engine gave no take: no RVC, shown as failed
    if takes:
        src, dst = wd / "takes.json", wd / "gate_new.json"
        _write(wd, "takes.json", takes)
        rc = ctx.run_cmd([str(ctx.py["rvc"]), "-m", "run.v3_gate", "--takes", str(src), "--out", str(dst), "--literal"])
        if rc != 0:
            raise RuntimeError(f"v3_gate rc={rc}")
        scored.update(json.loads(dst.read_text(encoding="utf-8")))
    _write(wd, "gate.json", scored)


MIN_OK_SHARE = 0.5      # below this share of rendered takes a batch counts as failed (a broken engine must stop the run)


def _require(share: float, what: str) -> None:
    if share < MIN_OK_SHARE:
        raise RuntimeError(f"only {share:.0%} of the takes have {what}: systematic fault, batch failed")


def step_tts(ctx: Ctx):
    def run(batch: Batch, wd: Path) -> None:
        _synthesize(ctx, batch, wd, TAKES, list(batch.ids))
        done = _wd_json(wd, "tts.json")
        _require(sum(1 for v in done.values() if v.get("ok")) / max(1, len(done)), "audio from Drama 3")
    return run


def step_gate(ctx: Ctx):
    def run(batch: Batch, wd: Path) -> None:
        _gate(ctx, wd)
    return run


def _labels(wd: Path) -> dict[str, list[str]]:
    """label -> line ids that have a usable (non-silent, engine ok) take with that label."""
    scored, out = _wd_json(wd, "gate.json"), {}
    for k, v in scored.items():
        if v.get("verdict") in ("ok", "bad"):
            lid, label = k.split("~", 1)
            out.setdefault(label, []).append(lid)
    return out


def _table(ctx: Ctx, batch: Batch, ids: list[str], label: str, wd: Path) -> Path:
    t = wd / f"lines_{label}.tsv"
    rows = [ctx.rows[i] for i in ids]
    head = list(rows[0].keys())
    t.write_text("\t".join(head) + "\n" + "\n".join("\t".join(str(r.get(h, "")) for h in head) for r in rows) + "\n", encoding="utf-8")
    return t


RVC_JOBS_CHUNK = 96     # clips per model load in the combined call: 200 of the longer lines needed 21 GB (CUDA OOM, batches 004/005); 96 keeps ~5 loads per batch. The real cause was RVC's per-shape CUDA Graph cache (19 GiB of private pools), now forced off in rvc_convert.build_rvc_env; the cap stays as a cheap bound.


def step_rvc(ctx: Ctx):
    def run(batch: Batch, wd: Path) -> None:
        jobs = [{"name": label, "lines": str(_table(ctx, batch, sorted(ids), label, wd)), "tts_root": str(ctx.dir("raw", label)),
                 "out_root": str(ctx.dir("converted", label))} for label, ids in sorted(_labels(wd).items())]
        if not jobs:
            return
        _write(wd, "rvc_jobs.json", jobs)
        base = [str(ctx.py["rvc"]), "-m", "pipeline.rvc_batch", "--speaker", batch.speaker]
        if ctx.run_cmd(base + ["--jobs", str(wd / "rvc_jobs.json"), "--chunk-size", str(RVC_JOBS_CHUNK)]) == 0:      # all labels with one model load
            return
        for job in jobs:                                                        # fall back to the proven per-label calls
            cmd = base + ["--lines", job["lines"], "--tts-root", job["tts_root"], "--out-root", job["out_root"]]
            if ctx.run_cmd(cmd) != 0 and ctx.run_cmd(cmd + ["--chunk-size", "2"]) != 0:
                raise RuntimeError(f"rvc_batch failed for label {job['name']}")
    return run


def step_iso(ctx: Ctx):
    def run(batch: Batch, wd: Path) -> None:
        for label in sorted(_labels(wd)):
            cmd = [str(ctx.py["iso"]), "-m", "pipeline.voice_isolator", "--speaker", batch.speaker,
                   "--src-root", str(ctx.dir("converted", label)), "--dst-root", str(ctx.dir("final", label)),
                   "--state-root", str(ctx.root / "state" / label)]
            if ctx.run_cmd(cmd) != 0:
                raise RuntimeError(f"voice_isolator failed for label {label}")
    return run


def step_master(ctx: Ctx):
    def run(batch: Batch, wd: Path) -> None:
        ids = wd / "ids.txt"
        ids.write_text("\n".join(batch.ids) + "\n", encoding="utf-8")
        for label in sorted(_labels(wd)):
            cmd = [str(ctx.py["main"]), "-m", "run.preview_master", "--speaker", batch.speaker, "--src", str(ctx.dir("final", label)),
                   "--out", str(ctx.dir("mastered", label)), "--no-copy", "--ids", str(ids), "--eq-dir", str(ctx.root / "eq")]
            if ctx.run_cmd(cmd) != 0:
                raise RuntimeError(f"preview_master failed for label {label}")
    return run


def _rel(ctx: Ctx, line_id: str) -> str:
    from run.tts_batch import relative_clip
    return relative_clip(ctx.rows[line_id]["path"]) + ".wav"


def step_measure(ctx: Ctx):
    """Rank every line's takes and write the dashboard entries of this batch (entries.json); CPU only."""
    def run(batch: Batch, wd: Path) -> None:
        scored, texts = _wd_json(wd, "gate.json"), _wd_json(wd, "texts.json")
        entries = {}
        for i in batch.ids:
            mine = {k: v for k, v in scored.items() if k.split("~", 1)[0] == i}
            if not mine:
                continue
            for k, v in list(mine.items()):          # a take whose mastered file never appeared (mastering error) is shown as failed
                if v.get("verdict") in ("ok", "bad") and not (ctx.dir("mastered", k.split("~", 1)[1]) / batch.speaker / _rel(ctx, i)).is_file() and ctx.check_files:
                    mine[k] = {**v, "verdict": "missing"}
            try:
                original = float(ctx.rows[i].get("original_duration_sec") or 0.0)
            except ValueError:
                original = 0.0
            labels = [k.split("~", 1)[1] for k in mine]
            wavs = {lab: str(ctx.dir("mastered", lab) / batch.speaker / _rel(ctx, i)) for lab in labels}
            entries[i] = v3_rank.candidate_entry(i, batch.speaker, mine, original, wavs, {lab: texts.get(f"{i}~{lab}", "") for lab in labels})
        _write(wd, "entries.json", entries)
        if ctx.check_files:
            takes = [t for e in entries.values() for t in e["takes"]]
            _require(sum(1 for t in takes if Path(t["wav"]).is_file()) / max(1, len(takes)), "a mastered file")
    return run


def write_ready(ctx: Ctx, extra_done: set[str] = frozenset()) -> None:
    """The dashboard's speaker list: {speaker: {ready, reason}} for EVERY speaker (batches done / total); ``extra_done`` = batch ids
    that have just finished (the chain writes its marker only after the step returns)."""
    if ctx.ready_json is None:
        return
    from run.v3_plan import batches, phase_of
    total, done = {}, {}                              # (speaker, phase) -> count
    for b in (ctx.plan if ctx.plan is not None else batches(list(ctx.rows.values()))):
        k = (b.speaker, phase_of(b))
        total[k] = total.get(k, 0) + 1
        done.setdefault(k, 0)
        if b.id in extra_done or v3_chain.is_ready(b, ctx.root):
            done[k] += 1
    data = {}
    for sp in sorted({k[0] for k in total}):
        n1, d1, n2, d2 = total.get((sp, 1), 0), done.get((sp, 1), 0), total.get((sp, 2), 0), done.get((sp, 2), 0)
        reason = f"{d1} / {n1} köteg kész" if not n2 else f"normál {d1} / {n1} · MvM robot {d2} / {n2} köteg kész"
        data[sp] = {"ready": d1 == n1 and d2 == n2, "reason": reason}
    ctx.ready_json.parent.mkdir(parents=True, exist_ok=True)
    tmp = ctx.ready_json.with_name(ctx.ready_json.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ctx.ready_json)


def clear_verdicts(db: Path | None, ids) -> int:
    """Delete the review verdicts of the given clips.  Owner 2026-12-12: a batch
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


def step_ready(ctx: Ctx):
    """Merge the batch entries into candidates.json atomically: the dashboard shows the batch from now on."""
    def run(batch: Batch, wd: Path) -> None:
        target = ctx.candidates_json
        data = json.loads(target.read_text(encoding="utf-8")) if target and target.is_file() else {}
        entries = _wd_json(wd, "entries.json")
        data.update(entries)
        # the clips of this batch are new audio: delete their old verdicts (grey "not heard" again)
        n = clear_verdicts(ctx.review_db, list(entries))
        print(f"{batch.id}: verdicts cleared: {n}")
        if ctx.swaps is not None:                       # live learning: count how the swaps of this batch fared on Drama 3
            ctx.swaps.record(_wd_json(wd, "variants.json"), _wd_json(wd, "gate.json"), batch.id)
        if target:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, target)
        write_ready(ctx, {batch.id})
    return run


def make_steps(ctx: Ctx) -> dict[str, Callable[[Batch, Path], None]]:
    return {"tts": step_tts(ctx), "gate": step_gate(ctx), "rvc": step_rvc(ctx), "iso": step_iso(ctx),
            "master": step_master(ctx), "measure": step_measure(ctx), "ready": step_ready(ctx)}


def default_python() -> dict[str, Path]:
    from common import paths
    return {"rvc": paths.THIRDPARTY / "rvc_env" / "bin" / "python", "iso": paths.THIRDPARTY / "isolator_env" / "bin" / "python", "main": Path(sys.executable)}
