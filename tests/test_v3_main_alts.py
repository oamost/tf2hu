"""Emotion alternatives in the v3 entry point: the table is loaded for the chain context, the status and the variants list.

Hermetic: the table path is monkeypatched to a tmp file, the line table and the dashboard probe are faked (never the real state/).
"""
from __future__ import annotations

from types import SimpleNamespace

from run import v3_main


def _table(tmp_path):
    f = tmp_path / "alts.tsv"
    f.write_text("text_a\talt1\talt2\n"
                 "[angry] Szia.\t[calm] Szia.\t[sad] Szia.\n"
                 "[happy] B.\t[calm] B.\t\n", encoding="utf-8")
    return f


def test_load_alts_reads_the_configured_table(tmp_path, monkeypatch):
    from run import emotion_alts
    monkeypatch.setattr(emotion_alts, "TABLE", _table(tmp_path))
    assert v3_main._load_alts() == {"[angry] Szia.": ("[calm] Szia.", "[sad] Szia."),
                                    "[happy] B.": ("[calm] B.", "")}


def test_load_alts_missing_table_is_empty(tmp_path, monkeypatch):
    from run import emotion_alts
    monkeypatch.setattr(emotion_alts, "TABLE", tmp_path / "missing.tsv")
    assert v3_main._load_alts() == {}


def test_ctx_carries_the_emotion_alternatives(tmp_path, monkeypatch):
    import csv
    from pathlib import Path
    from run import emotion_alts, tts_batch, v3_steps
    table = _table(tmp_path)
    monkeypatch.setattr(emotion_alts, "TABLE", table)

    def fake_read_rows(path):                    # the real parser for the alts table, nothing for the real state/
        if Path(path) == table:
            with Path(path).open(encoding="utf-8", newline="") as fh:
                return list(csv.DictReader(fh, delimiter="\t"))
        return []

    monkeypatch.setattr(v3_main, "_load_rows", lambda: {})
    monkeypatch.setattr(v3_main, "reference_english", lambda whisper, official: {})
    monkeypatch.setattr(tts_batch, "load_english", lambda path: {})
    monkeypatch.setattr(tts_batch, "read_rows", fake_read_rows)
    monkeypatch.setattr(v3_steps, "write_ready", lambda ctx: None)
    ctx, rows = v3_main._ctx(tmp_path, tmp_path / "candidates.json")
    assert rows == {}
    assert ctx.alts == {"[angry] Szia.": ("[calm] Szia.", "[sad] Szia."), "[happy] B.": ("[calm] B.", "")}


def test_status_reports_the_emotion_alternative_count(tmp_path, monkeypatch):
    from run import emotion_alts
    monkeypatch.setattr(emotion_alts, "TABLE", _table(tmp_path))
    monkeypatch.setattr(v3_main, "_load_rows", lambda: {})
    monkeypatch.setattr(v3_main, "_loop_pid", lambda mk: 0)
    monkeypatch.setattr(v3_main.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    lines = v3_main._status(tmp_path).splitlines()
    batch_at = next(i for i, ln in enumerate(lines) if ln.startswith("batches:"))
    assert lines[batch_at + 1] == "emotion alternatives: 2 texts"


def test_status_shows_zero_without_a_table(tmp_path, monkeypatch):
    from run import emotion_alts
    monkeypatch.setattr(emotion_alts, "TABLE", tmp_path / "missing.tsv")
    monkeypatch.setattr(v3_main, "_load_rows", lambda: {})
    monkeypatch.setattr(v3_main, "_loop_pid", lambda mk: 0)
    monkeypatch.setattr(v3_main.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    assert "emotion alternatives: 0 texts" in v3_main._status(tmp_path).splitlines()
