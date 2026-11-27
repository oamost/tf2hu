"""English transcripts of the original clips via Whisper large-v3 (GPU, resumable).

The shipped TF2 install has no voice captions, so the English words of a clip
(needed as the transcript of a Drama 3 reference clip, and to translate clips that
have no Hungarian row) come from speech recognition.  Run with the RVC python
(torch + transformers)::

    thirdparty/rvc_env/bin/python -m mapping.asr_english [--categories speech unknown]
        [--speaker S ...] [--batch 16] [--workers 6]

Output ``paths.STATE/english.tsv`` (appended batch by batch, so a restart skips
finished paths): ``path english duration_sec``.  Text is raw ASR output, never edited.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

from common import paths

MODEL_DIR = paths.THIRDPARTY / "whisper-large-v3"
COLUMNS = ("path", "english", "duration_sec")
RATE = 16000
MAX_SECONDS = 30.0


def load_done(output: Path) -> set[str]:
    if not output.is_file():
        return set()
    with open(output, encoding="utf-8", newline="") as fh:
        return {row["path"] for row in csv.DictReader(fh, delimiter="\t")}


def select_rows(lines: Path, categories: set[str], speakers: set[str] | None) -> list[dict]:
    with open(lines, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    return [r for r in rows if r["category"] in categories
            and (not speakers or r["speaker"] in speakers)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lines", type=Path, default=paths.STATE / "lines.tsv")
    parser.add_argument("--output", type=Path, default=paths.STATE / "english.tsv")
    parser.add_argument("--categories", nargs="+", default=["speech", "unknown"])
    parser.add_argument("--speaker", nargs="*", default=None)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=0, help="stop after N clips (smoke test)")
    args = parser.parse_args(argv)

    import librosa
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    rows = select_rows(args.lines, set(args.categories),
                       set(args.speaker) if args.speaker else None)
    done = load_done(args.output)
    todo = [r for r in rows if r["path"] not in done]
    if args.limit:
        todo = todo[:args.limit]
    print(f"rows selected: {len(rows)}, already done: {len(rows) - len(todo)}, todo: {len(todo)}", flush=True)
    if not todo:
        return 0

    class Clips(torch.utils.data.Dataset):
        def __len__(self):
            return len(todo)

        def __getitem__(self, index):
            path = todo[index]["path"]
            audio, _ = librosa.load(str(paths.INPUT / path), sr=RATE, mono=True)
            return path, audio

    loader = torch.utils.data.DataLoader(
        Clips(), batch_size=args.batch, num_workers=args.workers,
        collate_fn=lambda items: items)

    processor = WhisperProcessor.from_pretrained(MODEL_DIR)
    model = WhisperForConditionalGeneration.from_pretrained(
        MODEL_DIR, torch_dtype=torch.float16).to("cuda").eval()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    new_file = not args.output.is_file()
    started = time.time()
    count = 0
    with open(args.output, "a", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        if new_file:
            writer.writerow(COLUMNS)
        for batch in loader:
            names = [name for name, _ in batch]
            audios = [audio[: int(MAX_SECONDS * RATE)] for _, audio in batch]
            features = processor(audios, sampling_rate=RATE, return_tensors="pt").input_features
            with torch.inference_mode():
                ids = model.generate(features.to("cuda", torch.float16), language="en",
                                     task="transcribe", num_beams=1, max_new_tokens=220)
            texts = processor.batch_decode(ids, skip_special_tokens=True)
            for name, audio, text in zip(names, audios, texts):
                writer.writerow((name, " ".join(text.split()), f"{len(audio) / RATE:.3f}"))
            fh.flush()
            count += len(names)
            if count % (args.batch * 10) < args.batch:
                rate = count / (time.time() - started)
                print(f"{count}/{len(todo)} clips, {rate:.1f} clips/s, "
                      f"vram {torch.cuda.max_memory_allocated() / 2**20:.0f} MiB", flush=True)
    print(f"done: {count} clips in {time.time() - started:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
