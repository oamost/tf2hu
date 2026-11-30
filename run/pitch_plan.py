"""RVC pitch (transpose) per speaker from RMVPE, the f0 extractor RVC itself uses (CPU).

Why: ``pipeline.rvc_sweep`` estimated the transpose with librosa pyin, which reads the gravelly originals (Heavy, ...) an
octave high; 13/17 speakers landed on the +4 clamp and the converted voices came out thin/high (Heavy +3.3 st over the
original by RMVPE).  This script measures, per speaker, the median RMVPE f0 of ``--clips`` original speech clips (the
sweep's sha order), the current TTS takes and the current RVC outputs, and proposes ``new_pitch`` =
round(12 * log2(f0_original / f0_tts)), clamped to +-12.

    thirdparty/rvc_env/bin/python -m run.pitch_plan [--speaker X] [--clips 40] [--jobs 6] [--apply]

Writes ``state/review/pitch_plan.tsv`` and ``state/review/pitch_offsets.json`` (converted vs original, semitones, read by
run.review_ready).  ``--apply`` writes the new pitch into ``state/rvc_params/<speaker>.json`` (old file kept as
``.json.prev``); nothing is converted here - the RVC re-conversion is a GPU step.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from run.tts_batch import output_path, read_rows, relative_clip  # noqa: E402

RVC_DIR = paths.THIRDPARTY / "rvc"
LIMIT = 12
_MODEL = None


def _f0(path: str):
    """Voiced RMVPE f0 values (Hz) of one file; the model is loaded once per worker process."""
    global _MODEL
    import librosa
    import numpy as np
    if _MODEL is None:
        sys.path.insert(0, str(RVC_DIR))
        import torch
        torch.set_num_threads(2)
        from infer.rmvpe import RMVPE
        _MODEL = RMVPE(str(RVC_DIR / "assets" / "rmvpe" / "rmvpe.pt"), is_half=False, device="cpu")
    y, _ = librosa.load(path, sr=16000, mono=True)
    if len(y) < 4000:
        return np.zeros(0)
    f = _MODEL.infer_from_audio(y, thred=0.03)
    return f[f > 0]


def semitones(a: float | None, b: float | None) -> float | None:
    return 12 * math.log2(a / b) if a and b else None


def propose(f0_en: float | None, f0_tts: float | None, current: int) -> int:
    st = semitones(f0_en, f0_tts)
    return current if st is None else max(-LIMIT, min(LIMIT, int(round(st))))


def main(argv=None) -> int:
    import numpy as np
    from pipeline.rvc_sweep import pick_clips
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--speaker")
    parser.add_argument("--clips", type=int, default=40)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    table = read_rows(paths.STATE / "lines.tsv")
    speakers = sorted({r["speaker"] for r in table if r.get("rule") == "tts"})
    if args.speaker:
        speakers = [args.speaker]
    plan = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for spk in speakers:
            human = lambda r: not any(d in r["path"] for d in ("vo/mvm/norm/", "vo/mvm/mght/"))   # robot lines have their own model
            refs = [(r["id"], paths.INPUT / r["path"]) for r in table if r["speaker"] == spk and r.get("category") == "speech"
                    and r.get("id") and human(r) and (paths.INPUT / r["path"]).is_file()]
            refs = [str(p) for _, p in pick_clips(refs, args.clips)]
            rows = [r for r in table if r["speaker"] == spk and r.get("rule") == "tts" and human(r)]
            tts = [str(output_path(spk, r["path"])) for r in rows if output_path(spk, r["path"]).is_file()][:args.clips]
            conv = [str(paths.CONVERTED / spk / (relative_clip(r["path"]) + ".wav")) for r in rows]
            conv = [c for c in conv if Path(c).is_file()][:args.clips]
            med = lambda files: float(np.median(np.concatenate(list(pool.map(_f0, files))))) if files else None
            f_en, f_tts, f_conv = med(refs), med(tts), med(conv)
            params_file = paths.STATE / "rvc_params" / f"{spk}.json"
            params = json.loads(params_file.read_text(encoding="utf-8")) if params_file.is_file() else {"pitch": 0}
            new = propose(f_en, f_tts, int(params.get("pitch", 0)))
            off = semitones(f_conv, f_en)
            plan.append((spk, f_en, f_tts, f_conv, int(params.get("pitch", 0)), new, off))
            print(f"{spk:14s} EN {f_en or 0:5.0f} Hz  TTS {f_tts or 0:5.0f}  RVC {f_conv or 0:5.0f}  RVC-EN {off if off is not None else 0:+5.1f} st  "
                  f"pitch {params.get('pitch')} -> {new}", flush=True)
            if args.apply and new != int(params.get("pitch", 0)):
                if params_file.is_file():
                    shutil.copy2(params_file, params_file.with_suffix(".json.prev"))
                params["pitch"] = new
                params_file.write_text(json.dumps(params, indent=2) + "\n", encoding="utf-8")
    review = paths.STATE / "review"
    fmt = lambda v, d=1: "" if v is None else f"{v:.{d}f}"
    handle, name = tempfile.mkstemp(dir=review, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(("speaker", "f0_en", "f0_tts", "f0_rvc", "pitch_now", "pitch_new", "rvc_vs_en_st"))
        w.writerows((s, fmt(a, 0), fmt(b, 0), fmt(c, 0), p, n, fmt(o)) for s, a, b, c, p, n, o in plan)
    os.replace(name, review / "pitch_plan.tsv")
    offsets_file = review / "pitch_offsets.json"
    offsets = json.loads(offsets_file.read_text(encoding="utf-8")) if offsets_file.is_file() else {}
    offsets.update({s: round(o, 1) for s, *_, o in plan if o is not None})
    offsets["_note"] = "converted-vs-original median f0 (RMVPE, run.pitch_plan); rerun after the RVC re-conversion"
    offsets_file.write_text(json.dumps(offsets, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
