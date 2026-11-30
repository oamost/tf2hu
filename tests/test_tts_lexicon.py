"""Tests for common.tts_lexicon (no real data)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import tts_lexicon as lx  # noqa: E402


def write(tmp_path, rows):
    p = tmp_path / "lex.tsv"
    p.write_text("word\tkind\ttts_forms\tstatus\tnote\n" + "".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")
    return lx.load(p)


def test_apply_uses_only_approved_respellings(tmp_path):
    entries = write(tmp_path, [("harminc", "respell", "harmints||harmincc", "approved", ""),
                               ("francba", "respell", "franc-ba", "candidate", ""),
                               ("szanitéc", "replace", "doki", "approved", "")])
    assert lx.apply("[angry] Harminc perc, francba! Szanitéc!", entries) == "[angry] Harmints perc, francba! Szanitéc!"


def test_apply_keeps_tags_and_is_a_no_op_without_entries():
    assert lx.apply("[harminc] Harminc!", []) == "[harminc] Harminc!"


def test_risky_words_whole_words_in_order(tmp_path):
    entries = write(tmp_path, [("harc", "watch", "", "candidate", ""), ("őrtorony", "respell", "őr-torony", "candidate", ""),
                               ("tánc", "respell", "", "rejected", "")])
    assert lx.risky_words("Őrtorony előttünk! Harc, harcos, tánc!", entries) == ["őrtorony", "harc"]


def test_load_missing_file(tmp_path):
    assert lx.load(tmp_path / "none.tsv") == []
