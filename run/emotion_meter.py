"""CPU emotion meter: arousal / dominance / valence of the original and the Hungarian take (owner 2026-12-02).

Model: ``audeering/wav2vec2-large-robust-12-ft-emotion-msp-dim`` (MSP-Podcast dimensional emotion, CC-BY-NC-SA, personal use),
pinned in ``thirdparty/audeering-emotion/``.  Output of the model: arousal, dominance, valence, each ~0..1.

The meter is used as a DELTA (Hungarian minus English), never as an absolute reward: arousal and dominance carry the
delivery (shouted / flat); valence mostly follows the words and drifts between languages, so it is stored but not used.
A quiet original (arousal < CALM) is never flagged "flat".  ``rank`` orders alternative takes (the 3 Drama 3 candidates)
by their closeness to the original.

    python -m run.emotion_meter run [--speaker X] [--limit N] [--src out/preview/src_current]   # -> state/review/emotion_meter.tsv
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
from pathlib import Path

from common import paths

MODEL_DIR = paths.THIRDPARTY / "audeering-emotion"
RATE = 16000
MAX_SECONDS = 12.0
FLAT, OVER, CALM = -0.15, 0.20, 0.35
OUT = paths.STATE / "review" / "emotion_meter.tsv"
HEADER = ("id", "speaker", "en_a", "en_d", "en_v", "hu_a", "hu_d", "hu_v", "d_a", "d_d", "d_v", "verdict")


def compare(en: dict, hu: dict) -> dict:
    """Hungarian minus English per dimension (a, d, v)."""
    return {f"d_{k}": hu[k] - en[k] for k in ("a", "d", "v")}


def verdict(delta: dict, en_arousal: float | None = None) -> str:
    """``flat`` (Hungarian clearly calmer than a lively original), ``over`` (clearly more agitated), else ``ok``."""
    if delta["d_a"] <= FLAT and not (en_arousal is not None and en_arousal < CALM):
        return "flat"
    if delta["d_a"] >= OVER:
        return "over"
    return "ok"


def rank(en: dict, candidates: dict[str, dict]) -> list[str]:
    """Candidate names, best first: smallest distance to the original in arousal + dominance (valence ignored)."""
    def distance(c: dict) -> float:
        return abs(c["a"] - en["a"]) + abs(c["d"] - en["d"])
    return sorted(candidates, key=lambda name: (distance(candidates[name]), name))


def _build_model():
    import torch
    from torch import nn
    from transformers import Wav2Vec2Config, Wav2Vec2Model, Wav2Vec2PreTrainedModel

    class Head(nn.Module):
        def __init__(self, config):
            super().__init__()
            self.dense = nn.Linear(config.hidden_size, config.hidden_size)
            self.dropout = nn.Dropout(config.final_dropout)
            self.out_proj = nn.Linear(config.hidden_size, 3)

        def forward(self, x):
            return self.out_proj(self.dropout(torch.tanh(self.dense(self.dropout(x)))))

    class EmotionModel(Wav2Vec2PreTrainedModel):
        def __init__(self, config):
            super().__init__(config)
            self.wav2vec2 = Wav2Vec2Model(config)
            self.classifier = Head(config)
            self.post_init()

        def forward(self, input_values):
            hidden = self.wav2vec2(input_values)[0].mean(dim=1)
            return self.classifier(hidden)

    config = Wav2Vec2Config.from_pretrained(str(MODEL_DIR))
    model = EmotionModel.from_pretrained(str(MODEL_DIR), config=config)
    return model.eval(), torch


def load_audio(path: Path):
    """Mono float32 at 16 kHz, at most MAX_SECONDS; normalized like the model's feature extractor (zero mean, unit variance)."""
    import librosa
    import numpy as np
    y, _ = librosa.load(str(path), sr=RATE, mono=True, duration=MAX_SECONDS)
    if y.size < RATE // 4:
        y = np.pad(y, (0, RATE // 4 - y.size))
    return ((y - y.mean()) / np.sqrt(y.var() + 1e-7)).astype("float32")


def measure(model, torch, path: Path) -> dict:
    with torch.no_grad():
        out = model(torch.from_numpy(load_audio(path))[None, :])[0].tolist()
    return {"a": out[0], "d": out[1], "v": out[2]}     # model order: arousal, dominance, valence


def run(speaker: str | None, limit: int | None, src: Path) -> int:
    from run.tts_batch import read_rows, relative_clip
    model, torch = _build_model()
    torch.set_num_threads(max(1, (os.cpu_count() or 4) // 2))
    done = {}
    if OUT.is_file():
        done = {r["id"]: r for r in read_rows(OUT)}
    jobs = []
    for r in read_rows(paths.STATE / "lines.tsv"):
        if r["rule"] != "tts" or (speaker and r["speaker"] != speaker) or r.get("category") != "speech" or r["id"] in done:
            continue
        en = paths.INPUT / r["path"]
        hu = src / r["speaker"] / (relative_clip(r["path"]) + ".wav")
        if en.is_file() and hu.is_file():
            jobs.append((r, en, hu))
    if limit:
        jobs = jobs[:limit]
    print(f"clips to measure: {len(jobs)} (already done: {len(done)})", flush=True)
    rows = list(done.values())
    for n, (r, en_path, hu_path) in enumerate(jobs, 1):
        try:
            en, hu = measure(model, torch, en_path), measure(model, torch, hu_path)
        except Exception as error:   # one bad clip must not stop the batch
            print(f"skip {r['id']}: {str(error)[:80]}", flush=True)
            continue
        d = compare(en, hu)
        rows.append({"id": r["id"], "speaker": r["speaker"], **{f"en_{k}": f"{en[k]:.3f}" for k in "adv"},
                     **{f"hu_{k}": f"{hu[k]:.3f}" for k in "adv"}, **{k: f"{v:+.3f}" for k, v in d.items()},
                     "verdict": verdict(d, en["a"])})
        if n % 200 == 0 or n == len(jobs):
            _write(rows)
            print(f"progress {n}/{len(jobs)}", flush=True)
    _write(rows)
    return 0


def _write(rows: list[dict]) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=OUT.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: r["id"]))
    os.replace(tmp, OUT)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=("run",))
    parser.add_argument("--speaker")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--src", default=str(paths.DATA / "out" / "preview" / "src_current"))
    args = parser.parse_args(argv)
    return run(args.speaker, args.limit, Path(args.src))


if __name__ == "__main__":
    sys.exit(main())
