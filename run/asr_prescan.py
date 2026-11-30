"""Machine pre-scan of the final clips before the owner's review (GPU, rvc_env): duplicated sentence, English speech,
and fresh transcripts for the word flags.

Owner 2026-11-30: some takes said the sentence twice ("2x hallatszik"), some were spoken in English / with an English
accent from Hungarian text.  For every tts clip's current audio (``final/`` = isolator output, else ``converted/``):

* language: Whisper large-v3 first-token language probabilities, ``p_en`` = P(en) / (P(en) + P(hu));
* transcripts: generic Whisper (``hyp_gen``) and the Hungarian fine-tune (``hyp_hu``), both forced Hungarian;
* ``dup`` = 1 when a >= 3-word stretch of the line occurs twice in a transcript, or the transcript has >= 1.7x the
  line's words (lines of >= 3 words), in either transcript;
* ``english`` = 1 when ``p_en`` >= 0.5.

Writes ``state/review/prescan.tsv`` and ``state/review/prescan_ids.txt`` (dup: regenerate them).  ``english`` is NOT
used: on the 2026-11-30 run Whisper's language token called 6262 of 11205 Hungarian clips English.
``run.word_flags`` uses these transcripts (both ASRs on the FINAL audio) when present.

    thirdparty/rvc_env/bin/python -m run.asr_prescan [--speaker X] [--batch 16]
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from run.tts_batch import read_rows, relative_clip, row_key  # noqa: E402

HEADER = ("id", "speaker", "p_en", "dup", "english", "hyp_gen", "hyp_hu")
TOKEN = re.compile(r"[a-záéíóöőúüű]+")


def words(text: str) -> list[str]:
    return TOKEN.findall((text or "").lower())


def duplicated(line: str, hyp: str) -> bool:
    """The transcript repeats the line: a >= 3-word stretch twice, or >= 1.7x the words (lines of >= 3 words)."""
    ref, h = words(line), words(hyp)
    if len(ref) < 3 or not h:
        return False
    if len(h) >= 1.7 * len(ref):
        return True
    for n in (4, 3):
        if len(ref) < n:
            continue
        grams = [tuple(h[i:i + n]) for i in range(len(h) - n + 1)]
        ref_grams = {tuple(ref[i:i + n]) for i in range(len(ref) - n + 1)}
        if any(grams.count(g) >= 2 for g in set(grams) if g in ref_grams):
            return True
    return False


def language_scorer(model_dir: Path, batch: int):
    """list of wav paths -> list of P(en) / (P(en) + P(hu)) from Whisper's first decoder step."""
    import librosa
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    proc = WhisperProcessor.from_pretrained(model_dir)
    model = WhisperForConditionalGeneration.from_pretrained(model_dir, torch_dtype=torch.float16).to("cuda").eval()
    tok = proc.tokenizer
    sot, en, hu = (tok.convert_tokens_to_ids(t) for t in ("<|startoftranscript|>", "<|en|>", "<|hu|>"))

    def score(clips: list[str]) -> list[float]:
        out = []
        for i in range(0, len(clips), batch):
            audios = [librosa.load(c, sr=16000, mono=True)[0][:16000 * 30] for c in clips[i:i + batch]]
            feats = proc(audios, sampling_rate=16000, return_tensors="pt").input_features.to("cuda", torch.float16)
            with torch.no_grad():
                dec = torch.full((feats.shape[0], 1), sot, device="cuda")
                logits = model(input_features=feats, decoder_input_ids=dec).logits[:, -1, :].float()
                pair = torch.softmax(logits[:, [en, hu]], dim=-1)[:, 0]
            out += [float(x) for x in pair.cpu()]
        return out
    return score


def main(argv=None) -> int:
    from run import tts_verify as verify
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--speaker")
    parser.add_argument("--batch", type=int, default=16)
    args = parser.parse_args(argv)
    jobs = []
    for row in read_rows(paths.STATE / "lines.tsv"):
        if row.get("rule") != "tts" or (args.speaker and row["speaker"] != args.speaker):
            continue
        rel = relative_clip(row["path"]) + ".wav"
        audio = paths.FINAL / row["speaker"] / rel
        audio = audio if audio.is_file() else paths.CONVERTED / row["speaker"] / rel
        if audio.is_file():
            jobs.append((row_key(row), row["speaker"], row.get("hungarian", ""), str(audio)))
    print(f"clips: {len(jobs)}", flush=True)
    files = [j[3] for j in jobs]
    p_en = language_scorer(verify.MODEL_DIR, args.batch)(files)
    print("language done", flush=True)
    hyp_gen = verify.whisper_transcriber()(files)
    print("generic transcripts done", flush=True)
    hyp_hu = verify.whisper_transcriber(paths.THIRDPARTY / "whisper-large-v3-hu")(files)
    print("hungarian transcripts done", flush=True)
    rows, flagged = [], []
    for (clip_id, speaker, line, _), pe, hg, hh in zip(jobs, p_en, hyp_gen, hyp_hu):
        dup = duplicated(line, hg) or duplicated(line, hh)
        eng = pe >= 0.5
        rows.append((clip_id, speaker, f"{pe:.3f}", "1" if dup else "0", "1" if eng else "0", hg.replace("\t", " "), hh.replace("\t", " ")))
        if dup:   # p_en is informational only: Whisper calls ~half of the Hungarian RVC clips English (bimodal, useless)
            flagged.append(clip_id)
    review = paths.STATE / "review"
    handle, name = tempfile.mkstemp(dir=review, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(HEADER)
        w.writerows(sorted(rows))
    os.replace(name, review / "prescan.tsv")
    (review / "prescan_ids.txt").write_text("".join(f"{i}\n" for i in sorted(flagged)), encoding="utf-8")
    print(f"done {len(rows)}: duplicated {sum(r[3] == '1' for r in rows)}, english {sum(r[4] == '1' for r in rows)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
