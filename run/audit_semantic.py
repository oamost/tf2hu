"""Meaning check of the whole Hungarian text against its English source (CPU only, LaBSE embeddings).

Written for the 2026-12-08 text audit.  Needs ``thirdparty/audit_env`` (torch cpu + sentence-transformers):

    thirdparty/audit_env/bin/python -m run.audit_semantic        # -> state/review/audit_semantic.tsv

Per TTS line: cosine similarity of the LaBSE vectors of the English source and of the Hungarian text, the source kind (official text from
the game's phoneme file, or the Whisper transcript) and ``reliable`` = official text and Whisper agree (WER < 0.35), so a low
similarity there is a real translation problem and not a mis-heard source.  Findings of the first run: see docs/AUDIT-2026-12-08.md.
"""
from __future__ import annotations

import csv
import re

from common import paths

RELIABLE_WER = 0.35
LOW_SIM = 0.40


def _norm(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower())


def wer(ref: str, hyp: str) -> float:
    a, b = _norm(ref), _norm(hyp)
    if not a:
        return 0.0 if not b else 1.0
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, d[0] = d[:], i
        for j, y in enumerate(b, 1):
            d[j] = min(prev[j] + 1, d[j - 1] + 1, prev[j - 1] + (x != y))
    return d[-1] / len(a)


def is_suspect(sim: float, official: str, whisper: str) -> bool:
    """A low-similarity line whose English source is trustworthy (official and Whisper agree) and long enough to compare."""
    return bool(official and whisper and len(official.split()) >= 4 and wer(official, whisper) < RELIABLE_WER and sim < LOW_SIM)


def main() -> None:
    from sentence_transformers import SentenceTransformer

    rd = lambda p: list(csv.DictReader(p.open(encoding="utf-8"), delimiter="\t"))
    lines = [r for r in rd(paths.STATE / "lines.tsv") if r["rule"] == "tts" and r["category"] == "speech"]
    off = {r["path"]: r["english"].strip() for r in rd(paths.STATE / "tf2_phonemes_en.tsv")}
    wh = {r["path"]: r["english"].strip() for r in rd(paths.STATE / "english.tsv")}
    clean = lambda s: re.sub(r"<[^>]*>|\[[^\]]*\]", "", s).strip() or "."
    srcs, rows = [], []
    for r in lines:
        o = off.get(r["path"], "")
        o = "" if o.startswith("[") else o
        w = wh.get(r["path"], "")
        srcs.append(clean(o or w))
        rows.append((r["id"], r["speaker"], o, w))
    model = SentenceTransformer("sentence-transformers/LaBSE", device="cpu")
    e = model.encode(srcs, batch_size=64, normalize_embeddings=True)
    h = model.encode([clean(r["hungarian"]) for r in lines], batch_size=64, normalize_embeddings=True)
    out = paths.STATE / "review" / "audit_semantic.tsv"
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["id", "speaker", "sim", "source", "suspect", "en", "hu"])
        for (i, sp, o, wsp), s, r in zip(rows, (e * h).sum(1), lines):
            w.writerow([i, sp, f"{s:.3f}", "official" if o else "whisper", int(is_suspect(float(s), o, wsp)), o or wsp, r["hungarian"]])
    print("wrote", out)


if __name__ == "__main__":
    main()
