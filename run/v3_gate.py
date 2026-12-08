"""Pipeline v3 take gate: Whisper-hu verdict per raw take (silent takes are flagged without ASR).

Library part is pure (ASR and audio probe are injected); ``main`` runs inside the RVC environment, where torch lives:

    rvc_env/bin/python -m run.v3_gate --takes takes.json --out gate.json

``takes.json`` = [{"take_id": "<line>~<label>", "path": wav, "text": reference text with tags}]; ``gate.json`` = {take_id: result}.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Callable

from run import tts_verify

MIN_SECONDS = 0.15
MIN_RMS = 1e-3


def score_takes(takes: list[dict], transcribe: Callable[[list[str]], list[str]],
                probe: Callable[[str], tuple[float, float]], literal: Callable[[list[str]], list[str]] | None = None) -> dict[str, dict]:
    """take_id -> {verdict ok|bad|silent, hyp, wer, duration_s[, lit]}.  ``probe(path) -> (duration_s, rms)``.
    ``literal`` (optional) is a language-model-free listener (run.ctc_literal): its transcript is stored as ``lit``."""
    out: dict[str, dict] = {}
    audible = []
    for t in takes:
        duration, rms = probe(t["path"])
        if duration < MIN_SECONDS or rms < MIN_RMS:
            out[t["take_id"]] = {"verdict": "silent", "hyp": "", "wer": 1.0, "duration_s": duration}
        else:
            audible.append((t, duration))
    heard = transcribe([t["path"] for t, _ in audible]) if audible else []
    lits = literal([t["path"] for t, _ in audible]) if (audible and literal) else [None] * len(audible)
    for (t, duration), hyp, lit in zip(audible, heard, lits):
        res = tts_verify.evaluate(t["text"], hyp)
        out[t["take_id"]] = {"verdict": res["verdict"], "hyp": res["hyp_text"], "wer": float(res["wer"]), "duration_s": duration}
        if lit is not None:
            out[t["take_id"]]["lit"] = lit
    return out


def line_summary(line_id: str, scored: dict[str, dict]) -> dict:
    """Per line: the labels seen, the passing labels best first (lowest error), and whether any take passes."""
    mine = {k.split("~", 1)[1]: v for k, v in scored.items() if k.split("~", 1)[0] == line_id}
    passing = sorted((lab for lab, v in mine.items() if v["verdict"] == "ok"), key=lambda lab: (mine[lab]["wer"], lab))
    return {"line_id": line_id, "labels": sorted(mine), "passing": passing, "solved": bool(passing)}


def _probe(path: str) -> tuple[float, float]:
    import numpy as np
    import soundfile as sf
    audio, rate = sf.read(path, dtype="float32", always_2d=False)
    audio = audio.mean(axis=1) if getattr(audio, "ndim", 1) > 1 else audio
    return len(audio) / float(rate), float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--takes", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--literal", action="store_true", help="also run the language-model-free CTC listener (stored as lit)")
    args = ap.parse_args(argv)
    takes = json.loads(args.takes.read_text(encoding="utf-8"))
    literal = None
    if args.literal:
        from run import ctc_literal
        literal = ctc_literal.ctc_transcriber()
    scored = score_takes(takes, tts_verify.whisper_transcriber(), _probe, literal)
    tmp = args.out.with_name(args.out.name + ".tmp")
    tmp.write_text(json.dumps(scored, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
