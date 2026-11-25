"""Automatic intelligibility gate for the generated Hungarian Drama 3 clips (README III.4/P.3).

Listening is not an option at 11k clips, so every accepted take is transcribed
back with Whisper and compared against the text it was synthesised from: a take
whose words come back differently was mispronounced, clipped or swallowed by the
model.  The measurement is deliberately dumb and deterministic -- greedy
decoding, Hungarian, one normalisation shared by reference and hypothesis -- so
the numbers are comparable across speakers and across retakes.

    python -m run.tts_verify --speaker heavy [--lines TSV] [--threshold 0.4]
        [--limit N] [--max-attempts 3] [--emit-retry FILE]

A row is ``ok`` when its error is within the threshold and ``bad`` otherwise.
``--emit-retry`` turns the bad rows into an id list for ``run.tts_batch
--only-ids``; rows that are still bad after ``--max-attempts`` are recorded in
``state/tts_failed.tsv`` with their best error, and their audio is never
deleted -- a human can still pick a take by ear later.

The verify table is appended to, never rewritten: the per-take evidence stays,
the newest row of an id is the current one, and the retake counter is the
highest attempt seen plus one.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path

import paths
from run import tts_batch as batch

COLUMNS = ("id", "path", "ref_text", "hyp_text", "wer", "metric", "verdict",
           "attempt")
FAILED_COLUMNS = ("speaker", "id", "path", "best_wer")
DEFAULT_THRESHOLD = 0.4
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BATCH_SIZE = 16
CER_BELOW_WORDS = 3        # a shorter reference is measured in characters
MODEL_DIR = paths.THIRDPARTY / "whisper-large-v3"
RATE = 16000
MAX_SECONDS = 30.0
LANGUAGE = "hu"

BRACKET_TAG = re.compile(r"\[[^\]]*\]")
ANGLE_TAG = re.compile(r"<[^>]*>")
BREAKS = ("P", "Z", "C", "S")   # punctuation, separators, control, symbols


# ---------------------------------------------------------------------------
# Normalisation and distance
# ---------------------------------------------------------------------------

def normalise(text) -> str:
    """Lower case, drop ``[...]``/``<...>`` markup, punctuation breaks words.

    Hungarian accents are part of the words and are kept: ``árvíz`` must not
    match ``arviz``.  Punctuation and symbols become spaces instead of
    disappearing, so ``szó—szó`` stays two words.
    """
    text = unicodedata.normalize("NFC", str(text or "")).lower()
    text = BRACKET_TAG.sub(" ", text)
    text = ANGLE_TAG.sub(" ", text)
    broken = "".join(" " if unicodedata.category(char).startswith(BREAKS) else char
                     for char in text)
    return " ".join(unicodedata.normalize("NFC", broken).split())


def edit_distance(reference, hypothesis) -> int:
    """Levenshtein distance between two sequences (words, characters)."""
    if not reference:
        return len(hypothesis)
    if not hypothesis:
        return len(reference)
    previous = list(range(len(hypothesis) + 1))
    for row, ref_item in enumerate(reference, 1):
        current = [row]
        for column, hyp_item in enumerate(hypothesis, 1):
            current.append(min(previous[column] + 1, current[column - 1] + 1,
                               previous[column - 1] + (ref_item != hyp_item)))
        previous = current
    return previous[-1]


def error_rate(reference, hypothesis) -> float:
    """Distance over reference length; an empty reference is 0 or 1, never 0/0."""
    if not reference:
        return 0.0 if not hypothesis else 1.0
    return edit_distance(reference, hypothesis) / len(reference)


def evaluate(reference_text, hypothesis_text, threshold: float = DEFAULT_THRESHOLD) -> dict:
    """Score one clip: normalised text, error, metric and verdict."""
    reference = normalise(reference_text)
    hypothesis = normalise(hypothesis_text)
    ref_words, hyp_words = reference.split(), hypothesis.split()
    if len(ref_words) < CER_BELOW_WORDS:
        metric = "cer"
        value = error_rate(list(reference.replace(" ", "")),
                           list(hypothesis.replace(" ", "")))
    else:
        metric = "wer"
        value = error_rate(ref_words, hyp_words)
    return {"ref_text": reference, "hyp_text": hypothesis, "wer": value,
            "metric": metric, "verdict": "ok" if value <= threshold else "bad"}


# ---------------------------------------------------------------------------
# Whitelist of rows and the attempt counter
# ---------------------------------------------------------------------------

def select_rows(rows, speaker: str) -> list[dict]:
    """Speech/tts rows of one speaker, one per id, in table order.

    A row whose rule is not ``tts`` is somebody else's clip (a copy, a
    non-speech rule) and is not touched by the gate.
    """
    selected, seen = [], set()
    for row in rows:
        row_speaker = (row.get("speaker") or "").strip()
        if row_speaker and row_speaker != speaker:
            continue
        if not batch.is_speech_tts(row) or not row.get("id") or not row.get("path"):
            continue
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        selected.append(row)
    return selected


def reads_as_int(value) -> int | None:
    text = (value or "").strip() if isinstance(value, str) else value
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def next_attempt(rows) -> int:
    """The retake number for this pass: highest attempt seen plus one."""
    seen = [attempt for attempt in (reads_as_int(row.get("attempt")) for row in rows)
            if attempt is not None]
    return max(seen) + 1 if seen else 0


def best_error(rows, line_id: str) -> float:
    """Lowest error ever measured for a line (its best take so far)."""
    values = []
    for row in rows:
        if row.get("id") != line_id:
            continue
        try:
            values.append(float(row.get("wer")))
        except (TypeError, ValueError):
            continue
    return min(values) if values else 0.0


# ---------------------------------------------------------------------------
# Small TSV helpers (the failed list survives across runs and speakers)
# ---------------------------------------------------------------------------

def read_table(path: Path) -> list[dict]:
    return batch.read_rows(path) if Path(path).is_file() else []


def merge_failed(path: Path, entries) -> None:
    """Keep earlier failures, replace by (speaker, id), write sorted."""
    merged = {}
    for row in read_table(path):
        if row.get("id"):
            merged[(row.get("speaker") or "", row["id"])] = row
    for entry in entries:
        merged[entry[:2]] = dict(zip(FAILED_COLUMNS, entry))
    if not merged:
        return
    batch.write_tsv(Path(path), FAILED_COLUMNS,
                    [tuple(row.get(column, "") for column in FAILED_COLUMNS)
                     for row in (merged[key] for key in sorted(merged))])


# ---------------------------------------------------------------------------
# Whisper (the only part that needs the GPU)
# ---------------------------------------------------------------------------

def whisper_transcriber(model_dir: Path | None = None, *, rate: int = RATE,
                        batch_size: int = DEFAULT_BATCH_SIZE,
                        workers: int = 4):
    """Build a batch transcriber: a list of WAV paths -> Hungarian texts.

    Same recipe as ``mapping.asr_english`` (Whisper large-v3, fp16, greedy) so
    the gate measures the same thing the English transcripts did.  Imported
    here, inside the factory, because torch lives only in the RVC venv.
    """
    import librosa
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    folder = Path(model_dir) if model_dir is not None else MODEL_DIR
    processor = WhisperProcessor.from_pretrained(folder)
    model = WhisperForConditionalGeneration.from_pretrained(
        folder, torch_dtype=torch.float16).to("cuda").eval()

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
                ids = model.generate(features.to("cuda", torch.float16),
                                     language=LANGUAGE, task="transcribe",
                                     num_beams=1, max_new_tokens=220)
            texts.extend(" ".join(text.split()) for text in
                         processor.batch_decode(ids, skip_special_tokens=True))
        return texts

    return transcribe


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

def run(*, speaker: str, lines: Path | None = None,
        threshold: float = DEFAULT_THRESHOLD, limit: int | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS, emit_retry: Path | None = None,
        transcribe=None, batch_size: int = DEFAULT_BATCH_SIZE,
        state_root: Path | None = None, tts_root: Path | None = None) -> int:
    """Verify one speaker's generated clips; returns 0 (the result is a table)."""
    if not batch.SLUG.match(speaker):
        raise ValueError("speaker must be a lowercase slug")
    if threshold < 0:
        raise ValueError("threshold must not be negative")
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    if limit is not None and limit < 0:
        raise ValueError("limit must not be negative")
    state = Path(state_root) if state_root is not None else paths.STATE
    tts = Path(tts_root) if tts_root is not None else paths.TTS
    source = Path(lines) if lines is not None else state / "lines.tsv"

    rows = select_rows(batch.read_rows(source), speaker)
    planned = [(row, batch.output_path(speaker, row["path"], tts)) for row in rows]
    present = [pair for pair in planned if pair[1].is_file()]
    missing = len(planned) - len(present)
    if limit is not None:
        present = present[:limit]

    table = state / "tts_verify" / f"{speaker}.tsv"
    history = read_table(table)
    attempt = next_attempt(history)

    if present:
        transcriber = transcribe if transcribe is not None else whisper_transcriber(
            batch_size=batch_size)
        hypotheses = transcriber([clip for _, clip in present])
        if len(hypotheses) != len(present):
            raise ValueError("transcriber returned "
                             f"{len(hypotheses)} texts for {len(present)} clips")
    else:
        hypotheses = []

    scored = []
    for (row, clip), hypothesis in zip(present, hypotheses):
        reference = (row.get("hungarian") or row.get("tts_text") or "").strip()
        result = evaluate(reference, hypothesis, threshold)
        scored.append({"id": row["id"], "path": str(clip),
                       "ref_text": result["ref_text"],
                       "hyp_text": result["hyp_text"], "wer": result["wer"],
                       "metric": result["metric"], "verdict": result["verdict"],
                       "attempt": attempt})

    batch.append_tsv(table, COLUMNS,
                     [(item["id"], item["path"], item["ref_text"], item["hyp_text"],
                       f"{item['wer']:.4f}", item["metric"], item["verdict"],
                       item["attempt"]) for item in scored])

    all_rows = history + [dict(item, wer=f"{item['wer']:.4f}") for item in scored]
    bad = [item for item in scored if item["verdict"] == "bad"]
    retry = [item for item in bad if item["attempt"] < max_attempts]
    exhausted = [item for item in bad if item["attempt"] >= max_attempts]
    mean = sum(item["wer"] for item in scored) / len(scored) if scored else 0.0
    metrics = {}
    for item in scored:
        metrics[item["metric"]] = metrics.get(item["metric"], 0) + 1

    print(f"speaker={speaker} clips={len(scored)} ok={len(scored) - len(bad)} "
          f"bad={len(bad)} mean_wer={mean:.3f} threshold={threshold} "
          f"attempt={attempt} missing={missing} "
          f"metrics={','.join(f'{key}:{value}' for key, value in sorted(metrics.items())) or '-'}")
    if bad:
        head = ", ".join(f"{item['id']}({item['wer']:.3f})" for item in bad[:5])
        print(f"bad: {head}{' ...' if len(bad) > 5 else ''}")

    if emit_retry is not None:
        target = Path(emit_retry)
        target.parent.mkdir(parents=True, exist_ok=True)
        ids = [item["id"] for item in retry]
        target.write_text("".join(f"{line_id}\n" for line_id in ids), encoding="utf-8")
        merge_failed(state / "tts_failed.tsv",
                     [(speaker, item["id"], item["path"], f"{best_error(all_rows, item['id']):.4f}")
                      for item in exhausted])
        print(f"retry={len(ids)} next_attempt={attempt + 1} "
              f"failed_after={len(exhausted)} file={target}")
    return 0


def main(argv=None, *, transcribe=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speaker", required=True, help="speaker slug")
    parser.add_argument("--lines", type=Path, default=None,
                        help="row source (default: paths.STATE/lines.tsv)")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                        help="highest error still counted as ok (default 0.4)")
    parser.add_argument("--limit", type=int, default=None,
                        help="verify at most N clips of the speaker")
    parser.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS,
                        help="retakes after which a bad line counts as failed")
    parser.add_argument("--emit-retry", type=Path, default=None,
                        help="write the ids to re-synthesise, one per line")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE,
                        help="clips per Whisper batch (default 16)")
    args = parser.parse_args(argv)
    if not batch.SLUG.match(args.speaker):
        parser.error("speaker must be a lowercase slug")
    if args.threshold < 0:
        parser.error("--threshold must not be negative")
    if args.max_attempts < 1:
        parser.error("--max-attempts must be positive")
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if args.lines is not None and not args.lines.is_file():
        parser.error(f"lines table not found: {args.lines}")
    return run(speaker=args.speaker, lines=args.lines, threshold=args.threshold,
               limit=args.limit, max_attempts=args.max_attempts,
               emit_retry=args.emit_retry, transcribe=transcribe,
               batch_size=args.batch_size)


if __name__ == "__main__":
    sys.exit(main())
