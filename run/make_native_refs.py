"""Make the two native-Hungarian reference clips that F5 clones the pronunciation from (README III.9).

    thirdparty/venv/bin/python -m run.make_native_refs [--force]

Output: ``state/fallback_ref/native_{imre,berta}.{wav,txt}`` (Piper ``hu_HU-*-medium``, native speakers).  F5 copies the
ACCENT of its reference as well as the timbre, and the voice converter replaces the timbre afterwards, so a native
reading is the right reference; a Drama 3 clip would carry the English-like pronunciation we are repairing.
``run/fallback_run.py`` picks ``berta`` for the female characters and ``imre`` for everybody else.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from common import paths

TEXT = ("A siker kulcsa a pontos beszéd. Szép szavak, csendes zsongás, gyors nyúl, tüzes lövés, "
        "őszinte ürügy és sűrű köd.")
VOICES = ("imre", "berta")
PIPER = paths.THIRDPARTY / "piper_env" / "bin" / "piper"
VOICE_DIR = paths.THIRDPARTY / "piper-voices"
OUT_DIR = paths.STATE / "fallback_ref"


def voice_model(voice: str) -> Path:
    return VOICE_DIR / f"hu_HU-{voice}-medium.onnx"


def make(voice: str, force: bool = False, piper: Path = PIPER, out_dir: Path = OUT_DIR) -> Path:
    wav, text = out_dir / f"native_{voice}.wav", out_dir / f"native_{voice}.txt"
    if wav.is_file() and text.is_file() and not force:
        return wav
    model = voice_model(voice)
    if not model.is_file():
        raise FileNotFoundError(f"{model} missing: python -m run.bootstrap --download")
    out_dir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([str(piper), "--model", str(model), "--output_file", str(wav)],
                            input=TEXT, capture_output=True, text=True)
    if result.returncode != 0 or not wav.is_file():
        raise RuntimeError(f"piper failed for {voice}: {result.stderr[-300:]}")
    text.write_text(TEXT + "\n", encoding="utf-8")
    return wav


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    for voice in VOICES:
        print(make(voice, args.force))
    return 0


if __name__ == "__main__":
    sys.exit(main())
