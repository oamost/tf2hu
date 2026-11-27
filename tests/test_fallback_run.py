"""Tests for run.fallback_run (III.9). No GPU and no F5: the synthesiser is injected.

Everything happens in a temporary state/tts tree; durations are injected so the
tests never decode audio, and the placement is checked byte for byte.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from run import fallback_run, tts_batch, tts_verify  # noqa: E402

SPEAKER = "heavy"
LINE_COLUMNS = ("speaker", "path", "id", "hungarian", "tags", "original_duration_sec",
                "timing_risk", "tts_text", "category", "rule")
VERIFY_COLUMNS = ("id", "path", "ref_text", "hyp_text", "wer", "metric", "verdict",
                  "attempt", "limit", "swapped")


class World:
    """A throw-away state/tts tree plus helpers to fill it."""

    def __init__(self, root: Path):
        self.root = root
        self.state = root / "state"
        self.tts = root / "tts"
        self.state.mkdir(parents=True)
        self.tts.mkdir(parents=True)
        self.lines: list[dict] = []
        self.verify: dict[str, list[dict]] = {}
        self.durations: dict[str, float] = {}

    # -- fixtures ---------------------------------------------------------
    def add_line(self, line_id: str, *, speaker: str = SPEAKER, hungarian="Riadó!",
                 tts_text="[shouting] Riadó!", seconds="1.5", category="speech",
                 rule="tts", name=None) -> dict:
        row = {"speaker": speaker, "path": f"sound/vo/{speaker}/{name or line_id}.mp3",
               "id": line_id, "hungarian": hungarian, "tags": "", "original_duration_sec": seconds,
               "timing_risk": "LOW", "tts_text": tts_text, "category": category, "rule": rule}
        self.lines.append(row)
        return row

    def add_verify(self, line_id: str, *, verdict="bad", wer="0.5000", attempt=0,
                   speaker: str = SPEAKER, path=None) -> dict:
        known = any(row["id"] == line_id for row in self.lines)
        wav = path or (str(self.wav(self.line(line_id))) if known else "")
        row = {"id": line_id, "path": wav, "ref_text": "Riadó!", "hyp_text": "",
               "wer": wer, "metric": "wer", "verdict": verdict,
               "attempt": str(attempt), "limit": "0.34", "swapped": "0"}
        self.verify.setdefault(speaker, []).append(row)
        return row

    def add_ok_clip(self, line_id: str, *, seconds=6.0, hungarian="Riadó, bajtársak!",
                    speaker: str = SPEAKER, create=True) -> Path:
        row = self.add_line(line_id, speaker=speaker, hungarian=hungarian, seconds=str(seconds))
        wav = self.wav(row)
        if create:
            wav.parent.mkdir(parents=True, exist_ok=True)
            wav.write_bytes(b"DRAMA-OK")
        self.durations[str(wav)] = seconds
        self.add_verify(line_id, verdict="ok", wer="0.0000", attempt=0,
                        speaker=speaker, path=str(wav))
        return wav

    def add_gap_compacted(self, *line_ids, speaker: str = SPEAKER):
        rows = [(line_id, "1", "", "0", "0", "0", "0") for line_id in line_ids]
        tts_batch.append_tsv(self.state / "gap_compact" / f"{speaker}.tsv",
                             ("id", "attempt", "path", "orig_seconds", "new_seconds",
                              "gaps_cut", "seconds_removed", "max_gap_before"), rows)

    # -- derived ----------------------------------------------------------
    def line(self, line_id: str) -> dict:
        return next(row for row in self.lines if row["id"] == line_id)

    def wav(self, row: dict) -> Path:
        return tts_batch.output_path(row["speaker"], row["path"], self.tts)

    def write_tables(self):
        tts_batch.write_tsv(self.state / "lines.tsv", LINE_COLUMNS,
                            [[row[column] for column in LINE_COLUMNS] for row in self.lines])
        for speaker, rows in self.verify.items():
            tts_batch.write_tsv(self.state / "tts_verify" / f"{speaker}.tsv", VERIFY_COLUMNS,
                                [[row[column] for column in VERIFY_COLUMNS] for row in rows])

    def duration(self, path) -> float:
        return self.durations[str(Path(path))]

    def synth(self, calls=None):
        def run_synth(*, text, out_wav, reference, reference_text, seed, target_seconds):
            if calls is not None:
                calls.append({"text": text, "reference": Path(reference),
                              "reference_text": reference_text, "seed": seed,
                              "target_seconds": target_seconds})
            out_wav = Path(out_wav)
            out_wav.parent.mkdir(parents=True, exist_ok=True)
            out_wav.write_bytes(b"F5")
            return {"seconds": 1.5, "peak_vram_mib": 4096.0}

        return run_synth

    def pron_list(self, *line_ids, speaker: str = SPEAKER):
        path = self.state / "pron_check" / f"{speaker}.f5.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{line_id}\n" for line_id in line_ids), encoding="utf-8")
        return path

    def run(self, **kwargs):
        # Unless a test sets up its own pron_check list / --ids-file, every line is "listed".
        if "ids_file" not in kwargs and not (self.state / "pron_check").is_dir():
            self.pron_list(*(row["id"] for row in self.lines))
        lines = [dict(row) for row in self.lines]
        return fallback_run.run(speaker=SPEAKER, state_root=self.state, tts_root=self.tts,
                                lines=lines, duration=self.duration, **kwargs)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "TMP", tmp_path / "tmp")
    return World(tmp_path)


# ---------------------------------------------------------------------------
# Failing set
# ---------------------------------------------------------------------------

def test_failing_set_keeps_only_the_newest_bad_speech_rows(world):
    a = world.add_line("HEAVY-0001")
    b = world.add_line("HEAVY-0002")
    c = world.add_line("HEAVY-0003", category="copy", rule="copy")
    d = world.add_line("HEAVY-0004")
    world.add_line("HEAVY-0005", speaker="scout")
    for row in (a, b):
        world.wav(row).parent.mkdir(parents=True, exist_ok=True)
        world.wav(row).write_bytes(b"DRAMA")
    world.add_verify("HEAVY-0001", verdict="bad", attempt=0)
    world.add_verify("HEAVY-0002", verdict="bad", attempt=0)
    world.add_verify("HEAVY-0002", verdict="ok", attempt=1)      # newest wins
    world.add_verify("HEAVY-0003", verdict="bad", attempt=0)     # not speech/tts
    world.add_verify("HEAVY-0004", verdict="bad", attempt=0)     # wav missing
    world.add_verify("HEAVY-0005", verdict="bad", attempt=0, speaker="scout")

    selected = fallback_run.failing_set(
        SPEAKER, lines=[dict(row) for row in world.lines],
        verify_rows=world.verify[SPEAKER], tts_root=world.tts)

    assert [row["id"] for row in selected] == ["HEAVY-0001"]
    assert [row["id"] for row in selected] == sorted(
        (row["id"] for row in selected), key=fallback_run.sha_rank)


def test_failing_set_is_ordered_by_sha256_of_the_id(world):
    ids = [f"HEAVY-{number:04d}" for number in range(1, 7)]
    for line_id in ids:
        row = world.add_line(line_id)
        world.wav(row).parent.mkdir(parents=True, exist_ok=True)
        world.wav(row).write_bytes(b"DRAMA")
        world.add_verify(line_id, verdict="bad", attempt=0)
    selected = fallback_run.failing_set(
        SPEAKER, lines=[dict(row) for row in world.lines],
        verify_rows=world.verify[SPEAKER], tts_root=world.tts)
    assert [row["id"] for row in selected] == sorted(ids, key=fallback_run.sha_rank)
    assert [row["id"] for row in selected] != sorted(ids)


def test_gap_compacted_ids_are_read_and_excluded(world):
    row = world.add_line("HEAVY-0001")
    world.wav(row).parent.mkdir(parents=True, exist_ok=True)
    world.wav(row).write_bytes(b"DRAMA")
    world.add_verify("HEAVY-0001", verdict="bad", attempt=0)
    world.add_gap_compacted("HEAVY-0001")

    assert fallback_run.gap_compacted(SPEAKER, world.state) == {"HEAVY-0001"}
    selected = fallback_run.failing_set(
        SPEAKER, lines=[dict(row) for row in world.lines],
        verify_rows=world.verify[SPEAKER], tts_root=world.tts,
        excluded=fallback_run.gap_compacted(SPEAKER, world.state))
    assert selected == []


# ---------------------------------------------------------------------------
# Reference clip
# ---------------------------------------------------------------------------

def reference(world):
    world.write_tables()
    return fallback_run.reference_for_speaker(
        SPEAKER, state_root=world.state, tts_root=world.tts,
        lines=[dict(row) for row in world.lines], duration=world.duration)


def test_reference_is_the_lowest_sha_ok_clip_in_the_window(world):
    first = world.add_ok_clip("HEAVY-0001", seconds=6.0)
    second = world.add_ok_clip("HEAVY-0002", seconds=7.0)
    expected = min(("HEAVY-0001", "HEAVY-0002"), key=fallback_run.sha_rank)
    picked = reference(world)
    assert picked.id == expected
    assert picked.path == (first if expected == "HEAVY-0001" else second)
    assert picked.seconds == (6.0 if expected == "HEAVY-0001" else 7.0)
    assert reference(world) == picked                       # deterministic
    assert picked.text == "Riadó, bajtársak!"               # from `hungarian`


def test_reference_ignores_clips_outside_the_window_and_closest_to_8s_wins(world):
    short = world.add_ok_clip("HEAVY-0001", seconds=2.0)
    world.add_ok_clip("HEAVY-0002", seconds=20.0)
    assert reference(world).path == short


def test_reference_cleans_the_hungarian_text_and_needs_a_wav(world):
    wav = world.add_ok_clip("HEAVY-0001", seconds=6.0, hungarian="[sad] Riadó , bajtársak !")
    picked = reference(world)
    assert picked.text == "Riadó, bajtársak!"
    assert picked.path == wav

    wav.unlink()
    assert reference(world) is None


def test_reference_without_any_ok_clip_is_none(world):
    world.add_verify("HEAVY-0001", verdict="bad", attempt=0)
    assert reference(world) is None


# ---------------------------------------------------------------------------
# Take placement, K and the sidecar
# ---------------------------------------------------------------------------

def test_run_places_the_f5_take_at_attempt_k_and_archives_the_current_one(world):
    row = world.add_line("HEAVY-0001", tts_text="[sad] Riadó!", hungarian="Riadó!")
    world.add_ok_clip("HEAVY-0002", seconds=6.0)
    world.add_verify("HEAVY-0001", verdict="bad", wer="0.5000", attempt=0)
    world.add_verify("HEAVY-0001", verdict="bad", wer="0.4000", attempt=1)
    final = world.wav(row)
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_bytes(b"DRAMA")
    world.write_tables()
    calls = []

    assert world.run(synth=world.synth(calls)) == 0

    takes = final.parent / "_takes"
    assert (takes / f"{final.stem}.attempt1.wav").read_bytes() == b"DRAMA"
    assert final.read_bytes() == b"F5"                       # staged take placed
    assert calls[0]["text"] == "[sad] Riadó!"                # raw text; engine cleans
    assert calls[0]["target_seconds"] == 1.5                 # original duration
    sidecar = tts_batch.read_rows(world.state / "fallback_run" / f"{SPEAKER}.tsv")
    assert sidecar == [{"id": "HEAVY-0001", "engine": "f5", "attempt": "2",
                        "reference_id": "HEAVY-0002", "seconds": "1.500",
                        "orig_seconds": "1.500"}]
    lineage = json.loads((world.state / "lineage" / SPEAKER / "HEAVY-0001.json")
                         .read_text(encoding="utf-8"))
    assert lineage["engine"] == "f5"
    assert lineage["attempt"] == 2
    assert lineage["reference_id"] == "HEAVY-0002"
    assert lineage["stages"][-1]["stage"] == "f5.fallback"


def test_run_skips_a_clip_whose_archive_name_already_exists(world):
    row = world.add_line("HEAVY-0001")
    world.add_ok_clip("HEAVY-0002", seconds=6.0)
    world.add_verify("HEAVY-0001", verdict="bad", attempt=0)
    final = world.wav(row)
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_bytes(b"DRAMA")
    takes = final.parent / "_takes"
    takes.mkdir()
    (takes / f"{final.stem}.attempt0.wav").write_bytes(b"OLD")
    world.write_tables()
    calls = []

    assert world.run(synth=world.synth(calls)) == 0

    assert calls == []                                       # never synthesised
    assert final.read_bytes() == b"DRAMA"
    assert not (world.state / "fallback_run" / f"{SPEAKER}.tsv").exists()


def test_run_resumes_from_the_sidecar_and_honours_limit(world):
    for number in (1, 2):
        row = world.add_line(f"HEAVY-{number:04d}")
        world.wav(row).parent.mkdir(parents=True, exist_ok=True)
        world.wav(row).write_bytes(b"DRAMA")
        world.add_verify(f"HEAVY-{number:04d}", verdict="bad", attempt=0)
    world.add_ok_clip("HEAVY-0003", seconds=6.0)
    world.write_tables()
    calls = []

    assert world.run(limit=1, synth=world.synth(calls)) == 0
    assert len(calls) == 1
    first = tts_batch.read_rows(world.state / "fallback_run" / f"{SPEAKER}.tsv")
    assert len(first) == 1

    assert world.run(synth=world.synth(calls)) == 0          # no limit: the other one
    assert len(calls) == 2
    assert {call["text"] for call in calls} == {"[shouting] Riadó!"}
    second = tts_batch.read_rows(world.state / "fallback_run" / f"{SPEAKER}.tsv")
    assert len(second) == 2

    assert world.run(synth=world.synth(calls)) == 0          # everything is done
    assert len(calls) == 2


def test_dry_run_writes_nothing(world):
    row = world.add_line("HEAVY-0001")
    world.add_ok_clip("HEAVY-0002", seconds=6.0)
    world.add_verify("HEAVY-0001", verdict="bad", attempt=0)
    final = world.wav(row)
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_bytes(b"DRAMA")
    world.write_tables()
    printed = []

    assert world.run(dry_run=True, synth=world.synth(), out=printed.append) == 0

    assert final.read_bytes() == b"DRAMA"
    assert not (world.state / "fallback_run").exists()
    assert any("would_synthesise" in line for line in printed)


def test_emit_ids_lists_the_synthesised_clips(world):
    for number in (1, 2):
        row = world.add_line(f"HEAVY-{number:04d}")
        world.wav(row).parent.mkdir(parents=True, exist_ok=True)
        world.wav(row).write_bytes(b"DRAMA")
        world.add_verify(f"HEAVY-{number:04d}", verdict="bad", attempt=0)
    world.add_ok_clip("HEAVY-0003", seconds=6.0)
    world.write_tables()
    ids = world.root / "ids.txt"

    assert world.run(synth=world.synth(), emit_ids=ids) == 0

    assert sorted(ids.read_text(encoding="utf-8").split()) == ["HEAVY-0001", "HEAVY-0002"]


def test_run_guards_and_dry_run_output(world):
    with pytest.raises(ValueError, match="speaker or --all"):
        fallback_run.run()
    with pytest.raises(ValueError, match="lowercase slug"):
        fallback_run.run(speaker="Heavy")
    with pytest.raises(ValueError, match="negative"):
        fallback_run.run(speaker=SPEAKER, limit=-1)
    with pytest.raises(SystemExit):
        fallback_run.main([])


# ---------------------------------------------------------------------------
# The verifier treats the F5 take exactly like a retake
# ---------------------------------------------------------------------------

def _prepare_swap(world):
    row = world.add_line("HEAVY-0001", hungarian="Riadó!", tts_text="[shouting] Riadó!")
    world.add_ok_clip("HEAVY-0002", seconds=6.0)
    world.add_verify("HEAVY-0001", verdict="bad", wer="0.3400", attempt=0)
    final = world.wav(row)
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_bytes(b"DRAMA")
    world.write_tables()
    assert world.run(synth=world.synth()) == 0
    ids = world.root / "ids.txt"
    ids.write_text("HEAVY-0001\n", encoding="utf-8")
    return final, ids


def _verify(world, ids, hypothesis):
    lines = world.state / "lines.tsv"
    return tts_verify.run(speaker=SPEAKER, lines=lines, only_ids=ids,
                          transcribe=lambda clips: [hypothesis for _ in clips],
                          state_root=world.state, tts_root=world.tts)


def test_verifier_swaps_back_to_the_drama_take_when_f5_is_not_better(world):
    final, ids = _prepare_swap(world)
    assert final.read_bytes() == b"F5"

    assert _verify(world, ids, "teljesen más szöveg") == 0

    takes = final.parent / "_takes"
    assert final.read_bytes() == b"DRAMA"                    # drama take restored
    assert (takes / f"{final.stem}.attempt1.wav").read_bytes() == b"F5"
    rows = tts_batch.read_rows(world.state / "tts_verify" / f"{SPEAKER}.tsv")
    newest = rows[-1]
    assert (newest["id"], newest["attempt"], newest["verdict"], newest["swapped"]) == (
        "HEAVY-0001", "1", "bad", "1")


def test_verifier_keeps_the_f5_take_when_it_is_better(world):
    final, ids = _prepare_swap(world)

    assert _verify(world, ids, "Riadó!") == 0

    assert final.read_bytes() == b"F5"
    rows = tts_batch.read_rows(world.state / "tts_verify" / f"{SPEAKER}.tsv")
    assert (rows[-1]["attempt"], rows[-1]["verdict"], rows[-1]["swapped"]) == ("1", "ok", "0")


# ---------------------------------------------------------------------------
# Pronunciation list (owner correction): only listed AND newest-bad AND not gap-compacted
# ---------------------------------------------------------------------------

def _bad_clip(world, line_id):
    row = world.add_line(line_id)
    world.wav(row).parent.mkdir(parents=True, exist_ok=True)
    world.wav(row).write_bytes(b"DRAMA")
    world.add_verify(line_id, verdict="bad", attempt=0)
    return row


def test_failing_set_only_ids_restricts_to_the_listed_ids(world):
    for line_id in ("HEAVY-0001", "HEAVY-0002", "HEAVY-0003"):
        _bad_clip(world, line_id)
    selected = fallback_run.failing_set(
        SPEAKER, lines=[dict(row) for row in world.lines],
        verify_rows=world.verify[SPEAKER], tts_root=world.tts,
        only_ids={"HEAVY-0002", "HEAVY-0003", "HEAVY-9999"})
    assert {row["id"] for row in selected} == {"HEAVY-0002", "HEAVY-0003"}


def test_read_id_list_ignores_blank_lines_and_comments(tmp_path):
    path = tmp_path / "ids.txt"
    path.write_text("HEAVY-0001\n\n# note\n  HEAVY-0002  \n", encoding="utf-8")
    assert fallback_run.read_id_list(path) == {"HEAVY-0001", "HEAVY-0002"}


def test_run_refuses_with_rc_2_without_pron_list_and_touches_nothing(world):
    _bad_clip(world, "HEAVY-0001")
    world.write_tables()
    printed, calls = [], []
    rc = fallback_run.run(speaker=SPEAKER, state_root=world.state, tts_root=world.tts,
                          lines=[dict(row) for row in world.lines], duration=world.duration,
                          synth=world.synth(calls), out=printed.append)
    assert rc == 2
    assert calls == []
    assert any("REFUSED" in line and "pron_check" in line for line in printed)
    assert not (world.state / "fallback_run").exists()
    assert world.wav(world.line("HEAVY-0001")).read_bytes() == b"DRAMA"


def test_run_uses_only_the_pron_list_ids(world):
    for line_id in ("HEAVY-0001", "HEAVY-0002"):
        _bad_clip(world, line_id)
    world.add_ok_clip("HEAVY-0100")
    world.write_tables()
    world.pron_list("HEAVY-0002", "HEAVY-0100")       # 0100 is ok, so it is not failing
    calls = []
    assert world.run(synth=world.synth(calls)) == 0
    assert world.wav(world.line("HEAVY-0002")).read_bytes() == b"F5"
    assert world.wav(world.line("HEAVY-0001")).read_bytes() == b"DRAMA"     # not listed
    assert world.wav(world.line("HEAVY-0100")).read_bytes() == b"DRAMA-OK"  # listed but ok
    assert len(calls) == 1


def test_ids_file_overrides_a_missing_list_but_not_bad_or_gap_exclusions(world, tmp_path):
    for line_id in ("HEAVY-0001", "HEAVY-0002", "HEAVY-0003"):
        _bad_clip(world, line_id)
    world.add_ok_clip("HEAVY-0100")
    world.add_gap_compacted("HEAVY-0003")
    world.write_tables()
    ids = tmp_path / "forced.txt"
    ids.write_text("HEAVY-0001\nHEAVY-0003\nHEAVY-0100\n", encoding="utf-8")
    calls = []
    assert world.run(ids_file=ids, synth=world.synth(calls)) == 0     # no pron_check list at all
    assert world.wav(world.line("HEAVY-0001")).read_bytes() == b"F5"
    assert world.wav(world.line("HEAVY-0002")).read_bytes() == b"DRAMA"     # not in the file
    assert world.wav(world.line("HEAVY-0003")).read_bytes() == b"DRAMA"     # gap-compacted
    assert world.wav(world.line("HEAVY-0100")).read_bytes() == b"DRAMA-OK"  # not bad
    assert len(calls) == 1


def test_ids_file_wins_over_an_existing_pron_list(world, tmp_path):
    for line_id in ("HEAVY-0001", "HEAVY-0002"):
        _bad_clip(world, line_id)
    world.add_ok_clip("HEAVY-0100")
    world.write_tables()
    world.pron_list("HEAVY-0001")
    ids = tmp_path / "forced.txt"
    ids.write_text("HEAVY-0002\n", encoding="utf-8")
    assert world.run(ids_file=ids, synth=world.synth()) == 0
    assert world.wav(world.line("HEAVY-0002")).read_bytes() == b"F5"
    assert world.wav(world.line("HEAVY-0001")).read_bytes() == b"DRAMA"


def test_cli_returns_2_without_pron_list(world, monkeypatch, capsys):
    monkeypatch.setattr(paths, "STATE", world.state)
    monkeypatch.setattr(paths, "TTS", world.tts)
    assert fallback_run.main(["--speaker", SPEAKER, "--dry-run"]) == 2
    assert "REFUSED" in capsys.readouterr().out


def test_native_reference_is_the_default_and_picks_the_voice_by_speaker(tmp_path):
    import wave
    import run.fallback_run as fr
    ref_dir = tmp_path / "state" / "fallback_ref"
    ref_dir.mkdir(parents=True)
    for voice in ("imre", "berta"):
        with wave.open(str(ref_dir / f"native_{voice}.wav"), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(22050)
            handle.writeframes(b"\x00\x00" * 22050 * 2)
        (ref_dir / f"native_{voice}.txt").write_text("A siker kulcsa.", encoding="utf-8")
    male = fr.reference_for_speaker("heavy", state_root=tmp_path / "state")
    female = fr.reference_for_speaker("pauling", state_root=tmp_path / "state")
    assert (male.id, female.id) == ("native_imre", "native_berta")
    assert abs(male.seconds - 2.0) < 0.01 and male.text
    # the explicit speaker mode never uses the native clip (no ok clips here -> None)
    assert fr.reference_for_speaker("heavy", state_root=tmp_path / "state", tts_root=tmp_path / "tts",
                                    lines=[], mode="speaker") is None
