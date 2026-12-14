"""run.preview_finals: a game-ready pack of ONLY the finalized (accepted) clips, in the original formats (ffmpeg, tmp data)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import preview_finals as pf  # noqa: E402


def tone(path: Path, rate=22050, seconds=0.3) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}:sample_rate={rate}",
                    "-ac", "1", str(path)], check=True)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture()
def world(tmp_path):
    root, state, inp = tmp_path / "v3", tmp_path / "state", tmp_path / "input"
    (state / "review").mkdir(parents=True)
    lines = state / "lines.tsv"
    lines.write_text("speaker\tpath\tid\trule\thungarian\ncategory\n".split("\n")[0] + "\n"
                     "medic\tsound/vo/medic_yes01.mp3\tMEDIC-0001\ttts\tIgen\n"
                     "medic\tsound/vo/medic_yes02.mp3\tMEDIC-0002\ttts\tNem\n"
                     "heavy\tsound/vo/heavy_h01.mp3\tHEAVY-0001\ttts\tHa\n", encoding="utf-8")
    wav = root / "mastered" / "C" / "medic" / "medic_yes01.wav"
    tone(wav)
    tone(inp / "sound/vo/medic_yes01.mp3")
    tone(inp / "sound/vo/medic_yes02.mp3")
    tone(root / "mastered" / "A" / "heavy" / "heavy_h01.wav")
    tone(inp / "sound/vo/heavy_h01.mp3")
    db = state / "review" / "review.db"
    con = sqlite3.connect(db)
    con.executescript("""CREATE TABLE verdicts(clip_id TEXT PRIMARY KEY, speaker TEXT, verdict TEXT, comment TEXT, tags TEXT, updated_at TEXT);
        CREATE TABLE finals(clip_id TEXT PRIMARY KEY, speaker TEXT, finalized_at TEXT, source TEXT, files TEXT);""")
    con.execute("INSERT INTO verdicts VALUES('MEDIC-0001','medic','accept','',?, 'x')", (json.dumps(["változat:C"]),))
    con.execute("INSERT INTO finals VALUES('MEDIC-0001','medic','x','accepted',?)", (json.dumps({"mastered": sha(wav)}),))
    con.execute("INSERT INTO finals VALUES('MEDIC-0002','medic','x','keep_original','{}')")          # English stays: never in the pack
    con.execute("INSERT INTO verdicts VALUES('HEAVY-0001','heavy','accept','',?, 'x')", (json.dumps(["változat:A"]),))
    con.execute("INSERT INTO finals VALUES('HEAVY-0001','heavy','x','accepted',?)", (json.dumps({"mastered": "0" * 64}),))   # a drifted hash
    con.commit()
    con.close()
    return {"root": root, "db": db, "lines": lines, "input": inp, "out": tmp_path / "pack"}


def test_collect_takes_only_accepted_finals_and_flags_drift(world):
    items, problems = pf.collect(world["db"], world["lines"], world["root"], world["input"])
    assert [i["id"] for i in items] == ["MEDIC-0001"]                                   # the keep_original and the drifted one are not packed
    assert items[0]["label"] == "C" and items[0]["rel"] == "sound/vo/medic_yes01.mp3"
    assert [p[0] for p in problems] == ["HEAVY-0001"] and "hash" in problems[0][1]


def test_build_encodes_to_the_original_format(world):
    items, _ = pf.collect(world["db"], world["lines"], world["root"], world["input"])
    done = pf.build(items, world["out"], jobs=1, nice=0)
    out = world["out"] / "sound/vo/medic_yes01.mp3"
    assert done == 1 and out.is_file()
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True).stdout.strip()
    assert probe.startswith("mp3,22050,1")
    assert not (world["out"] / "sound/vo/medic_yes02.mp3").exists()
