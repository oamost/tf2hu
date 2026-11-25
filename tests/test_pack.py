"""Tests for pipeline.encode_final (README VI.2): real ffmpeg/ffprobe, small synthetic clips."""

from __future__ import annotations

import csv
import math
import struct
import subprocess
import sys
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pipeline import encode_final  # noqa: E402
from pipeline.encode_final import AudioFormat  # noqa: E402

HEADER = ("speaker", "path", "id", "hungarian", "tags", "original_duration_sec",
          "timing_risk", "tts_text", "category", "rule")

# name -> (ffmpeg args creating the original, expected ffprobe format of the original)
ORIGINALS = {
    "cbr": (["-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "128k"], ".mp3"),
    "vbr": (["-ac", "1", "-ar", "44100", "-c:a", "libmp3lame", "-q:a", "5"], ".mp3"),
    "low": (["-ac", "1", "-ar", "22050", "-c:a", "libmp3lame", "-b:a", "32k"], ".mp3"),
    "wavmono": (["-ac", "1", "-ar", "44100", "-c:a", "pcm_s16le"], ".wav"),
    "wavstereo": (["-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le"], ".wav"),
}


def make_original(path: Path, args: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=330:duration=0.6", *args, str(path)], check=True)


def make_mastered(path: Path, rate: int = 48000, seconds: float = 0.5) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * i / rate)))
            for i in range(int(rate * seconds))))


@pytest.fixture()
def tree(tmp_path):
    """input/ originals of all five classes + a copy clip, lines.tsv, empty mastered/."""
    input_root, mastered = tmp_path / "input", tmp_path / "mastered"
    rows = []
    for index, (name, (args, ext)) in enumerate(ORIGINALS.items(), start=1):
        rel = f"sound/vo/heavy_{name}{ext}"
        make_original(input_root / rel, args)
        rows.append(dict(zip(HEADER, ("heavy", rel, f"HEAVY-{index:04d}", "x", "", "0.6",
                                      "LOW", "x", "speech", "tts"))))
    make_original(input_root / "sound/vo/heavy_grunt.mp3", ORIGINALS["cbr"][0])
    rows.append(dict(zip(HEADER, ("heavy", "sound/vo/heavy_grunt.mp3", "HEAVY-0006", "", "",
                                  "0.6", "LOW", "", "nonspeech", "copy"))))
    make_original(input_root / "sound/vo/heavy_laugh.mp3", ORIGINALS["cbr"][0])
    rows.append(dict(zip(HEADER, ("heavy", "sound/vo/heavy_laugh.mp3", "HEAVY-0007", "", "",
                                  "0.6", "LOW", "", "nonspeech", "rvc_only"))))
    lines = tmp_path / "lines.tsv"
    with lines.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADER, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return {"input": input_root, "mastered": mastered, "lines": lines, "rows": rows,
            "pack": tmp_path / "pack", "state": tmp_path / "state"}


def run(tree, *extra) -> int:
    if not {"--all", "--speaker", "--check"} & set(extra):
        extra = ("--all", *extra)
    return encode_final.main([
        "--lines", str(tree["lines"]), "--input-root", str(tree["input"]),
        "--src-root", str(tree["mastered"]), "--pack-root", str(tree["pack"]),
        "--state", str(tree["state"]), "--jobs", "2", "--nice", "0", *extra])


def tsv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def master_all(tree) -> None:
    for row in tree["rows"]:
        if row["rule"] != "copy":
            make_mastered(encode_final.source_wav(tree["mastered"], "heavy", row["path"]))


# ---------------------------------------------------------------------------

@pytest.mark.parametrize("original,ext,codec,rate,channels,bitrate", [
    (AudioFormat("mp3", 44100, 1), ".mp3", "libmp3lame", 44100, 1, "128k"),
    (AudioFormat("mp3", 22050, 1), ".mp3", "libmp3lame", 22050, 1, "32k"),
    (AudioFormat("pcm_s16le", 44100, 1), ".wav", "pcm_s16le", 44100, 1, None),
    (AudioFormat("pcm_s16le", 44100, 2), ".wav", "pcm_s16le", 44100, 2, None),
])
def test_format_mapping(original, ext, codec, rate, channels, bitrate):
    target = encode_final.target_for(original, ext)
    assert (target.codec, target.rate, target.channels, target.bitrate) == (
        codec, rate, channels, bitrate)


def test_unsupported_extension():
    with pytest.raises(ValueError):
        encode_final.target_for(AudioFormat("ogg", 44100, 1), ".ogg")


def test_encode_matches_all_five_original_classes(tree):
    master_all(tree)
    assert run(tree) == 0
    for name, (_, ext) in ORIGINALS.items():
        rel = f"sound/vo/heavy_{name}{ext}"
        original = encode_final.ffprobe(tree["input"] / rel)
        produced = encode_final.ffprobe(tree["pack"] / rel)
        assert (produced.rate, produced.channels) == (original.rate, original.channels), name
        assert produced.codec == ("mp3" if ext == ".mp3" else "pcm_s16le"), name
    vbr = encode_final.ffprobe(tree["pack"] / "sound/vo/heavy_vbr.mp3")
    assert (vbr.rate, vbr.channels) == (44100, 1)
    stereo = encode_final.ffprobe(tree["pack"] / "sound/vo/heavy_wavstereo.wav")
    assert stereo.channels == 2
    assert run(tree, "--check") == 0


def test_cbr_bitrates(tree):
    master_all(tree)
    run(tree)

    def bitrate(rel):
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=bit_rate",
                              "-of", "csv=p=0", str(tree["pack"] / rel)],
                             capture_output=True, text=True, check=True).stdout.strip()
        return int(out)

    assert abs(bitrate("sound/vo/heavy_vbr.mp3") - 128000) < 2000
    assert abs(bitrate("sound/vo/heavy_low.mp3") - 32000) < 1000


def test_copy_rows_are_byte_identical(tree):
    master_all(tree)
    run(tree)
    rel = "sound/vo/heavy_grunt.mp3"
    assert (tree["pack"] / rel).read_bytes() == (tree["input"] / rel).read_bytes()
    row = next(r for r in tsv(tree["state"] / "pack.tsv") if r["path"] == rel)
    assert row["source"] == "copy"
    assert row["sha256"] == encode_final.file_sha256(tree["input"] / rel)


def test_missing_clips_are_listed_not_faked(tree):
    # only one clip mastered; every other dub row is missing
    make_mastered(encode_final.source_wav(tree["mastered"], "heavy", "sound/vo/heavy_cbr.mp3"))
    assert run(tree, "--all") == 0
    missing = tsv(tree["state"] / "pack_missing.tsv")
    assert {r["path"] for r in missing} == {
        "sound/vo/heavy_vbr.mp3", "sound/vo/heavy_low.mp3", "sound/vo/heavy_wavmono.wav",
        "sound/vo/heavy_wavstereo.wav", "sound/vo/heavy_laugh.mp3"}
    assert list(missing[0]) == ["speaker", "id", "path", "reason"]
    for row in missing:
        assert not (tree["pack"] / row["path"]).exists()
    produced = {r["path"] for r in tsv(tree["state"] / "pack.tsv")}
    assert produced == {"sound/vo/heavy_cbr.mp3", "sound/vo/heavy_grunt.mp3"}


def test_rerun_after_mastering_clears_missing_and_keeps_other_speakers(tree):
    run(tree, "--all")
    assert len(tsv(tree["state"] / "pack_missing.tsv")) == 6  # all dub rows
    master_all(tree)
    run(tree, "--speaker", "heavy")
    assert tsv(tree["state"] / "pack_missing.tsv") == []
    assert len(tsv(tree["state"] / "pack.tsv")) == 7
    assert run(tree, "--check") == 0


def test_check_detects_a_wrong_format(tree):
    master_all(tree)
    run(tree)
    rel = "sound/vo/heavy_low.mp3"
    wrong = tree["pack"] / rel
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(wrong), "-ar", "44100",
                    "-c:a", "libmp3lame", "-b:a", "128k", "-f", "mp3",
                    str(wrong) + ".tmp"], check=True)
    Path(str(wrong) + ".tmp").replace(wrong)
    assert run(tree, "--check") == 1


def test_check_detects_a_modified_copy(tree):
    master_all(tree)
    run(tree)
    (tree["pack"] / "sound/vo/heavy_grunt.mp3").write_bytes(b"not the original")
    assert run(tree, "--check") == 1


def test_unsafe_path_is_listed_not_written(tree):
    rows = tree["rows"] + [dict(zip(HEADER, ("heavy", "sound/vo/../../evil.mp3", "HEAVY-9999",
                                             "", "", "1", "LOW", "", "speech", "tts")))]
    with tree["lines"].open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADER, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    master_all(tree)
    assert run(tree) == 0
    assert not (tree["pack"].parent / "evil.mp3").exists()
    assert any(r["id"] == "HEAVY-9999" for r in tsv(tree["state"] / "pack_missing.tsv"))
