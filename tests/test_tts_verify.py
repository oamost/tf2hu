"""Tests for run.tts_verify (README III.4/P.3). No GPU: the transcriber is injected.

Every test rewrites ``paths.STATE``/``paths.TTS`` into a temporary tree and
passes a fake batch transcriber (a list of WAV paths -> a list of texts), so the
Whisper model is never loaded here -- only the normalisation, the error metric,
the verdicts and the retake bookkeeping are under test.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import paths  # noqa: E402
import run.tts_verify as verify  # noqa: E402

HEADER = ("speaker", "path", "id", "hungarian", "tags", "original_duration_sec",
          "timing_risk", "tts_text", "category", "rule", "english")


# ---------------------------------------------------------------------------
# Synthetic tables, clips and the fake transcriber
# ---------------------------------------------------------------------------

@pytest.fixture
def env(tmp_path, monkeypatch):
    state, tts = tmp_path / "state", tmp_path / "tts"
    state.mkdir()
    tts.mkdir()
    monkeypatch.setattr(paths, "STATE", state)
    monkeypatch.setattr(paths, "TTS", tts)
    return SimpleNamespace(state=state, tts=tts)


def row(name, *, hungarian="Csókolj meg!", speaker="heavy", rule="tts",
        category="speech"):
    return {"speaker": speaker, "path": f"sound/vo/{name}.mp3",
            "id": f"HEAVY-{name.upper()}", "hungarian": hungarian,
            "tags": "[excited]", "original_duration_sec": "1.000",
            "timing_risk": "LOW", "tts_text": f"[excited] {hungarian}",
            "category": category, "rule": rule, "english": "Kiss me."}


def write_table(env, rows, name="lines.tsv"):
    target = env.state / name
    with target.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(HEADER), delimiter="\t",
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows([{key: item.get(key, "") for key in HEADER}
                          for item in rows])
    return target


def write_clips(env, rows, speaker="heavy"):
    """Create the generated wavs at ``tts/<speaker>/<stem>.wav``."""
    made = []
    for item in rows:
        clip = paths.TTS / speaker / (item["path"].rsplit("/", 1)[-1]
                                      .replace(".mp3", ".wav"))
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(b"RIFF" + item["id"].encode())
        made.append(clip)
    return made


class FakeTranscriber:
    """Answers per file stem and records every batch it was asked to read."""

    def __init__(self, texts):
        self.texts = dict(texts)
        self.calls = []

    def __call__(self, clips):
        clips = list(clips)
        self.calls.append([Path(clip).name for clip in clips])
        return [self.texts.get(Path(clip).stem, "") for clip in clips]


def verify_rows(env, speaker="heavy"):
    table = env.state / "tts_verify" / f"{speaker}.tsv"
    with table.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

def test_normalise_drops_tags_and_keeps_accents():
    assert verify.normalise("[excited] Csókolj meg!") == "csókolj meg"
    assert verify.normalise("<redmond> Szia!") == "szia"
    assert verify.normalise("ÁRVÍZTŰRŐ tükörfúrógép") == "árvíztűrő tükörfúrógép"
    # accents are part of the word: no folding
    assert verify.normalise("méltó") != verify.normalise("melto")


def test_normalise_punctuation_breaks_words_and_collapses_space():
    assert verify.normalise("Nézzétek,  hogy futnak—a picik!") == \
        "nézzétek hogy futnak a picik"
    assert verify.normalise("  Ha   ha!\n") == "ha ha"
    assert verify.normalise("") == ""


def test_normalise_is_nfc_and_tags_only_is_empty():
    decomposed = "Cso\u0301kolj meg!"           # o + combining acute
    assert verify.normalise(decomposed) == "csókolj meg"
    assert verify.normalise("[angry] <scoped>") == ""
    assert verify.normalise(None) == ""


# ---------------------------------------------------------------------------
# WER / CER
# ---------------------------------------------------------------------------

def test_edit_distance_basics():
    assert verify.edit_distance("abcd", "abcd") == 0
    assert verify.edit_distance("abcd", "abxd") == 1
    assert verify.edit_distance("abcd", "abc") == 1
    assert verify.edit_distance("", "abc") == 3
    assert verify.edit_distance(["a", "b"], ["b", "a"]) == 2


def test_word_error_rate_and_word_order():
    reference = "nézzétek hogy futnak a picik"          # five words
    assert verify.evaluate(reference, reference)["wer"] == 0.0
    # one substitution out of five words
    result = verify.evaluate(reference, "nézzétek hogy futnak a picik óriás")
    assert result["metric"] == "wer" and result["wer"] == pytest.approx(1 / 5)
    # insertion + deletion count as two edits
    assert verify.evaluate("a b c d", "a x c y")["wer"] == pytest.approx(0.5)


def test_empty_hypothesis_and_empty_reference():
    filled = verify.evaluate("nem vagy méltó ellenfél", "")
    assert filled["metric"] == "wer" and filled["wer"] == 1.0 and \
        filled["verdict"] == "bad"
    empty = verify.evaluate("", "")
    assert empty["metric"] == "cer" and empty["wer"] == 0.0 and \
        empty["verdict"] == "ok"
    tags_only = verify.evaluate("[angry] <x>", "valami")
    assert tags_only["metric"] == "cer" and tags_only["wer"] == 1.0


def test_short_reference_uses_cer_and_counts_accents():
    result = verify.evaluate("Csókolj meg!", "csokolj meg")
    assert result["metric"] == "cer"
    assert 0.0 < result["wer"] < 1.0        # the accent is one character edit
    clean = verify.evaluate("Csókolj meg!", "csókolj meg")
    assert clean["metric"] == "cer" and clean["wer"] == 0.0


def test_verdict_sits_on_the_threshold():
    reference, hypothesis = "a b c d", "a b c x"      # error 0.25
    assert verify.evaluate(reference, hypothesis, 0.25)["verdict"] == "ok"
    assert verify.evaluate(reference, hypothesis, 0.24)["verdict"] == "bad"
    assert verify.evaluate(reference, reference, 0.0)["verdict"] == "ok"


# ---------------------------------------------------------------------------
# The run: table, summary, selection, limit
# ---------------------------------------------------------------------------

def test_run_writes_the_verify_table_and_summary(env, capsys):
    rows = [row("good"), row("bad", hungarian="Nem vagy méltó ellenfél!")]
    lines = write_table(env, rows)
    write_clips(env, rows)
    transcriber = FakeTranscriber({
        "good": "csókolj meg",
        "bad": "nem vagy"})

    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber) == 0
    table = env.state / "tts_verify" / "heavy.tsv"
    with table.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        assert tuple(reader.fieldnames) == verify.COLUMNS
        scored = {item["id"]: item for item in reader}
    good, bad = scored["HEAVY-GOOD"], scored["HEAVY-BAD"]
    assert (good["verdict"], good["attempt"], good["metric"]) == ("ok", "0", "cer")
    assert good["ref_text"] == "csókolj meg" and good["hyp_text"] == "csókolj meg"
    assert bad["metric"] == "wer" and bad["verdict"] == "bad"
    assert bad["wer"] == "0.5000"      # two of four words lost
    assert bad["path"].endswith("bad.wav")
    printed = capsys.readouterr().out
    assert "clips=2 ok=1 bad=1" in printed and "mean_wer=" in printed
    assert "bad: HEAVY-BAD(0.500)" in printed


def test_rows_with_another_rule_are_not_touched(env):
    rows = [row("keep"), row("copy", rule="copy"), row("other", speaker="scout")]
    lines = write_table(env, rows)
    write_clips(env, rows)
    write_clips(env, rows, speaker="scout")
    transcriber = FakeTranscriber({"keep": "csókolj meg"})

    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber) == 0
    assert transcriber.calls == [["keep.wav"]]
    assert [item["id"] for item in verify_rows(env)] == ["HEAVY-KEEP"]


def test_missing_clips_are_counted_and_limit_applies_to_existing(env, capsys):
    rows = [row("a"), row("b"), row("c")]
    lines = write_table(env, rows)
    write_clips(env, rows[:1])                       # only a.wav exists
    transcriber = FakeTranscriber({"a": "csókolj meg"})

    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber,
                      limit=1) == 0
    assert transcriber.calls == [["a.wav"]]
    assert "clips=1" in capsys.readouterr().out
    # no clip at all: nothing is read, nothing is written
    assert verify.run(speaker="heavy", lines=lines,
                      transcribe=transcriber, limit=0) == 0
    assert len(verify_rows(env)) == 1


def test_run_never_imports_torch(env):
    rows = [row("a")]
    lines = write_table(env, rows)
    write_clips(env, rows)
    assert "torch" not in sys.modules
    assert verify.run(speaker="heavy", lines=lines,
                      transcribe=FakeTranscriber({"a": "csókolj meg"})) == 0
    assert "torch" not in sys.modules


# ---------------------------------------------------------------------------
# Retakes: attempt counter, retry file, failed list
# ---------------------------------------------------------------------------

def test_attempt_counter_is_highest_seen_plus_one():
    assert verify.next_attempt([]) == 0
    assert verify.next_attempt([{"attempt": "0"}, {"attempt": "2"}]) == 3
    assert verify.next_attempt([{"attempt": ""}, {"attempt": "junk"}]) == 0


def test_retry_file_lists_bad_ids_and_advances_attempt(env, tmp_path, capsys):
    rows = [row("good"), row("bad", hungarian="Nem vagy méltó ellenfél!")]
    lines = write_table(env, rows)
    write_clips(env, rows)
    transcriber = FakeTranscriber({"good": "csókolj meg",
                                   "bad": "nem vagy"})
    retry = tmp_path / "retry.txt"

    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber,
                      emit_retry=retry) == 0
    assert retry.read_text(encoding="utf-8") == "HEAVY-BAD\n"
    assert "retry=1 next_attempt=1" in capsys.readouterr().out
    assert not (env.state / "tts_failed.tsv").exists()

    # a re-verified clip keeps its history and moves to the next take number
    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber,
                      emit_retry=retry) == 0
    attempts = sorted(item["attempt"] for item in verify_rows(env))
    assert attempts == ["0", "0", "1", "1"]
    assert retry.read_text(encoding="utf-8") == "HEAVY-BAD\n"
    assert "attempt=1" in capsys.readouterr().out


def test_ok_ids_are_never_retried(env, tmp_path):
    rows = [row("good")]
    lines = write_table(env, rows)
    write_clips(env, rows)
    retry = tmp_path / "retry.txt"
    assert verify.run(speaker="heavy", lines=lines, emit_retry=retry,
                      transcribe=FakeTranscriber({"good": "csókolj meg"})) == 0
    assert retry.read_text(encoding="utf-8") == ""


def test_failed_list_after_max_attempts_keeps_best_error(env, tmp_path):
    rows = [row("bad", hungarian="Nem vagy méltó ellenfél!")]
    lines = write_table(env, rows)
    write_clips(env, rows)
    table = env.state / "tts_verify" / "heavy.tsv"
    table.parent.mkdir(parents=True)
    with table.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(verify.COLUMNS)
        # an earlier, better take that was still too wrong: error 0.5
        writer.writerow(("HEAVY-BAD", "tts/heavy/bad.wav",
                         "nem vagy méltó ellenfél", "nem vagy méltó", "0.5000",
                         "wer", "bad", "2"))
    retry = tmp_path / "retry.txt"
    transcriber = FakeTranscriber({"bad": "teljesen más szöveg itt"})

    assert verify.run(speaker="heavy", lines=lines, max_attempts=3,
                      emit_retry=retry, transcribe=transcriber) == 0
    assert retry.read_text(encoding="utf-8") == ""
    with (env.state / "tts_failed.tsv").open(encoding="utf-8", newline="") as stream:
        failed = list(csv.DictReader(stream, delimiter="\t"))
    assert len(failed) == 1
    assert tuple(failed[0]) == verify.FAILED_COLUMNS
    assert failed[0]["speaker"] == "heavy" and failed[0]["id"] == "HEAVY-BAD"
    assert failed[0]["best_wer"] == "0.5000"     # the earlier take was better
    # the bad clip stays where it is: nothing is deleted
    assert (env.tts / "heavy" / "bad.wav").is_file()


def test_cli_rejects_bad_input_without_touching_the_gpu(tmp_path):
    with pytest.raises(SystemExit):
        verify.main(["--speaker", "Heavy"])
    with pytest.raises(SystemExit):
        verify.main(["--speaker", "heavy", "--max-attempts", "0"])
    with pytest.raises(SystemExit):
        verify.main(["--speaker", "heavy", "--lines", str(tmp_path / "no.tsv")])
    assert "torch" not in sys.modules
