"""Tests for mapping.lines (per-line table, README I.3 / I.4 / I.5).

Synthetic mini-corpus in tmp_path; no ffprobe, no network, no GPU.  The probe
function is injected, so nothing in here touches the real data root.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from mapping.lines import (HEADER, build, check,  # noqa: E402
                           probe_duration_ffprobe)  # noqa: E402

RULES = REPO / "mapping" / "nonspeech_rules.tsv"
ROSTER = REPO / "mapping" / "roster.py"

H11 = ("id\tpath\thungarian\ttags\toriginal_duration_sec\t"
       "estimated_hu_syllables\trequired_syllables_per_second\t"
       "timing_risk\ttts_text\tsuggested_shorter_hungarian\t"
       "suggested_syllables_per_second\n")
STRAY = ("id\tpath\thungarian\ttags\toriginal_duration_sec\t"
         "estimated_hu_syllables\trequired_syllables_per_second\t"
         "timing_risk\ttts_text\tsuggested_shorter_hungarian\t"
         "suggested_syllables_per_second\n")


def make_corpus(root: Path, orphan: bool = False) -> dict:
    """Write a six(+1)-file corpus under root; return the probe durations."""
    (root / "translation").mkdir(parents=True)
    manifest = root / "manifest.tsv"
    rows = [
        "sound/vo/taunts/scout/scout_idle01.mp3",
        "sound/vo/taunts/scout/scout_laugh01.mp3",
        "sound/vo/announcer_alert.mp3",
        "sound/vo/puff.mp3",
        "sound/vo/tinybot_crosspaths_01.mp3",
        "sound/vo/taunts/soldier/soldier_mumble01.mp3",
        "sound/vo/zombie.mp3",
    ]
    manifest.write_text("path\tbytes\tcrc32\n" +
                        "".join(f"{r}\t100\t00000000\n" for r in rows),
                        encoding="utf-8")
    scout = [
        H11,
        "SCOUT-0001\ttaunts/scout/scout_idle01.mp3\tSzia!\t[greet]\t1.234\t2\t1.62\tLOW\t[greet] Szia!\t\t\n",
        "SCOUT-0002\ttaunts/scout/scout_laugh01.mp3\tHahaha!\t[laughing]\t0.900\t3\t3.33\tLOW\t[laughing] Hahaha!\t\t\n",
    ]
    if orphan:
        scout.append("SCOUT-0003\ttaunts/scout/scout_ghost01.mp3\tKellem, itt vagyunk.\t[shouting]\t2.000\t5\t2.50\tLOW\t[shouting] Kellem, itt vagyunk.\t\t\n")
    scout.append(STRAY)  # stray header-like line, must be skipped
    (root / "translation" / "scout.tsv").write_text("".join(scout),
                                                    encoding="utf-8")
    (root / "translation" / "administrator.tsv").write_text(
        H11 +
        "ADMIN-0001\tannouncer_alert.mp3\tÉbresztő!\t[urgent]\t\t1\t1.23\tPENDING_AUDIO\t[urgent] Ébresztő!\t\t\n",
        encoding="utf-8")
    (root / "translation" / "bot_worker.tsv").write_text(
        "id\tpath\thungarian\ttags\n"
        "BW-0001\ttinybot_crosspaths_01.mp3\tNincs út.\t\n",
        encoding="utf-8")
    (root / "translation" / "soldier.tsv").write_text(
        H11 +
        "SOLDI-0001\ttaunts/soldier/soldier_mumble01.mp3\tMmph!\t[groaning]\t1.100\t1\t0.91\tLOW\t[groaning] Mmph!\t\t\n",
        encoding="utf-8")
    return {
        "scout_idle01.mp3": 9.999,   # must be ignored (translation has 1.234)
        "scout_laugh01.mp3": 8.888,  # ignored (translation has 0.900)
        "announcer_alert.mp3": 1.234567,   # used, rounds to 1.235
        "puff.mp3": 0.7,
        "tinybot_crosspaths_01.mp3": 0.8,
        "soldier_mumble01.mp3": 7.777,     # ignored (translation has 1.100)
        "zombie.mp3": 1.1,
    }


def all_durations() -> dict:
    """One second for every synthetic file; the override tests do not care about values."""
    return {name: 1.0 for name in (
        "scout_idle01.mp3", "scout_laugh01.mp3", "announcer_alert.mp3",
        "puff.mp3", "tinybot_crosspaths_01.mp3", "soldier_mumble01.mp3",
        "zombie.mp3")}


def make_probe(durations: dict, calls: list | None = None):
    def probe(path: Path) -> float:
        key = Path(path).name
        if calls is not None:
            calls.append(key)
        if key not in durations:
            raise RuntimeError(f"no synthetic duration for {path}")
        return durations[key]
    return probe


def do_build(root: Path, orphan: bool = False):
    durations = make_corpus(root, orphan=orphan)
    calls: list[str] = []
    report = build(root / "manifest.tsv", root / "translation", RULES, ROSTER,
                   root / "vo", root / "out.tsv", root / "meta.json",
                   probe=make_probe(durations, calls))
    with open(root / "out.tsv", encoding="utf-8") as fh:
        lines = [l.rstrip("\n").split("\t") for l in fh if l.strip()]
    return report, lines, durations, calls


def test_header_and_row_count(tmp_path):
    report, lines, _d, _c = do_build(tmp_path)
    assert lines[0] == list(HEADER)
    assert len(lines) == 8  # header + 7 data rows
    assert report.rows == 7
    # measured: announcer_alert (empty duration), tinybot (4-col file, no
    # duration column), puff and zombie (no translation row)
    assert report.measured == 4


def test_decisions_per_row(tmp_path):
    _r, lines, _d, _c = do_build(tmp_path)
    by_path = {r[1]: r for r in lines[1:]}
    # real word -> speech / tts, duration from the translation row
    r = by_path["sound/vo/taunts/scout/scout_idle01.mp3"]
    assert (r[0], r[2], r[3], r[8], r[9], r[5]) == \
        ("scout", "SCOUT-0001", "Szia!", "speech", "tts", "1.234")
    # pure laughter -> nonspeech / rvc_only
    r = by_path["sound/vo/taunts/scout/scout_laugh01.mp3"]
    assert (r[8], r[9], r[5]) == ("nonspeech", "rvc_only", "0.900")
    # empty translation duration -> probe value rounded to 3 decimals
    r = by_path["sound/vo/announcer_alert.mp3"]
    assert (r[0], r[8], r[9], r[5]) == ("administrator", "speech", "tts", "1.235")
    # sfx, no translation -> nonspeech / copy
    r = by_path["sound/vo/puff.mp3"]
    assert (r[0], r[8], r[9], r[5], r[2]) == ("sfx", "nonspeech", "copy", "0.700", "")
    # bot worker -> nonspeech / copy even with text (no RVC model for robots)
    r = by_path["sound/vo/tinybot_crosspaths_01.mp3"]
    assert (r[0], r[8], r[9]) == ("bot_worker", "nonspeech", "copy")
    # pyro-style mumble -> nonspeech / rvc_only
    r = by_path["sound/vo/taunts/soldier/soldier_mumble01.mp3"]
    assert (r[8], r[9]) == ("nonspeech", "rvc_only")
    # unknown speaker, no translation, no rule -> unknown / copy, listed
    r = by_path["sound/vo/zombie.mp3"]
    assert (r[0], r[8], r[9]) == ("unknown", "unknown", "copy")


def test_orphans_and_strays_reported(tmp_path):
    report, lines, _d, _c = do_build(tmp_path, orphan=True)
    assert report.orphans == ["sound/vo/taunts/scout/scout_ghost01.mp3"]
    assert report.strays == 1
    assert len(lines) == 8  # orphan does not add a row
    # build itself succeeds; --check must fail
    ok, _out, problems = check(tmp_path / "manifest.tsv", tmp_path / "translation",
                               RULES, ROSTER, tmp_path / "out.tsv",
                               tmp_path / "meta.json")
    assert not ok
    assert any("orphan" in p for p in problems)


def test_check_ok_after_build(tmp_path):
    do_build(tmp_path)
    ok, out, problems = check(tmp_path / "manifest.tsv", tmp_path / "translation",
                              RULES, ROSTER, tmp_path / "out.tsv",
                              tmp_path / "meta.json")
    assert ok, problems
    assert any("input hashes: OK" in l for l in out)


def test_check_detects_stale_table(tmp_path):
    do_build(tmp_path)
    (tmp_path / "translation" / "scout.tsv").write_text(
        "id\tpath\thungarian\ttags\n"
        "SCOUT-0001\ttaunts/scout/scout_idle01.mp3\tMás szöveg.\t\n",
        encoding="utf-8")
    ok, _out, problems = check(tmp_path / "manifest.tsv", tmp_path / "translation",
                               RULES, ROSTER, tmp_path / "out.tsv",
                               tmp_path / "meta.json")
    assert not ok
    assert any("stale" in p for p in problems)


def test_check_missing_table(tmp_path):
    make_corpus(tmp_path)
    ok, _out, problems = check(tmp_path / "manifest.tsv", tmp_path / "translation",
                               RULES, ROSTER, tmp_path / "out.tsv",
                               tmp_path / "meta.json")
    assert not ok
    assert any("missing" in p for p in problems)


def test_duplicate_manifest_path(tmp_path):
    durations = make_corpus(tmp_path)
    manifest = tmp_path / "manifest.tsv"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text + "sound/vo/puff.mp3\t100\t00000000\n",
                        encoding="utf-8")
    report = build(tmp_path / "manifest.tsv", tmp_path / "translation", RULES,
                   ROSTER, tmp_path / "vo", tmp_path / "out.tsv",
                   tmp_path / "meta.json",
                   probe=make_probe(durations))
    assert report.rows == 7  # duplicate dropped from the table
    assert report.duplicates == ["sound/vo/puff.mp3"]
    ok, _out, problems = check(tmp_path / "manifest.tsv", tmp_path / "translation",
                               RULES, ROSTER, tmp_path / "out.tsv",
                               tmp_path / "meta.json")
    assert not ok
    assert any("duplicate" in p for p in problems)


def test_probe_failure_is_loud(tmp_path):
    durations = make_corpus(tmp_path)
    durations.pop("zombie.mp3")  # probe will raise for this file
    try:
        build(tmp_path / "manifest.tsv", tmp_path / "translation", RULES,
              ROSTER, tmp_path / "vo", tmp_path / "out.tsv",
              tmp_path / "meta.json", probe=make_probe(durations))
    except RuntimeError as exc:
        assert "zombie.mp3" in str(exc)
    else:
        raise AssertionError("expected RuntimeError for missing duration")


def test_ffprobe_probe_rounds_to_3_decimals(tmp_path):
    # the production probe: real ffprobe on a synthetic 1-second WAV
    import wave
    p = tmp_path / "beep.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 8000)
    d = probe_duration_ffprobe(p)
    assert abs(d - 1.0) < 0.01


def test_untranslated_glob_never_overrides_a_translation(tmp_path):
    """path_glob_untranslated only classifies files without a translation row."""
    durations = make_corpus(tmp_path)
    rules = tmp_path / "rules.tsv"
    rules.write_text(
        "pattern_type\tpattern\trule\tnote\n"
        "path_glob_untranslated\t*idle*\trvc_only\tidle grunts\n"
        "path_glob_untranslated\t*zombie*\tcopy\tzombie sfx\n",
        encoding="utf-8")
    build(tmp_path / "manifest.tsv", tmp_path / "translation", rules, ROSTER,
          tmp_path / "vo", tmp_path / "out.tsv", tmp_path / "meta.json",
          probe=make_probe(durations))
    with open(tmp_path / "out.tsv", encoding="utf-8") as fh:
        by_path = {l.split("\t")[1]: l.rstrip("\n").split("\t")
                   for l in list(fh)[1:] if l.strip()}
    # translated, even though the glob would match its name -> still speech
    r = by_path["sound/vo/taunts/scout/scout_idle01.mp3"]
    assert (r[8], r[9]) == ("speech", "tts")
    # untranslated and matching -> nonspeech with the rule's value
    r = by_path["sound/vo/zombie.mp3"]
    assert (r[8], r[9]) == ("nonspeech", "copy")


def test_keep_original_override_forces_copy(tmp_path):
    """Owner review: a speech clip listed in keep_original.tsv is delivered as the English original (rule=copy)."""
    make_corpus(tmp_path)
    keep = tmp_path / "keep_original.tsv"
    keep.write_text("path\tspeaker\tid\tnote\nsound/vo/taunts/scout/scout_laugh01.mp3\tscout\tSCOUT-0002\towner review\n", encoding="utf-8")
    probe = make_probe({
        "scout_idle01.mp3": 1.0, "scout_laugh01.mp3": 1.0, "announcer_alert.mp3": 1.0, "puff.mp3": 1.0,
        "tinybot_crosspaths_01.mp3": 1.0, "soldier_mumble01.mp3": 1.0, "zombie.mp3": 1.0})
    build(tmp_path / "manifest.tsv", tmp_path / "translation", RULES, ROSTER, tmp_path, tmp_path / "out.tsv", tmp_path / "meta.json",
          probe=probe, keep_original_path=keep)
    rows = {line.split("\t")[2]: line.rstrip("\n").split("\t") for line in (tmp_path / "out.tsv").read_text(encoding="utf-8").splitlines()[1:]}
    assert rows["SCOUT-0002"][HEADER.index("rule")] == "copy"      # overridden
    assert rows["SCOUT-0002"][HEADER.index("tags")] == "[EN] [laughing]"   # [EN] marks the English original
    assert rows["SCOUT-0001"][HEADER.index("rule")] == "tts"       # untouched
    assert rows["SCOUT-0001"][HEADER.index("tags")] == "[greet]"   # untouched


def test_speech_override_forces_tts(tmp_path):
    """Owner review: a line the laughter rule classifies rvc_only is synthesised as Hungarian speech (rule=tts)."""
    make_corpus(tmp_path)
    ov = tmp_path / "speech_overrides.tsv"
    ov.write_text(
        "path\tspeaker\tid\tnote\n"
        "sound/vo/taunts/scout/scout_laugh01.mp3\tscout\tSCOUT-0002\towner review\n",
        encoding="utf-8")
    report = build(tmp_path / "manifest.tsv", tmp_path / "translation", RULES,
                   ROSTER, tmp_path / "vo", tmp_path / "out.tsv",
                   tmp_path / "meta.json", probe=make_probe(all_durations()),
                   speech_overrides_path=ov)
    rows = {line.split("\t")[1]: line.split("\t")
            for line in (tmp_path / "out.tsv").read_text(encoding="utf-8").splitlines()[1:]}
    r = rows["sound/vo/taunts/scout/scout_laugh01.mp3"]
    assert (r[8], r[9]) == ("speech", "tts")    # was nonspeech / rvc_only
    assert report.speech_overrides_applied == 1
    assert report.speech_overrides_missing == []
    # a line that was already speech stays untouched
    assert rows["sound/vo/taunts/scout/scout_idle01.mp3"][9] == "tts"


def test_keep_original_beats_speech_override(tmp_path):
    """A line listed in both override files is delivered as the English original."""
    make_corpus(tmp_path)
    keep = tmp_path / "keep_original.tsv"
    keep.write_text("path\tspeaker\tid\tnote\nsound/vo/taunts/scout/scout_laugh01.mp3\tscout\tSCOUT-0002\ten wins\n",
                    encoding="utf-8")
    ov = tmp_path / "speech_overrides.tsv"
    ov.write_text("path\tspeaker\tid\tnote\nsound/vo/taunts/scout/scout_laugh01.mp3\tscout\tSCOUT-0002\thu wanted\n",
                  encoding="utf-8")
    build(tmp_path / "manifest.tsv", tmp_path / "translation", RULES, ROSTER,
          tmp_path / "vo", tmp_path / "out.tsv", tmp_path / "meta.json",
          probe=make_probe(all_durations()), keep_original_path=keep,
          speech_overrides_path=ov)
    rows = {line.split("\t")[2]: line.split("\t")
            for line in (tmp_path / "out.tsv").read_text(encoding="utf-8").splitlines()[1:]}
    r = rows["SCOUT-0002"]
    assert r[HEADER.index("rule")] == "copy"
    assert "[EN]" in r[HEADER.index("tags")]


def test_unknown_override_path_is_reported(tmp_path):
    """A path in speech_overrides.tsv that is not in the manifest is a typo: listed, not guessed."""
    make_corpus(tmp_path)
    ov = tmp_path / "speech_overrides.tsv"
    ov.write_text("path\tspeaker\tid\tnote\nsound/vo/nope.mp3\tscout\tX-0001\ttypo\n",
                  encoding="utf-8")
    report = build(tmp_path / "manifest.tsv", tmp_path / "translation", RULES,
                   ROSTER, tmp_path / "vo", tmp_path / "out.tsv",
                   tmp_path / "meta.json", probe=make_probe(all_durations()),
                   speech_overrides_path=ov)
    assert report.speech_overrides_missing == ["sound/vo/nope.mp3"]
    assert report.speech_overrides_applied == 0


def test_check_detects_override_change(tmp_path):
    """An edit of speech_overrides.tsv makes the built table stale."""
    make_corpus(tmp_path)
    ov = tmp_path / "speech_overrides.tsv"
    ov.write_text("path\tspeaker\tid\tnote\nsound/vo/taunts/scout/scout_laugh01.mp3\tscout\tSCOUT-0002\ta\n",
                  encoding="utf-8")
    build(tmp_path / "manifest.tsv", tmp_path / "translation", RULES, ROSTER,
          tmp_path / "vo", tmp_path / "out.tsv", tmp_path / "meta.json",
          probe=make_probe(all_durations()), speech_overrides_path=ov)
    ov.write_text("path\tspeaker\tid\tnote\nsound/vo/taunts/scout/scout_laugh01.mp3\tscout\tSCOUT-0002\tb\n",
                  encoding="utf-8")
    ok, _out, problems = check(tmp_path / "manifest.tsv", tmp_path / "translation",
                               RULES, ROSTER, tmp_path / "out.tsv",
                               tmp_path / "meta.json", speech_overrides_path=ov)
    assert not ok
    assert any("stale" in p for p in problems)
