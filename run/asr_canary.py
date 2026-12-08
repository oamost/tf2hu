"""A third Hungarian ASR opinion: NVIDIA Canary-1b-v2 (README III.4).

Canary-1b-v2 (CC-BY-4.0, FastConformer + Transformer decoder, 25 European
languages) reports FLEURS Hungarian WER 12.90 on its model card, the best
verified Hungarian number we found.  It needs NeMo, which lives only in its own
environment (``thirdparty/canary_env``), so this module is a separate CLI that
READS the TSV written by ``run.asr_alt`` (the same round-2 sample with the
Whisper and BuzzASR hypotheses), transcribes the same raw Drama 3 takes with
Canary and adds its columns next to them:

    thirdparty/canary_env/bin/python -m run.asr_canary \
        --from-tsv state/review/asr_alt_sample.tsv [--out FILE]

``canary_transcriber`` has the same call interface as
``run.tts_verify.whisper_transcriber`` (a list of WAV paths -> hypothesis
strings) so the three engines are interchangeable in a gate.  Pure helpers
import nothing heavy; nemo/torch are imported inside the factory.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from common import paths
from run import asr_alt, tts_verify

MODEL_PATH = paths.THIRDPARTY / "canary-1b-v2" / "canary-1b-v2.nemo"
LANGUAGE = "hu"
DEFAULT_BATCH_SIZE = 4
DEFAULT_SAMPLE_TSV = asr_alt.DEFAULT_OUT
DEFAULT_OUT = paths.STATE / "review" / "asr_canary_sample.tsv"
NEW_COLUMNS = ("canary_hyp", "canary_wer", "canary_verdict", "agree_canary_whisper", "agree_canary_buzz")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def hypothesis_text(item) -> str:
    """The text of one NeMo ``transcribe`` result (a Hypothesis object or a plain string)."""
    return str(getattr(item, "text", item) or "").strip()


def verdict_of(reference: str, hypothesis: str) -> str:
    """The gate's verdict (``ok`` / ``bad`` ...) for one hypothesis, as ``tts_verify.evaluate`` decides it."""
    return str(tts_verify.evaluate(reference, hypothesis)["verdict"])


def extend_row(row: dict, canary_hyp: str) -> dict:
    """``row`` (an ``asr_alt`` sample row) plus the Canary columns."""
    reference = row.get("ref", "")
    out = dict(row)
    out["canary_hyp"] = canary_hyp
    out["canary_wer"] = f"{asr_alt.word_error(reference, canary_hyp):.3f}"
    out["canary_verdict"] = verdict_of(reference, canary_hyp)
    out["agree_canary_whisper"] = f"{asr_alt.agreement(canary_hyp, row.get('whisper_hyp', '')):.3f}"
    out["agree_canary_buzz"] = f"{asr_alt.agreement(canary_hyp, row.get('buzz_hyp', '')):.3f}"
    return out


def summarise(rows: list[dict]) -> str:
    """Compact text summary: verdict agreement between the three engines and the mean WER of each."""
    if not rows:
        return "no rows"

    def mean(key):
        values = [float(row[key]) for row in rows if row.get(key) not in (None, "")]
        return sum(values) / len(values) if values else float("nan")

    def share(a, b):
        same = sum(1 for row in rows if (row.get(a) or "") == (row.get(b) or ""))
        return f"{same}/{len(rows)}"

    three = sum(1 for row in rows
                if len({row.get("whisper_verdict"), row.get("buzz_verdict"), row.get("canary_verdict")}) == 1)
    lines = [
        f"clips: {len(rows)}",
        f"verdict agreement whisper~buzz {share('whisper_verdict', 'buzz_verdict')}, "
        f"whisper~canary {share('whisper_verdict', 'canary_verdict')}, "
        f"buzz~canary {share('buzz_verdict', 'canary_verdict')}, all three {three}/{len(rows)}",
        f"mean WER: whisper {mean('whisper_wer'):.3f}, buzz {mean('buzz_wer'):.3f}, canary {mean('canary_wer'):.3f}",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Canary (needs nemo + torch: only in thirdparty/canary_env)
# ---------------------------------------------------------------------------

def canary_transcriber(model_path: Path | None = None, *, language: str = LANGUAGE,
                       batch_size: int = DEFAULT_BATCH_SIZE, device: str | None = None):
    """Build a batch transcriber: a list of WAV paths -> Hungarian texts (CUDA when visible, else CPU)."""
    import torch
    from nemo.collections.asr.models import ASRModel

    path = Path(model_path) if model_path is not None else MODEL_PATH
    if device is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
    model = ASRModel.restore_from(str(path), map_location=device)
    model = model.to(device).eval()

    def transcribe(clips) -> list[str]:
        targets = [str(Path(clip)) for clip in clips]
        if not targets:
            return []
        with torch.no_grad():
            results = model.transcribe(targets, source_lang=language, target_lang=language,
                                       batch_size=batch_size, verbose=False)
        if isinstance(results, tuple):   # older NeMo returned (texts, extra)
            results = results[0]
        return [hypothesis_text(item) for item in results]

    return transcribe


def read_sample(tsv: Path) -> list[dict]:
    with Path(tsv).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source, delimiter="\t"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from-tsv", type=Path, default=DEFAULT_SAMPLE_TSV,
                        help=f"the asr_alt sample TSV (default {DEFAULT_SAMPLE_TSV})")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--model", type=Path, default=None, help=f"the .nemo file (default {MODEL_PATH})")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--take-dir", type=Path, default=asr_alt.CAND_DIR)
    args = parser.parse_args(argv)

    rows = read_sample(args.from_tsv)
    pairs = [(row, asr_alt.raw_take(row["id"], args.take_dir)) for row in rows]
    usable = [(row, take) for row, take in pairs if take is not None]
    if not usable:
        print("no usable rows (raw takes missing)", file=sys.stderr)
        return 2
    transcribe = canary_transcriber(args.model, batch_size=args.batch_size)
    hypotheses = transcribe([take for _, take in usable])
    extended = [extend_row(row, hyp) for (row, _), hyp in zip(usable, hypotheses)]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    columns = list(extended[0].keys())
    with args.out.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=columns, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(extended)
    print(f"wrote {args.out}")
    print(summarise(extended))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
