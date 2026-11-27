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

from common import paths  # noqa: E402
import run.tts_verify as verify  # noqa: E402

HEADER = ("speaker", "path", "id", "hungarian", "tags", "original_duration_sec",
          "timing_risk", "tts_text", "category", "rule", "english")
OLD_COLUMNS = ("id", "path", "ref_text", "hyp_text", "wer", "metric", "verdict",
               "attempt")       # a table written before the length-aware limits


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


def write_history(env, rows, speaker="heavy"):
    """Write the verify table as an earlier run would have left it."""
    table = env.state / "tts_verify" / f"{speaker}.tsv"
    table.parent.mkdir(parents=True, exist_ok=True)
    with table.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(verify.COLUMNS)
        writer.writerows(rows)
    return table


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


# ---------------------------------------------------------------------------
# Length-aware limits
# ---------------------------------------------------------------------------

def test_limit_for_buckets():
    one = verify.limit_for(1)
    assert (one.metric, one.wer, one.cer) == ("cer", None, 0.20)
    assert verify.limit_for(0) == one          # a tag-only reference is a 1-word case
    assert one.label() == "0.20"
    for words in (2, 3):
        limits = verify.limit_for(words)
        assert (limits.metric, limits.wer, limits.cer) == ("wer", 0.34, None)
        assert limits.label() == "0.34"
    for words in (4, 8):
        limits = verify.limit_for(words)
        assert (limits.metric, limits.wer, limits.cer) == ("wer", 0.25, None)
        assert limits.label() == "0.25"
    for words in (9, 20):
        limits = verify.limit_for(words)
        assert (limits.metric, limits.wer, limits.cer) == ("wer+cer", 0.20, 0.15)
        assert limits.label() == "0.20/0.15"


def test_single_word_reference_is_exact_or_cer_020():
    result = verify.evaluate("Hello!", "hello")
    assert (result["metric"], result["wer"], result["verdict"]) == ("cer", 0.0, "ok")
    assert result["limit"] == "0.20"
    assert verify.evaluate("Hello!", "helloo")["verdict"] == "ok"      # 1/5 = 0.20
    assert verify.evaluate("Hello!", "hellooo")["verdict"] == "bad"    # 2/5 = 0.40
    assert verify.evaluate("Csókolj", "csokolj")["verdict"] == "ok"    # a lost accent


def test_short_and_medium_references_use_wer():
    assert verify.evaluate("Csókolj meg!", "csókolj meg")["metric"] == "wer"
    # 2-3 words: the loosest limit, 0.34
    assert verify.evaluate("nem vagy méltó", "nem vagy más")["verdict"] == "ok"
    assert verify.evaluate("nem vagy méltó", "nem")["verdict"] == "bad"     # 0.667
    # 4-8 words: 0.25, inclusive
    assert verify.evaluate("a b c d", "a b c x")["verdict"] == "ok"
    assert verify.evaluate("a b c d", "a b x x")["verdict"] == "bad"


NINE = "alma korte szilva barack meggy cseresznye dinnye szolo málna"   # 9 words, 52 chars


def test_long_reference_needs_both_limits():
    exact = verify.evaluate(NINE, NINE)
    assert (exact["metric"], exact["limit"], exact["verdict"]) == \
        ("wer+cer", "0.20/0.15", "ok")
    assert exact["wer"] == 0.0
    # a dropped long word: WER 1/9 is fine, but the 10 lost characters are CER 10/52
    dropped = verify.evaluate(
        NINE, "alma korte szilva barack meggy dinnye szolo málna")
    assert dropped["verdict"] == "bad"
    assert dropped["wer"] == pytest.approx((10 / 52) / 0.15)   # the CER side wins
    # two short words swapped out: CER 2/54 is fine, but WER 2/9 is not
    short = "aa bb cc dddddddd eeeeeeee ffffffff gggggggg hhhhhhhh iiiiiiii"
    word_side = verify.evaluate(
        short, short.replace("aa", "xx", 1).replace("bb", "yy", 1))
    assert word_side["verdict"] == "bad"
    assert word_side["wer"] == pytest.approx((2 / 9) / 0.20)   # the WER side wins
    # one substitution on the long line stays within both limits
    assert verify.evaluate(
        NINE, "körte korte szilva barack meggy cseresznye dinnye szolo málna"
    )["verdict"] == "ok"


def test_explicit_threshold_overrides_every_length():
    substituted = "körte korte szilva barack meggy cseresznye dinnye szolo málna"
    assert verify.evaluate(NINE, substituted)["limit"] == "0.20/0.15"
    flat = verify.evaluate(NINE, substituted, 0.05)
    assert (flat["metric"], flat["limit"], flat["verdict"]) == ("wer", "0.05", "bad")
    assert flat["wer"] == pytest.approx(1 / 9)
    # a short reference keeps the old CER measurement under an explicit limit
    short = verify.evaluate("Csókolj meg!", "csokolj meg", 0.4)
    assert (short["metric"], short["limit"], short["verdict"]) == ("cer", "0.40", "ok")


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
    assert (good["verdict"], good["attempt"], good["metric"]) == ("ok", "0", "wer")
    assert good["limit"] == "0.34"     # two words: the short-reference bucket
    assert good["ref_text"] == "csókolj meg" and good["hyp_text"] == "csókolj meg"
    assert bad["metric"] == "wer" and bad["verdict"] == "bad"
    assert bad["wer"] == "0.5000"      # two of four words lost
    assert bad["limit"] == "0.25" and bad["swapped"] == "0"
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
        writer.writerow(OLD_COLUMNS)          # a table from before this change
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
        verify.main(["--speaker", "heavy", "--threshold", "-1"])
    with pytest.raises(SystemExit):
        verify.main(["--speaker", "heavy", "--lines", str(tmp_path / "no.tsv")])
    assert "torch" not in sys.modules


def test_cli_threshold_override_reaches_the_run(env):
    rows = [row("bad", hungarian="Nem vagy méltó ellenfél!")]
    lines = write_table(env, rows)
    write_clips(env, rows)
    fake = FakeTranscriber({"bad": "nem vagy méltó"})       # 0.25 of four words
    assert verify.main(["--speaker", "heavy", "--lines", str(lines),
                        "--threshold", "0.2"], transcribe=fake) == 0
    scored = verify_rows(env)[0]
    assert (scored["limit"], scored["verdict"]) == ("0.20", "bad")


# ---------------------------------------------------------------------------
# Old tables (written with fewer columns) still load
# ---------------------------------------------------------------------------

def test_old_table_without_new_columns_still_loads(env):
    rows = [row("bad", hungarian="Nem vagy méltó ellenfél!")]
    lines = write_table(env, rows)
    write_clips(env, rows)
    table = env.state / "tts_verify" / "heavy.tsv"
    table.parent.mkdir(parents=True)
    with table.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(OLD_COLUMNS)
        writer.writerow(("HEAVY-BAD", "tts/heavy/bad.wav", "nem vagy méltó ellenfél",
                         "nem vagy méltó", "0.5000", "wer", "bad", "0"))
    transcriber = FakeTranscriber({"bad": "nem vagy méltó ellenfél"})

    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber) == 0
    with table.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        assert tuple(reader.fieldnames) == verify.COLUMNS
        old, new = list(reader)
    assert (old["id"], old["wer"], old["attempt"]) == ("HEAVY-BAD", "0.5000", "0")
    assert (old["limit"], old["swapped"]) == ("", "")        # padded, not invented
    assert (new["attempt"], new["limit"], new["verdict"]) == ("1", "0.25", "ok")


# ---------------------------------------------------------------------------
# Keep the best take: a worse retake never stays the final file
# ---------------------------------------------------------------------------

def history_row(clip, error, attempt=0, verdict="bad"):
    return ("HEAVY-BAD", str(clip), "nem vagy méltó ellenfél", "nem vagy méltó",
            f"{error:.4f}", "wer", verdict, str(attempt), "0.25", "0")


def test_worse_retake_is_replaced_by_the_best_earlier_take(env):
    rows = [row("bad", hungarian="Nem vagy méltó ellenfél!")]        # four words
    lines = write_table(env, rows)
    final = write_clips(env, rows)[0]
    final.write_bytes(b"RIFF-worse-retake")
    takes = final.parent / "_takes"
    takes.mkdir()
    earlier = takes / "bad.attempt0.wav"
    earlier.write_bytes(b"RIFF-better-take")
    write_history(env, [history_row(final, 0.25, 0, "ok")])
    transcriber = FakeTranscriber({"bad": "nem vagy"})               # 0.5 of 4 words

    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber) == 0
    newest = verify_rows(env)[-1]
    # the row now describes the take that is the final file again (the earlier, better one)
    assert (newest["attempt"], newest["wer"], newest["swapped"], newest["verdict"]) == (
        "1", "0.2500", "1", "ok")
    assert final.read_bytes() == b"RIFF-better-take"      # the best take is the final file
    assert (takes / "bad.attempt1.wav").read_bytes() == b"RIFF-worse-retake"
    assert not earlier.exists()

    # a second pass measures the restored take; it must not swap anything again
    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber) == 0
    assert verify_rows(env)[-1]["swapped"] == "0"
    assert final.read_bytes() == b"RIFF-better-take"
    assert sorted(path.name for path in takes.iterdir()) == ["bad.attempt1.wav"]


def test_better_retake_is_kept(env):
    rows = [row("bad", hungarian="Nem vagy méltó ellenfél!")]
    lines = write_table(env, rows)
    final = write_clips(env, rows)[0]
    final.write_bytes(b"RIFF-better-retake")
    write_history(env, [history_row(final, 0.75, 0)])
    transcriber = FakeTranscriber({"bad": "nem vagy méltó ellenfél"})   # 0.0

    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber) == 0
    newest = verify_rows(env)[-1]
    assert (newest["attempt"], newest["verdict"], newest["swapped"]) == ("1", "ok", "0")
    assert final.read_bytes() == b"RIFF-better-retake"
    assert not (final.parent / "_takes").exists()


def test_emit_only_reads_the_table_and_transcribes_nothing(tmp_path, capsys):
    """The retry list must come from the newest verdicts already in the table (iii8 follow-up)."""
    import csv
    import run.tts_verify as tv
    state = tmp_path / "state"
    (state / "tts_verify").mkdir(parents=True)
    header = list(tv.COLUMNS)
    rows = [
        {"id": "H-1", "verdict": "bad", "attempt": "0", "wer": "0.9"},
        {"id": "H-2", "verdict": "ok", "attempt": "0", "wer": "0.0"},
        {"id": "H-3", "verdict": "bad", "attempt": "0", "wer": "0.8"},
        {"id": "H-3", "verdict": "ok", "attempt": "1", "wer": "0.1"},   # fixed by a retake
        {"id": "H-4", "verdict": "bad", "attempt": "2", "wer": "0.7"},  # exhausted at max 2
    ]
    with open(state / "tts_verify" / "heavy.tsv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        for r in rows:
            full = {c: "" for c in header}
            full.update(r)
            w.writerow([full[c] for c in header])
    lines = tmp_path / "lines.tsv"
    lines.write_text("speaker\tpath\tid\thungarian\ttags\toriginal_duration_sec\ttiming_risk\ttts_text\tcategory\trule\n", encoding="utf-8")
    out = tmp_path / "retry.txt"

    def boom(_paths):
        raise AssertionError("must not transcribe in --emit-only mode")

    assert tv.run(speaker="heavy", lines=lines, state_root=state, tts_root=tmp_path / "tts",
                  max_attempts=2, emit_retry=out, emit_only=True, transcribe=boom) == 0
    assert out.read_text().split() == ["H-1"]  # H-2 ok, H-3 fixed, H-4 exhausted
    assert "H-4" in (state / "tts_failed.tsv").read_text()


def test_word_boundary_difference_alone_is_not_an_error():
    """Compound words: the same letters with other spaces must pass (owner review of the remaining failures)."""
    import run.tts_verify as tv
    result = tv.evaluate("védjék az ellenőrzőpontjainkat", "védjék az ellenőrző pontjainkat")
    assert result["verdict"] == "ok" and result["metric"] == "nospace" and result["wer"] == 0.0
    # a clearly wrong sentence still fails (two of three words are different)
    assert tv.evaluate("támadják az ellenség", "csamadják az ellenséx")["verdict"] == "bad"


def test_swap_back_finds_the_archive_under_a_later_attempt_number(env):
    """The same audio is recorded in several rows; its archive carries the LATEST attempt, not the first."""
    rows = [row("bad", hungarian="Nem vagy méltó ellenfél!")]
    lines = write_table(env, rows)
    final = write_clips(env, rows)[0]
    final.write_bytes(b"RIFF-worse")
    takes = final.parent / "_takes"
    takes.mkdir()
    (takes / "bad.attempt9.wav").write_bytes(b"RIFF-better")          # only attempt 9 exists as a file
    write_history(env, [history_row(final, 0.25, 0, "ok"), history_row(final, 0.25, 7, "ok"),
                        history_row(final, 0.25, 9, "ok")])
    transcriber = FakeTranscriber({"bad": "nem vagy"})                # worse: 0.5 of 4 words

    assert verify.run(speaker="heavy", lines=lines, transcribe=transcriber) == 0
    assert final.read_bytes() == b"RIFF-better"
    assert verify_rows(env)[-1]["verdict"] == "ok" and verify_rows(env)[-1]["swapped"] == "1"
