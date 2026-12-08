"""A second Hungarian ASR opinion next to the Whisper gate (README III.4).

The Whisper gate (``run.tts_verify``) is the only judge of intelligibility we
have, and Whisper large-v3 itself is wrong on ~17.5 % of Hungarian speech, so a
second, independent Hungarian model lets us tell a real synthesis error from an
ASR error.  ``buzz_transcriber`` mirrors ``whisper_transcriber`` (a list of WAV
paths -> list of hypothesis strings) so ``run.tts_verify``/``run.apply_review``
can swap one for the other; the model is ``BuzzASR/hungarian`` (a Whisper
large-v3 Hungarian fine-tune, MIT), pinned in ``run/bootstrap.py``.

    python -m run.asr_alt --sample 40 --seed 1 [--out FILE]

The CLI draws N random round-2 clips, transcribes the first raw Drama 3 take of
each with BOTH engines (the Whisper gate model and BuzzASR), and writes a TSV of
``id, ref, whisper_hyp, whisper_wer, whisper_verdict, buzz_hyp, buzz_wer,
buzz_verdict, agree``.  ``*_wer`` is the plain word error rate of the hypothesis
against the reference (``tts_verify.error_rate``), not the length-normalised
violation the gate stores; the verdicts come from ``tts_verify.evaluate`` and
``agree`` is the normalised cross-engine agreement (``agreement``).

Pure helpers (``agreement``, ``disagreement_flag``) import nothing heavy: torch
and transformers live only in the RVC venv, so they are imported inside the
transcriber factory.
"""

from __future__ import annotations

import argparse
import csv
import gc
import json
import random
import sys
from pathlib import Path

from common import paths
from run import tts_verify

MODEL_DIR = paths.THIRDPARTY / "buzzasr-hungarian"
LANGUAGE = tts_verify.LANGUAGE
RATE = tts_verify.RATE
MAX_SECONDS = tts_verify.MAX_SECONDS
DEFAULT_BATCH_SIZE = 4
DEFAULT_SAMPLE = 40

ROUND = 31                     # review v2 round 2 clips (candidates.json)
CAND_DIR = paths.STATE / "review" / "fix_work" / "cands"
CANDIDATES = paths.STATE / "review" / "candidates.json"
LINES = paths.STATE / "lines.tsv"
DEFAULT_OUT = paths.STATE / "review" / "asr_alt_sample.tsv"
RAW_TAKES = ("d3_a151.wav", "d3_a152.wav", "d3_a153.wav")

COLUMNS = ("id", "ref", "whisper_hyp", "whisper_wer", "whisper_verdict",
           "buzz_hyp", "buzz_wer", "buzz_verdict", "agree")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def word_error(reference, hypothesis) -> float:
    """Plain word error rate on the shared normalisation (0.0 = identical)."""
    ref_words = tts_verify.normalise(reference).split()
    hyp_words = tts_verify.normalise(hypothesis).split()
    return tts_verify.error_rate(ref_words, hyp_words)


def agreement(hyp_a, hyp_b) -> float:
    """How much two engines agree, 0..1 (1.0 = the same normalised words).

    The edit distance of the two word sequences over the longer sequence's
    length (``tts_verify.error_rate`` divides by the reference only, which would
    make the score asymmetric), so the value is symmetric and cannot leave
    0..1.  Accents are significant (``árvíz`` != ``arviz``), punctuation is not.
    """
    words_a = tts_verify.normalise(hyp_a).split()
    words_b = tts_verify.normalise(hyp_b).split()
    longest = max(len(words_a), len(words_b))
    if not longest:
        return 1.0
    distance = tts_verify.edit_distance(words_a, words_b)
    return 1.0 - distance / longest


def disagreement_flag(verdict_a, verdict_b) -> bool:
    """True when the two verdicts differ (``ok`` vs ``bad``)."""
    return (verdict_a or "").strip().lower() != (verdict_b or "").strip().lower()


# ---------------------------------------------------------------------------
# BuzzASR (needs torch + transformers, present only in the RVC venv)
# ---------------------------------------------------------------------------

def buzz_transcriber(model_dir: Path | None = None, *, rate: int = RATE,
                     batch_size: int = DEFAULT_BATCH_SIZE, workers: int = 2,
                     device: str | None = None):
    """Build a batch transcriber: a list of WAV paths -> Hungarian texts.

    Same interface as ``run.tts_verify.whisper_transcriber`` so the two engines
    are interchangeable.  The device defaults to CUDA when torch sees one
    (``CUDA_VISIBLE_DEVICES=`` hides it, which is how CPU-only runs are made);
    fp16 is used on CUDA and fp32 on CPU because fp16 decoding is unstable on
    CPUs.  ``forced_decoder_ids`` from the repo's generation config is cleared:
    the language is passed explicitly at generate time, the same way the
    Whisper gate does it.
    """
    import librosa
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    folder = Path(model_dir) if model_dir is not None else MODEL_DIR
    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    processor = WhisperProcessor.from_pretrained(folder)
    model = WhisperForConditionalGeneration.from_pretrained(
        folder, torch_dtype=dtype).to(device).eval()
    model.generation_config.forced_decoder_ids = None

    def transcribe(clips) -> list[str]:
        targets = [Path(clip) for clip in clips]

        class Audios(torch.utils.data.Dataset):
            def __len__(self):
                return len(targets)

            def __getitem__(self, index):
                audio, _ = librosa.load(str(targets[index]), sr=rate, mono=True)
                return audio[: int(MAX_SECONDS * rate)]

        loader = torch.utils.data.DataLoader(
            Audios(), batch_size=batch_size, num_workers=workers,
            collate_fn=lambda items: items)
        texts: list[str] = []
        for audios in loader:
            features = processor(audios, sampling_rate=rate,
                                 return_tensors="pt").input_features
            with torch.inference_mode():
                ids = model.generate(features.to(device, dtype),
                                     language=LANGUAGE, task="transcribe",
                                     num_beams=1, max_new_tokens=220)
            texts.extend(" ".join(text.split()) for text in
                         processor.batch_decode(ids, skip_special_tokens=True))
        return texts

    return transcribe


# ---------------------------------------------------------------------------
# Sampling the round-2 clips
# ---------------------------------------------------------------------------

def load_references(lines: Path = LINES) -> dict[str, str]:
    """Map line id -> Hungarian source text from ``state/lines.tsv``."""
    references: dict[str, str] = {}
    with Path(lines).open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            line_id = (row.get("id") or "").strip()
            if line_id:
                references[line_id] = row.get("hungarian") or ""
    return references


def raw_take(clip_id: str, take_dir: Path = CAND_DIR) -> Path | None:
    """The first raw Drama 3 take of a clip (``d3_a151`` before 152/153)."""
    for name in RAW_TAKES:
        candidate = Path(take_dir) / clip_id / name
        if candidate.is_file():
            return candidate
    return None


def round_clips(candidates: Path = CANDIDATES, take_dir: Path = CAND_DIR,
                references: dict[str, str] | None = None,
                round_number: int = ROUND) -> list[tuple[str, Path, str]]:
    """``(id, raw take, reference)`` for every usable round-2 clip, sorted by id."""
    references = load_references() if references is None else references
    data = json.loads(Path(candidates).read_text(encoding="utf-8"))
    usable = []
    for clip_id in sorted(data):
        if data[clip_id].get("round") != round_number:
            continue
        reference = references.get(clip_id)
        take = raw_take(clip_id, take_dir)
        if reference and take is not None:
            usable.append((clip_id, take, reference))
    return usable


def transcribe_in_chunks(transcribe, clips, chunk: int = 8) -> list[str]:
    """Run a batch transcriber over ``clips`` in chunks (progress on stderr)."""
    texts: list[str] = []
    for start in range(0, len(clips), chunk):
        texts.extend(transcribe(clips[start:start + chunk]))
        print(f"  transcribed {min(start + chunk, len(clips))}/{len(clips)}",
              file=sys.stderr, flush=True)
    return texts


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_rows(clips, *, whisper_factory, buzz_factory) -> list[dict]:
    """Transcribe one engine at a time: on CPU both models are ~6 GB of RAM."""
    paths_list = [take for _, take, _ in clips]
    whisper_hyps = transcribe_in_chunks(whisper_factory(), paths_list)
    gc.collect()
    buzz_hyps = transcribe_in_chunks(buzz_factory(), paths_list)
    rows = []
    for (clip_id, _take, reference), whisper_hyp, buzz_hyp in zip(
            clips, whisper_hyps, buzz_hyps):
        whisper_eval = tts_verify.evaluate(reference, whisper_hyp)
        buzz_eval = tts_verify.evaluate(reference, buzz_hyp)
        rows.append({
            "id": clip_id,
            "ref": reference,
            "whisper_hyp": whisper_hyp,
            "whisper_wer": f"{word_error(reference, whisper_hyp):.4f}",
            "whisper_verdict": whisper_eval["verdict"],
            "buzz_hyp": buzz_hyp,
            "buzz_wer": f"{word_error(reference, buzz_hyp):.4f}",
            "buzz_verdict": buzz_eval["verdict"],
            "agree": f"{agreement(whisper_hyp, buzz_hyp):.4f}",
        })
    return rows


def write_table(rows, path: Path = DEFAULT_OUT) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as sink:
        writer = csv.DictWriter(sink, fieldnames=COLUMNS, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    return path


def summarise(rows) -> str:
    """Verdict agreement, mean WER of each engine, the 5 biggest disagreements."""
    if not rows:
        return "no rows"
    same = sum(1 for row in rows
               if not disagreement_flag(row["whisper_verdict"], row["buzz_verdict"]))
    whisper_wer = sum(float(row["whisper_wer"]) for row in rows) / len(rows)
    buzz_wer = sum(float(row["buzz_wer"]) for row in rows) / len(rows)
    lines = [
        f"rows: {len(rows)}",
        f"verdicts agree: {same}/{len(rows)} ({same / len(rows):.0%})",
        f"mean WER: whisper {whisper_wer:.3f}, buzz {buzz_wer:.3f}",
        "5 biggest disagreements (|whisper_wer - buzz_wer|):",
    ]
    ranked = sorted(rows, key=lambda row: -abs(float(row["whisper_wer"])
                                               - float(row["buzz_wer"])))[:5]
    for row in ranked:
        lines.append(
            f"  {row['id']}: ref={row['ref'][:60]!r} whisper="
            f"{row['whisper_hyp'][:40]!r} ({row['whisper_wer']}, "
            f"{row['whisper_verdict']}) buzz={row['buzz_hyp'][:40]!r} "
            f"({row['buzz_wer']}, {row['buzz_verdict']}) "
            f"agree={row['agree']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=int, default=DEFAULT_SAMPLE,
                        help=f"random clips to transcribe (default {DEFAULT_SAMPLE})")
    parser.add_argument("--seed", type=int, default=1, help="sampling seed (default 1)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help=f"output TSV (default {DEFAULT_OUT})")
    parser.add_argument("--candidates", type=Path, default=CANDIDATES)
    parser.add_argument("--take-dir", type=Path, default=CAND_DIR)
    parser.add_argument("--lines", type=Path, default=LINES)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--whisper-model", type=Path, default=None,
                        help="Whisper model dir (default: the tts_verify gate model)")
    parser.add_argument("--buzz-model", type=Path, default=None,
                        help=f"BuzzASR model dir (default {MODEL_DIR})")
    args = parser.parse_args(argv)

    clips = round_clips(args.candidates, args.take_dir,
                        load_references(args.lines))
    if not clips:
        print("no usable round-2 clips", file=sys.stderr)
        return 2
    chosen = random.Random(args.seed).sample(clips, min(args.sample, len(clips)))
    chosen.sort(key=lambda item: item[0])
    print(f"sampling {len(chosen)} of {len(clips)} round-2 clips "
          f"(seed {args.seed})", file=sys.stderr)

    whisper_factory = lambda: tts_verify.whisper_transcriber(  # noqa: E731
        args.whisper_model, batch_size=args.batch_size, workers=args.workers)
    buzz_factory = lambda: buzz_transcriber(  # noqa: E731
        args.buzz_model, batch_size=args.batch_size, workers=args.workers)
    rows = build_rows(chosen, whisper_factory=whisper_factory,
                      buzz_factory=buzz_factory)
    out = write_table(rows, args.out)
    print(f"wrote {out}")
    print(summarise(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
