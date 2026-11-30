"""Tests for run.apply_review: the comment classifier, the tag variants and the low-band thinness measure (no GPU, no real data)."""

from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import apply_review as ar  # noqa: E402


@pytest.mark.parametrize("comment, action", [
    ("maradjon az eredeti angol", "keep_original"),
    ("az angol maradjon", "keep_original"),
    ("az eredeti angolt tartsuk meg", "keep_original"),
    ("maradjon az angol eredeti", "keep_original"),
    ("zsepágyús - f5 fallback", "drama3"),                        # F5 abolished (owner 2026-11-30)
    ("magyar legyen", "revert_keep"),
    ("drama 3-al kell újragenerálni", "drama3"),
    ("kiejtés hiba de próbáljuk meg drama 3-al újra", "drama3"),
    ("túl vékony a hangja - újra kell generálni", "drama3"),
    ("torz - újragenerálás", "drama3"),
    ("angolul van a magyar rvc-zett - javitandó", "drama3"),      # "angolul" is a complaint, not "keep the English"
    ("nem kiabál eléggé", "drama3_tags"),
    ("nincs elég érzelem - újragenerálni", "drama3_tags"),
    ("újra kell generálni több érzelemmel", "drama3_tags"),
    ("túl vékony a hang itt, ezt újra kell generálni vagy a tag-eket kell megvariálni", "drama3_tags"),
])
def test_classify(comment, action):
    assert ar.classify(comment) == action


def test_tag_variants_keep_the_words_and_change_the_direction():
    row = {"tts_text": "[angry][shouting] Bújjatok el, gyávák!"}
    variants = {ar.tag_variants(row, "nem kiabál eléggé", k) for k in range(3)}
    assert len(variants) == 3
    assert all("gyávák" in v.lower() for v in variants)
    assert any("[shouting]" in v for v in variants)


def test_low_band_share_tells_a_deep_voice_from_a_thin_one(tmp_path):
    def write(path, freq):
        t = np.arange(16000) / 16000
        data = (0.5 * np.sin(2 * np.pi * freq * t) * 32767).astype(np.int16)
        with wave.open(str(path), "wb") as fh:
            fh.setnchannels(1); fh.setsampwidth(2); fh.setframerate(16000); fh.writeframes(data.tobytes())
    write(tmp_path / "deep.wav", 150)
    write(tmp_path / "thin.wav", 1200)
    seconds, deep = ar.wav_stats(tmp_path / "deep.wav")
    _, thin = ar.wav_stats(tmp_path / "thin.wav")
    assert seconds == pytest.approx(1.0)
    assert deep > 0.9 and thin < 0.05


def test_drop_looping_keeps_plausible_takes_only():
    cands = [{"file": "d3_a61.wav", "ratio": 2.01}, {"file": "d3_a62.wav", "ratio": 1.12}, {"file": "d3_a63.wav", "ratio": 3.65}]
    kept = ar.drop_looping(cands, orig=5.83)
    assert [c["file"] for c in kept] == ["d3_a62.wav"]


def test_drop_looping_keeps_the_least_bad_when_every_take_loops():
    cands = [{"file": "d3_a61.wav", "ratio": 2.4}, {"file": "d3_a62.wav", "ratio": 1.9}]
    assert ar.drop_looping(cands, orig=6.07) == cands


def test_drop_looping_ignores_sub_second_lines():
    cands = [{"file": "d3_a61.wav", "ratio": 2.41}, {"file": "d3_a62.wav", "ratio": 1.26}]
    assert ar.drop_looping(cands, orig=0.71) == cands


def test_work_ids_honours_apply_only_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(ar, "planned", lambda speaker: {"drama3": [("WHEAT-0001", "újra"), ("WHEAT-0002", "újra")],
                                                        "keep_original": [("WHEAT-0003", "maradjon az angol")]})
    assert [i for i, _, _ in ar.work_ids("wheatley", ("drama3", "keep_original"))] == ["WHEAT-0001", "WHEAT-0002", "WHEAT-0003"]
    ids = tmp_path / "ids.txt"
    ids.write_text("WHEAT-0002\n\n", encoding="utf-8")
    monkeypatch.setenv("APPLY_ONLY_IDS", str(ids))
    assert ar.work_ids("wheatley", ("drama3", "keep_original")) == [("WHEAT-0002", "újra", "drama3")]


def test_snapshot_rejected_captures_the_current_take(tmp_path):
    """The rejected take is copied to _takes/review/ up front; an existing snapshot is never overwritten."""
    path_text = "sound/vo/medic/medic_x.mp3"
    wav = ar.output_path("medic", path_text, tmp_path)
    wav.parent.mkdir(parents=True)
    wav.write_bytes(b"rejected take bytes")
    lines = {"MEDIC-0001": {"path": path_text}}
    items = [("MEDIC-0001", "újra kell generálni", "drama3")]
    assert ar.snapshot_rejected("medic", lines, items, tts_root=tmp_path) == 1
    name = f"medic_x.rejected.wav" if ar.ROUND == 1 else f"medic_x.rejected_r{ar.ROUND}.wav"
    marker = wav.parent / "_takes" / "review" / name
    assert marker.read_bytes() == b"rejected take bytes"
    wav.write_bytes(b"replaced by a candidate")
    assert ar.snapshot_rejected("medic", lines, items, tts_root=tmp_path) == 0
    assert marker.read_bytes() == b"rejected take bytes"
    assert ar.snapshot_rejected("medic", {}, items, tts_root=tmp_path) == 0  # unknown id: skipped


def test_drama3_items_adds_the_forced_f5_clips(tmp_path, monkeypatch):
    """A "f5 fallback" clip still needs Drama 3 candidates when every F5 seed mis-says the line (APPLY_ALSO_D3)."""
    monkeypatch.setattr(ar, "planned", lambda speaker: {"drama3": [("WHEAT-0001", "2x")],
                                                        "f5": [("WHEAT-0215", "újra kell generálni - f5 fallback")]})
    monkeypatch.setattr(ar, "lines_of", lambda speaker: {"WHEAT-0001": {"rule": "tts"}, "WHEAT-0215": {"rule": "tts"}})
    assert [i for i, _, _ in ar.drama3_items("wheatley")] == ["WHEAT-0001"]
    ids = tmp_path / "d3.txt"
    ids.write_text("WHEAT-0215\n\n", encoding="utf-8")
    monkeypatch.setenv("APPLY_ALSO_D3", str(ids))
    assert [i for i, _, _ in ar.drama3_items("wheatley")] == ["WHEAT-0001", "WHEAT-0215"]


@pytest.mark.parametrize("text, expected", [
    ("Haha!", True), ("Hú hú!", True), ("Nyááh!", True), ("Ha ha ha!", True), ("Uhh!", True),
    ("Hahaha!", True), ("Jaj!", True), ("", False), ("Nem!", False), ("Tolja!", False),
    ("Caputus crepitus!", False), ("Ja, ja, ja!", False), ("Hé!", False), ("Ho-ho! A térdemet csapkodom!", False),
])
def test_is_interjection(text, expected):
    assert ar.is_interjection(text) is expected


def test_suggest_keep_row_only_tts_or_rvc_only_rows():
    assert ar.suggest_keep_row({"rule": "rvc_only", "category": "nonspeech", "hungarian": ""})
    assert ar.suggest_keep_row({"rule": "tts", "category": "speech", "hungarian": "Haha!"})
    assert not ar.suggest_keep_row({"rule": "tts", "category": "speech", "hungarian": "Siker!"})
    assert not ar.suggest_keep_row({"rule": "copy", "category": "nonspeech", "hungarian": ""})


def test_set_rule_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(ar.paths, "STATE", tmp_path)
    (tmp_path / "lines.tsv").write_text("speaker\tpath\tid\ttags\tcategory\trule\n"
                                        "heavy\ta.mp3\tH-1\t[laughing]\tnonspeech\trvc_only\n"
                                        "heavy\tb.mp3\tH-2\t\tspeech\ttts\n", encoding="utf-8")
    assert ar._set_rule({"a.mp3": "copy"}, keep=True) == 1
    text = (tmp_path / "lines.tsv").read_text(encoding="utf-8")
    assert "[EN] [laughing]\tnonspeech\tcopy" in text and "b.mp3\tH-2\t\tspeech\ttts" in text
    assert ar._set_rule({"a.mp3": "rvc_only"}, keep=False) == 1
    assert "a.mp3\tH-1\t[laughing]\tnonspeech\trvc_only" in (tmp_path / "lines.tsv").read_text(encoding="utf-8")


@pytest.mark.parametrize("tags, comment, action", [
    ('["érzelemszegény"]', "", "drama3_tags"),
    ('["kiejtés"]', "", "drama3"),
    ('["érzelemszegény", "levágott szóvég"]', "", "drama3"),
    ('["magyar legyen"]', "", "revert_keep"),
    ('[]', "maradjon az eredeti angol", "keep_original"),
])
def test_classify_v2_tags(tags, comment, action):
    assert ar.classify(comment, tags) == action


def test_suggested_keeps_come_from_the_mapping_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(ar.paths, "STATE", tmp_path)
    keep = tmp_path / "keep.tsv"
    keep.write_text("path\tspeaker\tid\tnote\n"
                    "a.mp3\theavy\tH-1\tmachine suggestion (owner pattern), not yet confirmed\n"
                    "b.mp3\theavy\tH-2\towner review: the English original stays\n", encoding="utf-8")
    monkeypatch.setattr(ar, "KEEP_FILE", keep)
    (tmp_path / "lines.tsv").write_text("speaker\tpath\tid\ttags\tcategory\trule\n"
                                        "heavy\ta.mp3\tH-1\t[EN]\tspeech\tcopy\n"
                                        "heavy\tb.mp3\tH-2\t[EN]\tspeech\tcopy\n", encoding="utf-8")
    assert ar.suggested_keeps(None, "heavy") == {"H-1"}


def test_needs_reword_only_second_failures_without_three_variants():
    items = [("A", "", "drama3"), ("B", "", "drama3"), ("C", "", "drama3_tags"), ("D", "", "drama3")]
    rounds = {"B": 1, "C": 2, "D": 1}
    overrides = {"D": {"variants": ["x", "y", "z"]}, "C": {"variants": ["x"]}}
    assert ar.needs_reword(items, rounds, overrides) == ["B", "C"]
    assert ar.needs_reword([("E", "", "drama3_tags")], {}, {}) == ["E"]   # flat emotion: LLM tag variants from round 1


def test_chosen_label_and_ranked_candidates():
    assert ar.chosen_label('["változat:B"]') == "B"
    assert ar.chosen_label(["kiejtés"]) is None
    assert [c["file"] for c in ar.ranked_candidates({"all": [{"file": "a"}, {"file": "b"}, {"file": "c"}, {"file": "d"}]})] == ["a", "b", "c"]
