"""Tests for run.v3_two_voice_fix: the segment-wise renderer of the two-voice Mann Brothers clips (fake engine, no GPU)."""

from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import v3_two_voice_fix as tf  # noqa: E402


def write_wav(path: Path, level: int, seconds: float = 0.2, rate: int = 48000) -> Path:
    import struct
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(rate * seconds)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1); fh.setsampwidth(2); fh.setframerate(rate)
        fh.writeframes(struct.pack(f"<{n}h", *([level] * n)))
    return path


def read_wav(path: Path):
    with wave.open(str(path), "rb") as fh:
        return fh.getframerate(), fh.getnframes(), fh.readframes(fh.getnframes())


# ---------------------------------------------------------------- pure parts

def test_segments_split_on_markers_and_keep_tags_with_their_voice():
    text = "<redmond> [worried] Varázslatok! <blutarch> [angry] Ne higgyenek!"
    assert tf.segments(text, "mann_brothers") == [
        ("redmond", " [worried] Varázslatok! "), ("blutarch", " [angry] Ne higgyenek!")]


def test_segments_without_markers_use_the_default_voice():
    assert tf.segments("Egyszerű szöveg.", "mann_brothers") == [("mann_brothers", "Egyszerű szöveg.")]
    assert tf.segments("<redmond> Csak egy.", "mann_brothers") == [("redmond", " Csak egy.")]


def test_segments_keep_unknown_markers_and_drop_empty_pieces():
    text = "<redmond> <zepheniah> Szöveg <blutarch><blutarch> Másik"
    got = tf.segments(text, "mann_brothers")
    assert got[0] == ("redmond", " <zepheniah> Szöveg ")
    assert got[-1][0] == "blutarch" and "Másik" in got[-1][1]


def test_sub_rows_have_unique_ids_paths_and_voices():
    row = {"id": "MB-0001", "speaker": "mann_brothers", "path": "sound/vo/halloween_mann_brothers/a01.mp3"}
    texts = {"K": "<redmond> [w] Egy. <blutarch> [a] Kettő.", "L": "<redmond> Más. <blutarch> Harmadik."}
    subs = tf.build_subs(row, texts)
    ids = [s["id"] for s in subs]
    assert len(ids) == len(set(ids)) == 4
    assert {s["speaker"] for s in subs} == {"redmond", "blutarch"}
    paths = [s["path"] for s in subs]
    assert len(paths) == len(set(paths))
    assert all(p.startswith("sound/vo/") and p.endswith(".mp3") for p in paths)
    assert [(s["label"], s["seg"]) for s in subs] == [("K", 0), ("K", 1), ("L", 0), ("L", 1)]


def test_sub_rows_of_a_single_voice_row_keep_the_row_voice():
    row = {"id": "MB-0027", "speaker": "mann_brothers", "path": "sound/vo/halloween_mann_brothers/z01.mp3"}
    subs = tf.build_subs(row, {"K": "Egyszerű mondat."})
    assert [s["speaker"] for s in subs] == ["mann_brothers"]
    assert subs[0]["id"] == "MB-0027-K-s0"


def test_build_subs_drop_the_zepheniah_marker():
    """Owner 2026-11-25 (two_voice.EXTRA_SPEAKERS): no clean Zepheniah reference clip
    exists, his half-lines are read with the row's own voice.  The marker must not reach
    the engine - Request.problems() rejects it as an unclosed scoped tag, which killed
    60 segments of MB-0027/0028 in the first live run (2026-12-12)."""
    row = {"id": "MB-0027", "speaker": "mann_brothers",
           "path": "sound/vo/halloween_mann_brothers/z27.mp3"}
    subs = tf.build_subs(row, {"A": "<redmond> Figyelj rám! <zepheniah> Szép munka volt, fiam."})
    assert subs[0]["speaker"] == "redmond"
    assert "<zepheniah>" not in subs[0]["text"]
    assert "Figyelj rám!" in subs[0]["text"] and "Szép munka volt, fiam." in subs[0]["text"]


def test_concat_wavs_joins_in_order_with_a_short_fade():
    a, b, out = Path("/tmp/tv_a.wav"), Path("/tmp/tv_b.wav"), Path("/tmp/tv_out.wav")
    write_wav(a, 1000); write_wav(b, 5000)
    tf.concat_wavs([a, b], out, fade_ms=100)
    rate, frames, data = read_wav(out)
    assert rate == 48000
    assert frames == 2 * 9600 - 4800            # two clips minus one 100 ms fade
    assert data[:4] == b"\xe8\x03\xe8\x03"      # the first two samples are clip a's


def test_concat_wavs_refuses_mixed_rates(tmp_path):
    a, b = write_wav(tmp_path / "a.wav", 10), write_wav(tmp_path / "b.wav", 20, rate=16000)
    with pytest.raises(ValueError):
        tf.concat_wavs([a, b], tmp_path / "o.wav")


# ---------------------------------------------------------------- the batch run (fake engine)

class FakeTts:
    """Mimics run.v3_tts.synthesize's REAL contract: engine items are keyed by
    request.line_id and looked up by plan["row"]["id"], and a request whose
    problems() is non-empty never reaches the engine.  Both rules broke the first
    live run (2026-12-12); the old fake keyed by take label and skipped validation,
    hiding both bugs."""

    def synthesize(self, plans, *, staging_dir, **kw):
        items = {}
        for p in plans:
            if p["request"].problems():
                continue                          # the real call dies in build_cli_sequence
            write_wav(Path(p["target"]), 2000)
            items[p["request"].line_id] = {"ok": True, "path": str(p["target"]),
                                           "duration_s": 0.2, "error": ""}
        out = {}
        for p in plans:
            item = items.get(p["row"]["id"])
            out[f"{p['line_id']}~{p['label']}"] = item or {
                "ok": False, "path": "", "duration_s": 0.0,
                "error": "no item returned by the engine"}
        return out


def fake_run_cmd(cmd):
    import shutil
    if any("run.v3_gate" in c for c in cmd):
        src = Path(cmd[cmd.index("--out") + 1] if "--takes" not in cmd else cmd[cmd.index("--takes") + 1])
        takes = json.loads(Path(cmd[cmd.index("--takes") + 1]).read_text())
        dst = Path(cmd[cmd.index("--out") + 1])
        dst.write_text(json.dumps({t["take_id"]: {"verdict": "ok", "hyp": "x", "wer": 0.1, "duration_s": 0.2}
                                   for t in takes}))
        return 0
    if any("pipeline.rvc_batch" in c for c in cmd):
        speaker = cmd[cmd.index("--speaker") + 1]
        lines = Path(cmd[cmd.index("--lines") + 1]); tts_root = Path(cmd[cmd.index("--tts-root") + 1])
        out_root = Path(cmd[cmd.index("--out-root") + 1])
        import csv as _csv
        for row in _csv.DictReader(lines.open(), delimiter="\t"):
            rel = row["path"].removeprefix("sound/vo/").rsplit(".", 1)[0] + ".wav"
            src, dst = tts_root / speaker / rel, out_root / speaker / rel
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy(src, dst)
        return 0
    if any("pipeline.voice_isolator" in c for c in cmd):
        speaker = cmd[cmd.index("--speaker") + 1]
        src = Path(cmd[cmd.index("--src-root") + 1]) / speaker
        dst = Path(cmd[cmd.index("--dst-root") + 1]) / speaker
        for f in src.rglob("*.wav"):
            dst = dst / f.relative_to(src)
            dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy(f, dst)
        return 0
    if any("run.preview_master" in c for c in cmd):
        speaker = cmd[cmd.index("--speaker") + 1]
        src = Path(cmd[cmd.index("--src") + 1]) / speaker
        out = Path(cmd[cmd.index("--out") + 1]) / speaker
        for f in src.glob("**/*.wav"):
            dst = out / f.relative_to(src)
            dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy(f, dst)
        return 0
    return 0


@pytest.fixture()
def ctx(tmp_path):
    from run.v3_steps import Ctx
    rows = {}
    for i, (rid, text) in enumerate([("MB-0001", "<redmond> [worried] Egy. <blutarch> [angry] Kettő."),
                                     ("MB-0027", "Egyszerű mondat.")]):
        rows[rid] = {"id": rid, "speaker": "mann_brothers", "category": "speech",
                     "path": f"sound/vo/halloween_mann_brothers/clip{i}.mp3",
                     "tts_text": text, "text_a": text, "text_b": text,
                     "original_duration_sec": "2.0"}
    c = Ctx(root=tmp_path / "v3", rows=rows, py={"rvc": Path(sys.executable), "iso": Path(sys.executable),
                                                 "main": Path(sys.executable)},
            tts_mod=FakeTts(), run_cmd=fake_run_cmd, candidates_json=tmp_path / "cands.json",
            check_files=False)
    c.table = list(rows.values())
    return c


def test_run_fix_batch_renders_segments_and_concats(ctx, tmp_path):
    from run.v3_plan import Batch
    from run import v3_chain
    batch = Batch("fix-mann_brothers-000", "mann_brothers", ("MB-0001", "MB-0027"))
    wd = tmp_path / "v3" / "batches" / batch.id
    tf.run_fix_batch(batch, ctx, wd, stop=lambda: False)
    assert (wd / "ready.done").is_file()
    entries = json.loads((wd / "entries.json").read_text())
    assert sorted(entries) == ["MB-0001", "MB-0027"]
    for label in "KLMNO":
        wav = ctx.root / "mastered" / label / "mann_brothers" / "halloween_mann_brothers" / f"clip0.wav"
        assert wav.is_file(), label
        rate, frames, _ = read_wav(wav)
        assert frames > 9600                      # the two segments of MB-0001 joined
        take = next(x for x in entries["MB-0001"]["takes"] if x["label"] == label)
        assert take["wav"] == str(wav)
    # the single-voice row keeps one segment: its mastered file is the segment itself
    assert (ctx.root / "mastered" / "K" / "mann_brothers" / "halloween_mann_brothers" / "clip1.wav").is_file()
    # the dashboard entries were merged
    cands = json.loads((tmp_path / "cands.json").read_text())
    assert set(cands) == {"MB-0001", "MB-0027"}
    # a second call does nothing (ready.done)
    before = (wd / "entries.json").read_text()
    tf.run_fix_batch(batch, ctx, wd, stop=lambda: False)
    assert (wd / "entries.json").read_text() == before


def test_preview_master_ids_are_rows_of_the_table(ctx, tmp_path):
    """The 2026-12-12 halt: the fix passed SEGMENT ids (MB-0001-K-s0, which exist only in
    the batch's own per-voice tables) to preview_master --ids, but preview_master resolves
    --ids against state/lines.tsv, where only the PARENT rows (MB-0001) live: it matched
    nothing ("clips: 0"), mastered no segment, and the batch died on the concat check.
    The mastering call must therefore carry ids the line table knows."""
    from run.v3_plan import Batch
    calls = []
    real = ctx.run_cmd

    def spy(cmd):
        if any("run.preview_master" in c for c in cmd):
            ids_file = Path(cmd[cmd.index("--ids") + 1])
            calls.append({ln.strip() for ln in ids_file.read_text(encoding="utf-8").splitlines() if ln.strip()})
        return real(cmd)

    ctx.run_cmd = spy
    batch = Batch("fix-mann_brothers-000", "mann_brothers", ("MB-0001", "MB-0027"))
    wd = tmp_path / "v3" / "batches" / batch.id
    tf.run_fix_batch(batch, ctx, wd, stop=lambda: False)
    assert calls, "no preview_master call happened"
    for ids in calls:
        assert ids <= set(ctx.rows), \
            f"preview_master --ids carries ids the line table does not know: {sorted(ids - set(ctx.rows))}"


def test_run_fix_batch_is_resumable(ctx, tmp_path):
    from run.v3_plan import Batch
    batch = Batch("fix-mann_brothers-000", "mann_brothers", ("MB-0001",))
    wd = tmp_path / "v3" / "batches" / batch.id
    wd.mkdir(parents=True)
    tf.run_fix_batch(batch, ctx, wd, stop=lambda: False)
    tts = json.loads((wd / "tts.json").read_text())
    assert len(tts) == 2 * 15                    # two segments x fifteen takes
    assert all(v["ok"] for v in tts.values())


def test_run_fix_batch_completes_a_zepheniah_line(ctx, tmp_path):
    """MB-0027/0028 end to end: the <zepheniah> marker is dropped before the engine
    (the first live run died here: 60 segments failed validation, 2026-12-12)."""
    from run.v3_plan import Batch
    ctx.rows["MB-0028"] = {"id": "MB-0028", "speaker": "mann_brothers", "category": "speech",
                           "path": "sound/vo/halloween_mann_brothers/z28.mp3",
                           "text_a": "<redmond> Figyelj! <zepheniah> Szép munka, fiam.",
                           "text_b": "<redmond> Figyelj! <zepheniah> Szép munka, fiam.",
                           "original_duration_sec": "2.0"}
    batch = Batch("fix-mann_brothers-001", "mann_brothers", ("MB-0028",))
    wd = tmp_path / "v3" / "batches" / batch.id
    tf.run_fix_batch(batch, ctx, wd, stop=lambda: False)
    tts = json.loads((wd / "tts.json").read_text())
    assert tts and all(v["ok"] for v in tts.values())
    texts = json.loads((wd / "texts.json").read_text())
    assert all("<zepheniah>" not in t for k, t in texts.items() if "~" in k and "-s" in k)


def test_fix_batch_clears_the_verdicts_of_the_regenerated_clips(ctx, tmp_path):
    """Owner 2026-12-12: the clips of a fix batch are regenerated - new audio - so the
    owner's old verdict (the reject of the old take) no longer describes them: the fix
    deletes it and the clip goes back to "not heard" (grey) in the dashboard.  A
    finalized clip keeps its verdict (the locked view needs the take choice)."""
    import sqlite3
    from run.v3_plan import Batch
    db = tmp_path / "review.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE verdicts (clip_id TEXT PRIMARY KEY, speaker TEXT, verdict TEXT,"
                " comment TEXT, tags TEXT, updated_at TEXT)")
    con.execute("CREATE TABLE finals (clip_id TEXT PRIMARY KEY, speaker TEXT, finalized_at TEXT,"
                " source TEXT, files TEXT)")
    con.execute("INSERT INTO verdicts VALUES ('MB-0001', 'mann_brothers', 'reject', '', '[]', '2026-12-11T11:47:11+01:00')")
    con.execute("INSERT INTO verdicts VALUES ('MB-0027', 'mann_brothers', 'reject', '', '[]', '2026-12-11T11:47:16+01:00')")
    con.execute("INSERT INTO finals VALUES ('MB-0001', 'mann_brothers', '2026-12-11', 'take', '[]')")
    con.commit()
    con.close()
    ctx.review_db = db
    batch = Batch("fix-mann_brothers-000", "mann_brothers", ("MB-0001", "MB-0027"))
    wd = tmp_path / "v3" / "batches" / batch.id
    tf.run_fix_batch(batch, ctx, wd, stop=lambda: False)
    con = sqlite3.connect(db)
    left = dict(con.execute("SELECT clip_id, verdict FROM verdicts").fetchall())
    con.close()
    assert left == {"MB-0001": "reject"}   # MB-0027 cleared (new audio); MB-0001 is final: kept
