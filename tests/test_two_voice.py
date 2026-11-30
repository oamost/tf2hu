"""Tests for the two-speaker Mann brothers path (README III.3, task iii7).

No GPU and no engine: the marker rewrite and the reference choice are pure, the
dry run never touches the engine, and the one engine-backed test injects the
fake ``run_sequence`` from ``tests.test_tts_batch``.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pipeline import two_voice  # noqa: E402
import run.tts_batch as batch  # noqa: E402
from test_tts_batch import (FakeEngine, env, forbidden, row,  # noqa: E402,F401
                            write_table)

TWO_VOICE_TEXT = ("<redmond> [worried][shouting] Varázslatok! Ne nyúljanak "
                  "hozzájuk! <blutarch> [angry][shouting] Ne higgyenek az "
                  "ostoba fivéremnek!")
SLOT_TEXT = ("<|speaker:0|> [worried][shouting] Varázslatok! Ne nyúljanak "
             "hozzájuk! <|speaker:1|> [angry][shouting] Ne higgyenek az "
             "ostoba fivéremnek!")
# what Drama 3 receives: every sentence carries its own tag group (pipeline.sentence_tags)
SENT_SLOT_TEXT = SLOT_TEXT.replace("Varázslatok! Ne", "Varázslatok! [worried][shouting] Ne")


def line(name, *, speaker, line_id, seconds=6.0, english="Kiss me.",
         tts_text="Csókolj meg!", category="speech", rule="tts"):
    """One lines-table row; ``row`` from tests.test_tts_batch with its own id."""
    item = row(name, seconds=seconds, english=english, tts_text=tts_text,
               speaker=speaker)
    item.update(id=line_id, category=category, rule=rule)
    return item


def mb(name, line_id="MB-0001", tts_text=TWO_VOICE_TEXT):
    return line(name, speaker="mann_brothers", line_id=line_id, seconds=7.087,
                english="Spells! Don't pick them up! Don't listen to my idiot "
                        "brother!", tts_text=tts_text)


def voices_table():
    """Two valid voices plus, per voice, excluded clips whose sha256(id) is lower."""
    return [
        line("r1", speaker="redmond", line_id="REDMO-0001", english="Grab the spells."),
        line("r2", speaker="redmond", line_id="REDMO-0040", english="I am sending you to hell."),
        line("r3", speaker="redmond", line_id="REDMO-0048", seconds=3.9,
             english="Too short to clone."),
        line("r4", speaker="redmond", line_id="REDMO-0059", seconds=10.1,
             english="Too long to clone."),
        line("r5", speaker="redmond", line_id="REDMO-0002",
             english="Subtitles by Valve"),
        line("r6", speaker="redmond", line_id="REDMO-0078", category="sfx",
             english="Wrong category."),
        line("b1", speaker="blutarch", line_id="BLUTA-0001", english="I win!"),
        line("b2", speaker="blutarch", line_id="BLUTA-0007", english="Get them to hell."),
        line("b3", speaker="blutarch", line_id="BLUTA-0038", seconds=3.9,
             english="Too short to clone."),
        line("b4", speaker="blutarch", line_id="BLUTA-0005", english="AHAHAHAHA"),
        line("b5", speaker="blutarch", line_id="BLUTA-0017", category="sfx",
             english="Wrong category."),
        line("b6", speaker="blutarch", line_id="BLUTA-0079",
             english="Subtitles by Valve"),
    ]


# ---------------------------------------------------------------------------
# Marker rewrite
# ---------------------------------------------------------------------------

def test_markers_become_slots_and_nothing_else_changes():
    assert two_voice.has_markers(TWO_VOICE_TEXT)
    assert two_voice.rewrite_markers(TWO_VOICE_TEXT) == SLOT_TEXT
    # tabs, spaces and the [tag] groups that follow each marker are untouched
    spaced = "<blutarch>\t[angry] [shouting] Ne higgyenek!  <redmond> Ne!"
    assert two_voice.rewrite_markers(spaced) == \
        "<|speaker:1|>\t[angry] [shouting] Ne higgyenek!  <|speaker:0|> Ne!"
    # one name only is still that voice's slot (the pair is always referenced)
    assert two_voice.rewrite_markers("<blutarch> Ne!") == "<|speaker:1|> Ne!"
    assert two_voice.slot_for("redmond") == 0 and two_voice.slot_for("blutarch") == 1
    # any other angle marker is left exactly as authored
    other = "<emphasis>Szia</emphasis> <narrator> Ne!"
    assert not two_voice.has_markers(other)
    assert two_voice.rewrite_markers(other) == other
    assert not two_voice.has_markers("")


def test_third_voice_uses_the_rows_own_slot(env):
    father = ("<blutarch> Most figyeljen rám, apám! <zepheniah> Szép munka volt, "
              "fiam. <blutarch> NEM!")
    # no clip of the third voice exists, so without a fallback it stays as authored
    assert two_voice.primary_name(father) == "blutarch"
    without_fallback = two_voice.rewrite_markers(father)
    assert "<zepheniah>" in without_fallback
    # inside a two-voice row it is read with the row's own slot
    assert two_voice.rewrite_markers(father, two_voice.slot_for("blutarch")) == \
        ("<|speaker:1|> Most figyeljen rám, apám! <|speaker:1|> Szép munka volt, "
         "fiam. <|speaker:1|> NEM!")

    write_table(env, voices_table() + [mb("mb1", tts_text=father)])
    engine = FakeEngine()
    assert batch.run(speaker="mann_brothers", run_sequence=engine) == 0
    request = engine.requests[0][0]
    assert request.problems() == [] and len(request.references) == 2
    assert request.text.startswith("<|speaker:1|> Most figyeljen")
    assert "<zepheniah>" not in request.text and "<blutarch>" not in request.text



    broken = "<redmond> Szia! <narrator> Ne!"
    write_table(env, voices_table() + [mb("mb1", tts_text=broken)])
    engine = FakeEngine()
    assert batch.run(speaker="mann_brothers", run_sequence=engine) == 0
    assert engine.calls == []
    rejected = batch.read_rows(env.state / "tts_rejected.tsv")
    assert [(item["id"], item["reason"]) for item in rejected] == \
        [("MB-0001", "unclosed scoped tag in the Hungarian")]


# ---------------------------------------------------------------------------
# Reference choice
# ---------------------------------------------------------------------------

def test_reference_choice_is_deterministic_and_from_the_right_speakers(env):
    table = voices_table()
    english = {item["path"]: item["english"] for item in table}
    for item in table:
        clip = env.input / item["path"]
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(b"clip:" + item["id"].encode())

    voices, reason = two_voice.select(table, english, env.input,
                                      batch.reference_decision)
    assert reason == "used"
    assert [voice.name for voice in voices] == ["redmond", "blutarch"]
    assert [voice.slot for voice in voices] == [0, 1]
    # lowest sha256(id) among the valid clips, not the alphabetically first one
    assert [voice.line_id for voice in voices] == ["REDMO-0040", "BLUTA-0007"]
    assert voices[0].audio_path == str(env.input / "sound/vo/r2.mp3")
    assert voices[1].text == "Get them to hell."

    # table order does not matter
    again, _ = two_voice.select(list(reversed(table)), english, env.input,
                               batch.reference_decision)
    assert [voice.line_id for voice in again] == [voice.line_id for voice in voices]

    # a missing voice means no pair at all, with the reason spelled out
    only_redmond = [item for item in table if item["speaker"] == "redmond"]
    assert two_voice.select(only_redmond, english, env.input,
                            batch.reference_decision) == \
        ((), "no blutarch reference")


# ---------------------------------------------------------------------------
# The runner: two references, dry run, stale rejection records
# ---------------------------------------------------------------------------

def test_mann_brothers_rows_get_slot_text_and_two_references(env):
    write_table(env, voices_table() + [
        mb("mb1"),
        mb("mb2", "MB-0002", tts_text="<blutarch> [angry] Ne szedjék fel!"),
    ])
    engine = FakeEngine()
    assert batch.run(speaker="mann_brothers", run_sequence=engine) == 0

    both, one = engine.requests[0]
    assert both.problems() == [] and len(both.references) == 2
    assert both.text == SENT_SLOT_TEXT
    assert [Path(item.audio_path).name for item in both.references] == \
        ["r2.mp3", "b2.mp3"]
    assert [item.text for item in both.references] == \
        ["I am sending you to hell.", "Get them to hell."]
    # one named voice keeps its own slot but still gets both references
    assert one.problems() == [] and len(one.references) == 2
    assert one.text == "<|speaker:1|> [angry] Ne szedjék fel!"

    assert (env.tts / "mann_brothers/mb1.wav").is_file()
    assert (env.tts / "mann_brothers/mb2.wav").is_file()

    refs = batch.read_rows(env.state / "refs/mann_brothers.tsv")
    assert [(item["path"], item["reason"]) for item in refs[:2]] == \
        [("sound/vo/r2.mp3", "slot0:redmond"), ("sound/vo/b2.mp3", "slot1:blutarch")]
    assert len(refs) == 4 and all(item["ref_used"] == "yes" for item in refs)
    lineage = batch.read_lineage(env.state / "lineage/mann_brothers/MB-0001.json")
    assert lineage["ref_used"] is True and lineage["accepted"] is True
    timing = batch.read_rows(env.state / "timing_report.tsv")
    assert [item["id"] for item in timing] == ["MB-0001", "MB-0002"]


def test_dry_run_has_no_rejections_and_drops_stale_records(env, capsys):
    write_table(env, voices_table() + [mb("mb1"), mb("mb2", "MB-0002")])
    stale = env.state / "tts_rejected.tsv"
    stale.write_text(
        "id\treason\nMB-0001\tunclosed scoped tag in the Hungarian\n"
        "MB-0002\tunclosed scoped tag in the Hungarian\n"
        "HEAVY-0009\tempty text\n", encoding="utf-8")

    assert batch.run(speaker="mann_brothers", dry_run=True,
                     run_sequence=forbidden) == 0
    printed = capsys.readouterr().out
    assert "rejected=0 pending=2" in printed and "no_ref=0" in printed
    assert not list((env.tts / "mann_brothers").glob("*.wav"))
    # rows that are rejected again stay, the two that just became valid go away
    remaining = {item["id"]: item["reason"]
                 for item in batch.read_rows(stale)}
    assert remaining == {"HEAVY-0009": "empty text"}
