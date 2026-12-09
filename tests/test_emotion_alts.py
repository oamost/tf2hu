"""Tests for run.emotion_alts (pure helpers, prep/apply on tmp dirs; never reads the real state/)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run import emotion_alts as ea  # noqa: E402

MAIN = "[angry][shouting] Maga gyilkos. [calm] Rendben."
ALT = "[upset][shouting] Maga gyilkos. [sad] Rendben."


# ---------------------------------------------------------------- parse_segments
def test_parse_segments_groups_tags_with_following_words():
    assert ea.parse_segments(MAIN) == [(["angry", "shouting"], "Maga gyilkos."), (["calm"], "Rendben.")]


def test_parse_segments_keeps_speaker_marker_and_leading_text():
    assert ea.parse_segments("<blutarch> [angry] Maga gyilkos.") == [(["angry"], "<blutarch> Maga gyilkos.")]
    assert ea.parse_segments("[calm] <redmond> Rendben. [angry] Elég.") == \
        [(["calm"], "<redmond> Rendben."), (["angry"], "Elég.")]
    assert ea.parse_segments("Csak szöveg.") == [([], "Csak szöveg.")]


# ---------------------------------------------------------------- validate_alt
def test_validate_alt_accepts_alternative_emotion():
    assert ea.validate_alt(MAIN, ALT) is None


def test_validate_alt_rejects_changed_words():
    assert ea.validate_alt(MAIN, "[upset][shouting] Maga gyilkos! [sad] Rendben.")   # punctuation differs
    assert ea.validate_alt(MAIN, "[upset][shouting] Maga gyilkos. [sad] Rendben")    # missing period


def test_validate_alt_rejects_changed_loudness_tag():
    assert ea.validate_alt(MAIN, "[upset][emphasis] Maga gyilkos. [sad] Rendben.")
    assert ea.validate_alt(MAIN, "[upset] Maga gyilkos. [sad] Rendben.")             # loudness tag dropped


def test_validate_alt_rejects_unknown_tag():
    assert ea.validate_alt(MAIN, "[furious][shouting] Maga gyilkos. [sad] Rendben.")


def test_validate_alt_rejects_same_as_main():
    assert ea.validate_alt(MAIN, MAIN)
    assert ea.validate_alt("[angry] Elég.", "[angry]  Elég.")                        # only spacing: still the same


def test_validate_alt_rejects_other_segment_count():
    assert ea.validate_alt(MAIN, "[upset][shouting] Maga gyilkos.")


def test_validate_alt_rejects_same_as_other():
    assert ea.validate_alt(MAIN, ALT, [ALT]) is not None
    assert ea.validate_alt(MAIN, ALT, ["[upset][shouting] Maga gyilkos. [sad] Rendben."]) is not None
    assert ea.validate_alt(MAIN, ALT, ["[proud][shouting] Maga gyilkos. [sad] Rendben."]) is None


def test_validate_alt_rejects_too_many_tags():
    assert ea.validate_alt(MAIN, "[upset][sad][proud][shouting] Maga gyilkos. [sad] Rendben.")


# ---------------------------------------------------------------- prep
ROWS = {
    "WHEAT-0001": {"id": "WHEAT-0001", "speaker": "wheatley", "path": "vo/wheatley/1.wav", "rule": "tts",
                   "hungarian": "Rendben.", "text_a": "[angry] Rendben."},
    "ADMIN-0002": {"id": "ADMIN-0002", "speaker": "administrator", "path": "vo/admin/2.wav", "rule": "tts",
                   "hungarian": "Maga gyilkos.", "text_a": "[angry][shouting] Maga gyilkos."},
    "ADMIN-0001": {"id": "ADMIN-0001", "speaker": "administrator", "path": "vo/admin/1.wav", "rule": "tts",
                   "hungarian": "Maga gyilkos.", "text_a": "[angry][shouting] Maga gyilkos."},
    "ADMIN-MVM-0001": {"id": "ADMIN-MVM-0001", "speaker": "administrator", "path": "vo/mvm/admin/3.wav", "rule": "tts",
                       "hungarian": "Csapdába estél.", "text_a": "[calm] Csapdába estél."},
}
CUES = {"ADMIN-0001": {"en_mmax": "4.5", "gap": "5", "en_range": "20", "hu_range": "10"}}


def _fake_prep(monkeypatch):
    monkeypatch.setattr(ea, "load_rows", lambda: ROWS)
    monkeypatch.setattr(ea, "load_official", lambda: {"vo/admin/2.wav": "You are a killer."})
    monkeypatch.setattr(ea, "load_cues", lambda: CUES)


def test_prep_chunks_unique_texts_in_speaker_order(tmp_path, monkeypatch):
    _fake_prep(monkeypatch)
    ea.prep(tmp_path, chunk=2)
    files = sorted((tmp_path / "in").glob("chunk_*.tsv"))
    assert [f.name for f in files] == ["chunk_000.tsv", "chunk_001.tsv"]

    def read(p):
        lines = p.read_text(encoding="utf-8").split("\n")
        assert lines[0].split("\t") == ["key", "speaker", "english", "hungarian", "text_a", "cue"]
        return [ln.split("\t") for ln in lines[1:] if ln]

    first, second = read(files[0]), read(files[1])
    # administrator before wheatley; the two identical admin texts collapse into one row (lowest id wins)
    assert [r[1] for r in first] == ["administrator", "administrator"]
    assert first[0][4] == "[angry][shouting] Maga gyilkos."
    assert first[0][0] == ea.key("[angry][shouting] Maga gyilkos.")
    assert first[0][2] == "You are a killer."            # official English by source path
    assert first[0][5].startswith("EN kiabál/csúcsos")   # cue of ADMIN-0001
    assert first[1][4] == "[calm] Csapdába estél."
    assert first[1][2] == "" and first[1][5] == ""       # no official English, no cue
    assert [r[1] for r in second] == ["wheatley"]
    assert second[0][4] == "[angry] Rendben."


# ---------------------------------------------------------------- apply
IN_ROWS = [
    (ea.key(MAIN), "administrator", "You are a killer.", "Maga gyilkos. Rendben.", MAIN, ""),
    (ea.key("[calm] Rendben."), "wheatley", "", "Rendben.", "[calm] Rendben.", ""),
    (ea.key("[proud] Elég."), "wheatley", "", "Elég.", "[proud] Elég.", ""),
]


def _write_in(root: Path) -> None:
    (root / "in").mkdir(parents=True)
    for i, rows in enumerate((IN_ROWS[:2], IN_ROWS[2:])):
        body = ["key\tspeaker\tenglish\thungarian\ttext_a\tcue"] + ["\t".join(r) for r in rows]
        (root / "in" / f"chunk_{i:03d}.tsv").write_text("\n".join(body) + "\n", encoding="utf-8")


def _write_out(root: Path, rows) -> None:
    (root / "out").mkdir(parents=True, exist_ok=True)
    (root / "out" / "chunk_000.tsv").write_text(
        "key\talt1\talt2\n" + "\n".join("\t".join(r) for r in rows) + "\n", encoding="utf-8")


def test_apply_writes_table_and_counts(tmp_path):
    _write_in(tmp_path)
    _write_out(tmp_path, [
        (ea.key(MAIN), ALT, "[proud][shouting] Maga gyilkos. [sad] Rendben."),          # ok
        (ea.key("[calm] Rendben."), "[sad] Rendben.", "[tired] Rendben."),             # both differ -> both valid
        (ea.key("[proud] Elég."), "[angry] Elég eszed van.", ""),                      # words changed -> rejected
    ])
    counts = ea.apply(tmp_path / "in", tmp_path, tmp_path / "table.tsv")
    assert counts == {"ok": 2, "partial": 0, "rejected": 1, "missing": 0}
    body = (tmp_path / "table.tsv").read_text(encoding="utf-8").split("\n")
    assert body[0].split("\t") == ["text_a", "alt1", "alt2"]
    rows = sorted(ln.split("\t") for ln in body[1:] if ln)
    assert len(rows) == 2
    assert rows[0] == [MAIN, ALT, "[proud][shouting] Maga gyilkos. [sad] Rendben."]
    assert rows[1] == ["[calm] Rendben.", "[sad] Rendben.", "[tired] Rendben."]
    # rejected.tsv names the bad alt and the text
    rej = (tmp_path / "rejected.tsv").read_text(encoding="utf-8").split("\n")
    assert rej[0].split("\t") == ["key", "text_a", "alt", "reason"]
    assert rej[1].split("\t")[1] == "[proud] Elég."
    assert rej[1].split("\t")[2] == "alt1"
    assert not list(tmp_path.glob("*.tmp"))


def test_apply_partial_keeps_one_alt(tmp_path):
    _write_in(tmp_path)
    _write_out(tmp_path, [
        (ea.key(MAIN), ALT, MAIN),                                    # alt2 == main -> dropped
        (ea.key("[calm] Rendben."), "[angry] Rendben.", "[sad] Rendben."),
        (ea.key("[proud] Elég."), "[angry] Rendben.", ""),            # words differ
    ])
    counts = ea.apply(tmp_path / "in", tmp_path, tmp_path / "table.tsv")
    assert counts == {"ok": 1, "partial": 1, "rejected": 1, "missing": 0}
    rows = sorted(ln.split("\t") for ln in (tmp_path / "table.tsv").read_text(encoding="utf-8").split("\n")[1:] if ln)
    partial = [r for r in rows if r[0] == MAIN][0]
    assert partial == [MAIN, ALT, ""]


def test_apply_missing_out_chunks_counted_missing(tmp_path):
    _write_in(tmp_path)
    _write_out(tmp_path, [(ea.key(MAIN), ALT, "")])
    counts = ea.apply(tmp_path / "in", tmp_path, tmp_path / "table.tsv")
    assert counts["ok"] == 0 and counts["partial"] == 1 and counts["missing"] == 2


def test_apply_is_atomic(tmp_path, monkeypatch):
    _write_in(tmp_path)
    _write_out(tmp_path, [(ea.key(MAIN), ALT, "")])
    table = tmp_path / "table.tsv"
    table.write_text("old\n", encoding="utf-8")

    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(ea.os, "replace", boom)
    with pytest.raises(OSError):
        ea.apply(tmp_path / "in", tmp_path, table)
    assert table.read_text(encoding="utf-8") == "old\n"        # the previous table survived


# ---------------------------------------------------------------- load_alts
def test_load_alts_missing_file(tmp_path):
    assert ea.load_alts(tmp_path / "nope.tsv") == {}


def test_load_alts_round_trip(tmp_path):
    table = tmp_path / "table.tsv"
    table.write_text("text_a\talt1\talt2\n[angry] X\t[upset] X\t\n[calm] Y\t[sad] Y\t[tired] Y\n", encoding="utf-8")
    assert ea.load_alts(table) == {"[angry] X": ("[upset] X", ""), "[calm] Y": ("[sad] Y", "[tired] Y")}
