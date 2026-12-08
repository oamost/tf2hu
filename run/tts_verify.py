"""Automatic intelligibility gate for the generated Hungarian Drama 3 clips (README III.4/P.3).

Listening is not an option at 11k clips, so every accepted take is transcribed
back with Whisper and compared against the text it was synthesised from: a take
whose words come back differently was mispronounced, clipped or swallowed by the
model.  The measurement is deliberately dumb and deterministic -- greedy
decoding, Hungarian, one normalisation shared by reference and hypothesis -- so
the numbers are comparable across speakers and across retakes.

    python -m run.tts_verify --speaker heavy [--lines TSV] [--threshold 0.4]
        [--limit N] [--max-attempts 3] [--emit-retry FILE]

The verdict is length-aware (``limit_for``): a flat limit is lenient (published
ASR-based filters use 0.10-0.20), a per-clip word error rate on a 1-3 word
reference is quantised (0/1, 0/.5/1) and Whisper large-v3 itself has ~17.5 %
WER on Hungarian, so short shouted clips need their own rule:

    1 word    exact match, otherwise CER <= 0.20
    2-3 words WER <= 0.34
    4-8 words WER <= 0.25
    9+ words  WER <= 0.20 AND CER <= 0.15 (the larger relative violation is the
              recorded error, 1.0 = exactly on the limit)

``--threshold X`` overrides all of that for every length (the old flat rule).
The applied metric and limit are written into the table, so a row explains its
own verdict.

A row is ``ok`` when its error is within the limit and ``bad`` otherwise.
``--emit-retry`` turns the bad rows into an id list for ``run.tts_batch
--only-ids``; rows that are still bad after ``--max-attempts`` are recorded in
``state/tts_failed.tsv`` with their best error, and their audio is never
deleted -- a human can still pick a take by ear later.

A retake is not trusted just because it is newer: when the verified take is
worse than the best earlier take of the same line, the two are swapped (the new
wav is archived as ``_takes/<stem>.attempt<K>.wav``, the best earlier take goes
back to the final path) and the row is marked ``swapped=1``.  No audio is
deleted.

The verify table is appended to, never rewritten: the per-take evidence stays,
the newest row of an id is the current one, and the retake counter is the
highest attempt seen plus one.  A table written by an older version (fewer
columns) is migrated once by padding the missing columns, so old tables stay
readable.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple

from common.hu_phon import phon_text

from common import paths
from run import tts_batch as batch

COLUMNS = ("id", "path", "ref_text", "hyp_text", "wer", "metric", "verdict",
           "attempt", "limit", "swapped")
FAILED_COLUMNS = ("speaker", "id", "path", "best_wer")
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BATCH_SIZE = 16
CER_BELOW_WORDS = 3        # only the explicit --threshold override keeps CER here
ONE_WORD_CER = 0.20        # 0-1 words: exact, otherwise a character error rate
SHORT_WORDS_WER = 0.34     # 2-3 words
MEDIUM_WORDS_WER = 0.25    # 4-8 words
LONG_WORDS_WER = 0.20      # 9+ words: both limits, see limit_for
LONG_WORDS_CER = 0.15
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


class Limits(NamedTuple):
    """The limits of one reference-length bucket (an unset limit is ``None``)."""

    metric: str
    wer: float | None
    cer: float | None

    def label(self) -> str:
        """The applied limit as written into the table: ``0.25`` or ``0.20/0.15``."""
        values = [value for value in (self.wer, self.cer) if value is not None]
        return "/".join(f"{value:.2f}" for value in values)


def limit_for(ref_words: int) -> Limits:
    """The verdict limits of a reference with ``ref_words`` normalised words.

    A 1-word reference is pinned exactly (a single character error is already
    0.2 of the phrase), 2-3 words are noisy so they get the loosest limit, and
    a long reference must be right in words *and* in letters.
    """
    if ref_words <= 1:                      # a tag-only reference falls here too
        return Limits("cer", None, ONE_WORD_CER)
    if ref_words <= 3:
        return Limits("wer", SHORT_WORDS_WER, None)
    if ref_words <= 8:
        return Limits("wer", MEDIUM_WORDS_WER, None)
    return Limits("wer+cer", LONG_WORDS_WER, LONG_WORDS_CER)


# ---- tolerant gate for lines of at most 3 words (pipeline v3; agent/reports/gate-short-lines.md: rule A or B2 or C or E2) ----
_ABBREV = {"dr": "doktor", "doki": "doktor", "prof": "professzor"}
_INTERJ = {"hehe", "haha", "hihi", "huhu", "jaj", "jajj", "haj", "ah", "ahh", "oh", "ohh", "uh", "uff", "ugh", "mm", "mmm",
           "hm", "hmm", "eh", "ehh", "aha", "ajj", "ujj", "pszt", "ssz"}
_INTERJ_CHARS = set("hajemou")


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def _toks(text) -> list[str]:
    return _fold(normalise(text)).split()


def _token_similar(a: str, b: str) -> bool:
    if a == b or _ABBREV.get(a, a) == _ABBREV.get(b, b):
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 2 and len(long) - len(short) == 1 and (long.startswith(short) or long.endswith(short))


def _same_tokens(x: list[str], y: list[str]) -> bool:
    return len(x) == len(y) and all(_token_similar(a, b) for a, b in zip(x, y))


def _interj(token: str) -> bool:
    return token in _INTERJ or re.fullmatch(r"(?:h[aeiou]){2,}h?", token) is not None or (len(token) <= 4 and set(token) <= _INTERJ_CHARS and bool(set(token) & set("haj")))


def tolerant_ok(reference_text, hypothesis_text) -> bool:
    """True for a 1-3 word line whose transcript is only a small ASR slip: accent-folded equal (A), an abbreviation / one
    extra short token / one-character prefix (B2), an interjection on both sides (C), or char CER <= 0.25 with word WER <= 0.5 (E2)."""
    ref, hyp = _toks(reference_text), _toks(hypothesis_text)
    if not 1 <= len(ref) <= 3 or not hyp:
        return False
    if ref == hyp or _same_tokens(ref, hyp):                                                   # A, B2 (equal / similar tokens)
        return True
    if len(ref) == len(hyp) + 1 and len(ref[-1]) <= 4 and any(_same_tokens(ref[:i] + ref[i + 1:], hyp) for i in range(len(ref))):
        return True                                                                           # B2: one extra short token on the reference side
    if len(hyp) == len(ref) + 1 and len(hyp[-1]) <= 4 and any(_same_tokens(ref, hyp[:i] + hyp[i + 1:]) for i in range(len(hyp))):
        return True                                                                           # B2: one extra short token in the transcript
    if all(_interj(t) for t in ref) and all(_interj(t) for t in hyp):                         # C
        return True
    r = [_ABBREV.get(t, t) for t in ref]
    h = [_ABBREV.get(t, t) for t in hyp]
    cer = edit_distance(list("".join(r)), list("".join(h))) / max(1, len("".join(r)))
    return cer <= 0.25 and error_rate(r, h) <= 0.5                                            # E2


def evaluate(reference_text, hypothesis_text, threshold: float | None = None) -> dict:
    """Score one clip: normalised text, error, metric, applied limit, verdict."""
    reference = normalise(reference_text)
    hypothesis = normalise(hypothesis_text)
    ref_words, hyp_words = reference.split(), hypothesis.split()
    wer = error_rate(ref_words, hyp_words)
    cer = error_rate(list(reference.replace(" ", "")),
                     list(hypothesis.replace(" ", "")))
    if threshold is not None:
        # explicit override: the old flat rule for every length
        if len(ref_words) < CER_BELOW_WORDS:
            metric, value, limits = "cer", cer, Limits("cer", None, threshold)
        else:
            metric, value, limits = "wer", wer, Limits("wer", threshold, None)
        ok = value <= threshold
    else:
        limits = limit_for(len(ref_words))
        if limits.wer is not None and limits.cer is not None:
            # both limits apply: the larger relative violation is the error
            metric = limits.metric
            value = max(wer / limits.wer, cer / limits.cer)
            ok = value <= 1.0
        elif limits.wer is not None:
            metric, value, ok = "wer", wer, wer <= limits.wer
        else:
            metric, value, ok = "cer", cer, cer <= limits.cer
    if not ok and reference.replace(" ", "") == hypothesis.replace(" ", ""):
        # Same letters, only the word boundaries differ ("ellenorzopont" / "ellenorzo pont"): the ASR's
        # spelling of a compound word, not a pronunciation error.
        metric, value, ok = "nospace", 0.0, True
    if not ok and phon_text(reference) == phon_text(hypothesis) and phon_text(reference):
        # Same sounds, different spelling ("toljátok" heard and written as "tojjátok"): not a pronunciation error.
        metric, value, ok = "phonetic", 0.0, True
    if not ok and threshold is None and tolerant_ok(reference_text, hypothesis_text):
        metric, ok = "tolerant", True                 # pipeline v3: a 1-3 word line that is only a small ASR slip
    return {"ref_text": reference, "hyp_text": hypothesis, "wer": value,
            "metric": metric, "limit": limits.label(),
            "verdict": "ok" if ok else "bad"}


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


def best_available(rows, line_id: str, attempt: int, clip: Path):
    """``(error, attempt)`` of the best earlier take whose archived FILE exists.

    The same audio can appear in several rows (a swapped-back take is recorded again under a later attempt),
    and its archive then carries the LATEST of those attempt numbers.  Ties on the error therefore prefer the
    highest attempt, and a candidate without a file is skipped instead of blocking the swap.
    """
    candidates = []
    for row in rows:
        if row.get("id") != line_id:
            continue
        earlier = reads_as_int(row.get("attempt"))
        if earlier is None or earlier >= attempt:
            continue
        if str(row.get("swapped")) == "1":
            # this row describes the RESTORED (older) take; the file named after its attempt is the rejected one
            continue
        try:
            candidates.append((round(float(row.get("wer")), 4), -earlier))
        except (TypeError, ValueError):
            continue
    for error, negative in sorted(set(candidates)):
        if take_file(Path(clip), -negative) is not None:
            return error, -negative
    return None


def row_of_attempt(rows, line_id: str, attempt: int):
    """The newest table row of ``line_id`` recorded at exactly ``attempt`` (or None)."""
    found = None
    for row in rows:
        if row.get("id") == line_id and reads_as_int(row.get("attempt")) == attempt:
            found = row
    return found


def best_earlier(rows, line_id: str, attempt: int):
    """``(error, attempt)`` of the best take of a line before ``attempt``."""
    best = None
    for row in rows:
        if row.get("id") != line_id:
            continue
        earlier = reads_as_int(row.get("attempt"))
        if earlier is None or earlier >= attempt:
            continue
        try:
            value = float(row.get("wer"))
        except (TypeError, ValueError):
            continue
        if best is None or value < best[0]:
            best = (value, earlier)
    return best


# ---------------------------------------------------------------------------
# Small TSV helpers (the failed list survives across runs and speakers)
# ---------------------------------------------------------------------------

def read_table(path: Path) -> list[dict]:
    return batch.read_rows(path) if Path(path).is_file() else []


def ensure_columns(path: Path) -> None:
    """Pad a table written by an older version with the new, empty columns.

    The evidence (every row, in order) is kept; only the header and the missing
    cells change, so an old table stays readable by both versions.
    """
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return
    with path.open(encoding="utf-8", newline="") as stream:
        header = next(csv.reader(stream, delimiter="\t"), [])
    if tuple(header) == COLUMNS:
        return
    rows = batch.read_rows(path)
    batch.write_tsv(path, COLUMNS,
                    [tuple(row.get(column) or "" for column in COLUMNS)
                     for row in rows])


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
# Keep the best take (a worse retake must not stay the final file)
# ---------------------------------------------------------------------------

def take_file(clip: Path, attempt: int) -> Path | None:
    """The archived wav of one attempt in ``_takes/``, if it is still there."""
    clip = Path(clip)
    folder = clip.parent / batch.TAKES_DIR
    exact = folder / f"{clip.stem}.attempt{attempt}{clip.suffix}"
    if exact.is_file():
        return exact
    variants = sorted(folder.glob(f"{clip.stem}.attempt{attempt}-*{clip.suffix}"))
    return variants[0] if variants else None


def free_name(path: Path) -> Path:
    """``path``, or the first ``-2``/``-3``/... variant that does not exist yet."""
    path = Path(path)
    candidate, counter = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}-{counter}{path.suffix}")
        counter += 1
    return candidate


def keep_best_take(clip: Path, new_error: float, attempt: int, best) -> bool:
    """Put the best earlier take back when the new one is worse; True if swapped.

    ``best`` is ``(error, attempt)`` of the earlier take with the lowest error.
    The new wav is archived as ``_takes/<stem>.attempt<attempt>.wav`` and the
    earlier one moves back to the final path; nothing is deleted.  A missing
    archived take (it is the final file already, or was never kept) means the
    swap already happened, so a second verify pass cannot swap twice.
    """
    clip = Path(clip)
    earlier_error, earlier_attempt = best
    if round(new_error, 4) <= round(earlier_error, 4) or not clip.is_file():
        return False
    source = take_file(clip, earlier_attempt)
    if source is None:
        return False
    takes = clip.parent / batch.TAKES_DIR
    takes.mkdir(parents=True, exist_ok=True)
    destination = free_name(takes / f"{clip.stem}.attempt{attempt}{clip.suffix}")
    os.replace(clip, destination)
    os.replace(source, clip)
    return True


# ---------------------------------------------------------------------------
# Whisper (the only part that needs the GPU)
# ---------------------------------------------------------------------------

def whisper_transcriber(model_dir: Path | None = None, *, rate: int = RATE,
                        batch_size: int = DEFAULT_BATCH_SIZE,
                        workers: int = 4, device: str | None = None):
    """Build a batch transcriber: a list of WAV paths -> Hungarian texts.

    Same recipe as ``mapping.asr_english`` (Whisper large-v3, fp16, greedy) so
    the gate measures the same thing the English transcripts did.  Imported
    here, inside the factory, because torch lives only in the RVC venv.  The
    device falls back to CPU in fp32 when torch sees no CUDA device (e.g.
    ``CUDA_VISIBLE_DEVICES=``), so the gate can also run without the GPU.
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
# Run
# ---------------------------------------------------------------------------

def run(*, speaker: str, lines: Path | None = None,
        threshold: float | None = None, limit: int | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS, emit_retry: Path | None = None,
        transcribe=None, batch_size: int = DEFAULT_BATCH_SIZE,
        state_root: Path | None = None, tts_root: Path | None = None,
        emit_only: bool = False, only_ids: Path | None = None) -> int:
    """Verify one speaker's generated clips; returns 0 (the result is a table)."""
    if not batch.SLUG.match(speaker):
        raise ValueError("speaker must be a lowercase slug")
    if threshold is not None and threshold < 0:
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
    if only_ids is not None:
        wanted = {line.strip() for line in Path(only_ids).read_text(encoding="utf-8").splitlines()
                  if line.strip()}
        present = [pair for pair in present if pair[0]["id"] in wanted]
    if limit is not None:
        present = present[:limit]
    if emit_only:
        present = []  # no transcription: the retry list comes from the table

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
                       "metric": result["metric"], "limit": result["limit"],
                       "verdict": result["verdict"], "attempt": attempt,
                       "swapped": 0})

    kept = 0
    if attempt > 0:
        for item in scored:
            best = best_available(history, item["id"], attempt, Path(item["path"]))
            if best is not None and keep_best_take(Path(item["path"]), item["wer"],
                                                   attempt, best):
                item["swapped"] = 1
                kept += 1
                # The final file is the EARLIER take again, so the newest row must describe that
                # take (its verdict/error/transcript); otherwise every consumer of the table
                # (status, fallback selection) would treat a good clip as bad.
                restored = row_of_attempt(history, item["id"], best[1])
                if restored is not None:
                    item["wer"] = float(restored["wer"])
                    item["verdict"] = restored.get("verdict") or item["verdict"]
                    item["metric"] = restored.get("metric") or item["metric"]
                    item["hyp_text"] = restored.get("hyp_text", item["hyp_text"])
                    item["limit"] = restored.get("limit", item["limit"])

    if scored:
        ensure_columns(table)
        batch.append_tsv(table, COLUMNS,
                         [(item["id"], item["path"], item["ref_text"],
                           item["hyp_text"], f"{item['wer']:.4f}", item["metric"],
                           item["verdict"], item["attempt"], item["limit"],
                           item["swapped"]) for item in scored])

    all_rows = history + [dict(item, wer=f"{item['wer']:.4f}") for item in scored]
    bad = [item for item in scored if item["verdict"] == "bad"]
    if emit_only:
        # Newest verdict per id from the table: nothing is transcribed in this mode.
        newest: dict[str, dict] = {}
        for old in history:
            newest[old["id"]] = old
        pool = [dict(old, wer=float(old.get("wer") or 0), attempt=int(old.get("attempt") or 0))
                for old in newest.values() if old.get("verdict") == "bad"]
        retry = [item for item in pool if item["attempt"] < max_attempts]
        exhausted = [item for item in pool if item["attempt"] >= max_attempts]
    else:
        retry = [item for item in bad if item["attempt"] < max_attempts]
        exhausted = [item for item in bad if item["attempt"] >= max_attempts]
    mean = sum(item["wer"] for item in scored) / len(scored) if scored else 0.0
    metrics = {}
    for item in scored:
        metrics[item["metric"]] = metrics.get(item["metric"], 0) + 1
    limit_text = "auto" if threshold is None else f"{threshold:g}"

    print(f"speaker={speaker} clips={len(scored)} ok={len(scored) - len(bad)} "
          f"bad={len(bad)} mean_wer={mean:.3f} "
          f"threshold={limit_text} "
          f"attempt={attempt} missing={missing} "
          f"metrics={','.join(f'{key}:{value}' for key, value in sorted(metrics.items())) or '-'}")
    if kept:
        print(f"swapped={kept} clip(s): the best earlier take is the final file again")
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
    parser.add_argument("--threshold", type=float, default=None,
                        help="explicit error limit for every length "
                             "(default: length-aware limits)")
    parser.add_argument("--limit", type=int, default=None,
                        help="verify at most N clips of the speaker")
    parser.add_argument("--max-attempts", type=int, default=DEFAULT_MAX_ATTEMPTS,
                        help="retakes after which a bad line counts as failed")
    parser.add_argument("--emit-retry", type=Path, default=None,
                        help="write the ids to re-synthesise, one per line")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE,
                        help="clips per Whisper batch (default 16)")
    parser.add_argument("--emit-only", action="store_true",
                        help="transcribe nothing; with --emit-retry write the retry list from "
                             "the newest verdicts already in the table")
    parser.add_argument("--only-ids", type=Path, default=None,
                        help="verify only the ids listed in FILE (one per line), e.g. the retaken clips")
    args = parser.parse_args(argv)
    if not batch.SLUG.match(args.speaker):
        parser.error("speaker must be a lowercase slug")
    if args.threshold is not None and args.threshold < 0:
        parser.error("--threshold must not be negative")
    if args.max_attempts < 1:
        parser.error("--max-attempts must be positive")
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if args.lines is not None and not args.lines.is_file():
        parser.error(f"lines table not found: {args.lines}")
    if args.only_ids is not None and not args.only_ids.is_file():
        parser.error(f"ids file not found: {args.only_ids}")
    return run(speaker=args.speaker, lines=args.lines, threshold=args.threshold,
               limit=args.limit, max_attempts=args.max_attempts,
               emit_retry=args.emit_retry, transcribe=transcribe,
               batch_size=args.batch_size, emit_only=args.emit_only,
               only_ids=args.only_ids)


if __name__ == "__main__":
    sys.exit(main())
