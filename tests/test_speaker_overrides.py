"""Tests for the owner speaker overrides (mapping/speaker_overrides.tsv).

The Bombinomicon lines in sound/vo/halloween_merasmus/sf12_bcon_* were dubbed
with the Merasmus model; the owner rejected all of them and asked for the
speaker to become "bombinomicon".  The override table must survive a rebuild of
state/lines.tsv, so mapping.roster.classify() has to consult it.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from mapping.roster import classify  # noqa: E402

OVERRIDES = REPO / "mapping" / "speaker_overrides.tsv"
EXPECTED_ROWS = 72
EXPECTED_SPEAKER = "bombinomicon"


def load_rows() -> list[tuple[str, str, str]]:
    lines = OVERRIDES.read_text(encoding="utf-8").splitlines()
    assert lines[0].split("\t") == ["path", "speaker", "note"], lines[0]
    rows: list[tuple[str, str, str]] = []
    for line in lines[1:]:
        if not line.strip():
            continue
        parts = line.split("\t")
        assert len(parts) == 3, parts
        rows.append((parts[0], parts[1], parts[2]))
    return rows


def test_table_has_exactly_72_unique_bombinomicon_rows() -> None:
    rows = load_rows()
    assert len(rows) == EXPECTED_ROWS
    paths = [r[0] for r in rows]
    assert len(set(paths)) == EXPECTED_ROWS
    assert all(r[1] == EXPECTED_SPEAKER for r in rows)
    assert paths == sorted(paths), "table is sorted by path"


def test_classify_relative_bcon_path_is_bombinomicon() -> None:
    assert classify("halloween_merasmus/sf12_bcon_headbomb01.mp3") == EXPECTED_SPEAKER


def test_classify_first_and_last_table_path_is_bombinomicon() -> None:
    rows = load_rows()
    first, last = rows[0][0], rows[-1][0]
    for path in (first, last):
        assert classify(path) == EXPECTED_SPEAKER, path


def test_classify_handles_prefixed_and_dot_slash_keys() -> None:
    rows = load_rows()
    plain = rows[0][0]
    for variant in ("./" + plain, "sound/vo/" + plain, "./sound/vo/" + plain):
        assert classify(variant) == EXPECTED_SPEAKER, variant


def test_plain_merasmus_path_stays_merasmus() -> None:
    assert classify("halloween_merasmus/sf12_magicwords11.mp3") == "merasmus"


def test_other_speakers_are_untouched() -> None:
    assert classify("medic_activatecharge01.mp3") == "medic"
    assert classify("halloween_merasmus/sf12_magicwords11.mp3") == "merasmus"
    assert classify("announcer_alert.mp3") == "administrator"
