"""Repair round R1: helpers for the authors.

    python -m run.repair_lookup words nyomás segíts micsoda        # pronunciation verdict + approved swaps per word
    python -m run.repair_lookup taken engineer "Nyomás már!"        # which lines of the speaker already say exactly this
    python -m run.repair_lookup voice engineer 25                   # 25 final (accepted) lines of the speaker: EN | HU, to catch the voice
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

from run import repair_format as rf


def load_dictionary(path: Path) -> dict[str, tuple]:
    out = {}
    for r in csv.DictReader(Path(path).open(encoding="utf-8"), delimiter="\t"):
        out[r["word"].strip().lower()] = (r.get("verdict", ""), r.get("p_measured", ""), r.get("evidence", ""),
                                          r.get("heard_as", ""), r.get("approved_swaps", ""))
    return out


def word_report(words: list[str], dictionary: dict[str, tuple], wstats: dict | None = None) -> list[str]:
    out = []
    for w in words:
        e = dictionary.get(w.lower())
        n, h = (wstats or {}).get(w.lower(), (0, 0))
        measured = f" | OUR takes: heard {h}/{n} ({h / n:.0%})" if n else " | no takes of ours"
        if not e:
            out.append(f"{w}: unknown (not in the pron_dictionary: treat as RISK){measured}")
        else:
            out.append(f"{w}: {e[0]} p={e[1]} ({e[2]}) heard_as='{e[3]}' approved_swaps='{e[4]}'{measured}")
    return out


def taken(text: str, speaker: str, lines: dict[str, tuple[str, str]]) -> list[str]:
    """Ids of the lines of ``speaker`` whose words equal ``text``'s."""
    key = rf.norm(text)
    return sorted(i for i, (sp, hu) in lines.items() if sp == speaker and key and rf.norm(hu) == key)


def main(argv=None) -> int:
    from common import paths
    from run.tts_batch import read_rows, row_key
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] not in ("words", "taken", "voice"):
        print(__doc__)
        return 2
    if argv[0] == "words":
        from run import repair_wordstats
        d = load_dictionary(Path(__file__).resolve().parents[1] / "mapping" / "pron_dictionary.tsv")
        print("\n".join(word_report([w.lower() for w in argv[1:]], d, repair_wordstats.load(paths.STATE / "repair" / "r1" / "word_stats.tsv"))))
    elif argv[0] == "voice":
        import random
        import sqlite3
        db = sqlite3.connect(f"file:{paths.STATE / 'review' / 'review.db'}?mode=ro", uri=True)
        finals = {r[0] for r in db.execute("SELECT clip_id FROM finals WHERE source='accepted'")}
        english = {}
        for name in ("english.tsv", "tf2_phonemes_en.tsv"):
            f = paths.STATE / name
            if f.is_file():
                english.update({r["path"]: r["english"] for r in csv.DictReader(f.open(encoding="utf-8"), delimiter="\t") if r.get("english")})
        pool = [r for r in read_rows(paths.STATE / "lines.tsv") if row_key(r) in finals and r["speaker"] == argv[1]]
        random.Random(7).shuffle(pool)
        for r in pool[:int(argv[2]) if len(argv) > 2 else 20]:
            print(f"{row_key(r)} | {english.get(r['path'], '')} | {r.get('hungarian', '')}")
    else:
        lines = {row_key(r): (r["speaker"], r.get("hungarian", "")) for r in read_rows(paths.STATE / "lines.tsv") if row_key(r)}
        hits = taken(argv[2], argv[1], lines)
        print(", ".join(hits) if hits else "free: no line of the speaker says this")
    return 0


if __name__ == "__main__":
    sys.exit(main())
