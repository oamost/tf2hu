"""Line review of the translations: emotion tags AND Drama 3-friendly wording (owner 2026-11-30).

The preview carries ~65 % of the original's emotion, and Drama 3 keeps mispronouncing some words on every seed
(szanitéc -> szaniték, harminc -> harmink, s read as sz ...).  One pass per line fixes both.

    python -m run.emotion_tags prep  [--chunk 250]   # state/review/emotion/chunks/<speaker>_NN.tsv (input for the reviewer)
    python -m run.emotion_tags apply [--dry-run]     # proposals -> translation/<speaker>.tsv + state/lines.tsv tts_text tags

A chunk row: id, english (the original line), hungarian, tags (current), cue (what the original sounds like vs the
Hungarian take, from ``state/review/emotion_cues.tsv``), risk (words of the line Drama 3 got wrong in the earlier takes,
``word ok% ->heard``, from all ASR transcripts).  The reviewer (an LLM) writes
``state/review/emotion/proposals/<chunk name>.tsv`` with ``id, new_tts_text, new_hungarian, reason`` ONLY for lines that
change: new_tts_text = the full Drama 3 input with tags at the start AND where the emotion changes inside the line
(``[calm] Rendben. [angry][shouting] De most már elég!``); new_hungarian = the plain line when the wording changes.
``apply`` validates every tag against ``ALLOWED`` (Drama 3 tags already used in the corpus), keeps the Hungarian text,
replaces the leading ``[...]`` tags of ``tts_text`` and lists the changed ids in ``state/review/emotion/changed_ids.txt``
(they need a new Drama 3 take: ``apply_review`` round with action drama3_tags).
"""
from __future__ import annotations

import argparse
import csv
import os
import re
from pathlib import Path

from common import paths
from run.tts_batch import read_rows, row_key

from pipeline.drama3_tags import EVENTS, VOCABULARY

ALLOWED = {t.strip("[]").lower() for t, *_ in VOCABULARY} | {t.strip("[]").lower() for t, _ in EVENTS}   # the project's Drama 3 vocabulary
MAX_TAGS = 3
ROOT = paths.STATE / "review" / "emotion"
TAGS = re.compile(r"^\s*((?:\[[^\]]+\]\s*)*)")


def cue_text(c: dict | None) -> str:
    """Short Hungarian description of the original's intensity vs the Hungarian take."""
    if not c:
        return ""
    def f(k):
        try:
            return float(c[k])
        except (KeyError, TypeError, ValueError):
            return None
    parts = []
    pe, ph, re_, rh, gap = f("en_mmax"), f("hu_mmax"), f("en_range"), f("hu_range"), f("gap")
    if pe is not None:
        parts.append("EN kiabál/csúcsos" if pe >= 4 else "EN visszafogott" if pe < 2 else "EN közepes")
    if gap is not None:
        parts.append("HU laposabb" if gap > 3 else "HU hasonló" if gap > -3 else "HU élénkebb")
    if re_ is not None and rh is not None:
        parts.append(f"dallam EN {re_:.0f} / HU {rh:.0f}")
    return ", ".join(parts)


def tempo_text(f_in: float | None) -> str:
    """How much longer the Hungarian take runs than the original (``out/preview`` ``f_in``); only long ones are flagged."""
    if f_in is None or f_in <= 1.2:
        return ""
    return f"HU {f_in:.2f}x hosszabb" + (" (RÖVIDÍTENI)" if f_in >= 1.5 else "")


def load_tempo(table: Path) -> dict[str, float]:
    """id -> f_in from the preview master table (empty when the table is missing)."""
    if not Path(table).is_file():
        return {}
    out = {}
    for r in read_rows(Path(table)):
        try:
            v = float(r.get("f_in", ""))
        except ValueError:
            continue
        if v == v:                      # not NaN
            out[r["id"]] = v
    return out


def split_tags(tts_text: str) -> tuple[list[str], str]:
    m = TAGS.match(tts_text or "")
    head = m.group(1) if m else ""
    return re.findall(r"\[([^\]]+)\]", head), (tts_text or "")[len(head):]


def validate(new_tags: str) -> list[str]:
    """Tags of one tag group (``[angry][shouting]``): 1..MAX_TAGS distinct tags from ALLOWED."""
    tags = [t.strip().lower() for t in re.findall(r"\[([^\]]+)\]", new_tags or "")]
    if not tags or len(tags) > MAX_TAGS or any(t not in ALLOWED for t in tags) or len(set(tags)) != len(tags):
        raise ValueError(f"bad tags {new_tags!r} (1..{MAX_TAGS} distinct tags from ALLOWED)")
    return tags


def clean_hungarian(text: str) -> str:
    """The line text as stored in ``translation/*.tsv``: emotion tags removed, two-voice markers (``<redmond>``) kept."""
    return re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]", " ", text or "")).strip()


def plain(text: str) -> str:
    """The spoken words: tags ``[...]`` and two-voice markers ``<redmond>`` removed."""
    return re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]|<[a-z_]+>", " ", text or "")).strip()


def validate_tts(tts: str, hungarian: str, current_tts: str = "") -> str:
    """A full tts_text: starts with a tag group, every tag group valid, and its words match the (new) Hungarian line,
    or the current tts_text (a tag-only change keeps a pronunciation respelling such as "Póling"), or are a close
    respelling of the line (>= 0.85 similar)."""
    import difflib
    tts = re.sub(r"\s+", " ", (tts or "").strip())
    if not (tts.startswith("[") or re.match(r"^<[a-z_]+>\s*\[", tts)):
        raise ValueError("tts_text must start with a tag group (two-voice lines: after the first speaker marker)")
    for group in re.findall(r"(?:\[[^\]]+\]\s*)+", tts):
        validate(group)
    words = plain(tts)
    if words in (plain(hungarian), plain(current_tts)):
        return tts
    if difflib.SequenceMatcher(None, words.lower(), plain(hungarian).lower()).ratio() >= 0.85:
        return tts
    raise ValueError(f"words differ from the line: {words!r} vs {plain(hungarian)!r}")


_PLAIN = str.maketrans("áéíóöőúüű", "aeiooouuu")


def _norm(word: str) -> str:
    """Spelling-insensitive form: no accents, doubled letters collapsed (ASR spelling noise, not pronunciation)."""
    return re.sub(r"(.)\1+", r"\1", word.translate(_PLAIN))


def word_difficulty(state: Path) -> dict[str, tuple[int, int, str]]:
    """word -> (takes, takes heard right, most common wrong hearing) over every ASR transcript of every take."""
    import collections
    import difflib
    import glob
    import json
    tok = lambda t: re.findall(r"[a-záéíóöőúüű]+", (t or "").lower())
    pairs = [(r.get("ref_text", ""), r.get("hyp_text", "")) for f in glob.glob(str(state / "tts_verify" / "*.tsv")) for r in read_rows(Path(f))]
    pairs += [(r.get("ref_text", ""), r["hyp_hu"]) for f in glob.glob(str(state / "pron_check" / "*.tsv")) for r in read_rows(Path(f)) if r.get("hyp_hu")]
    for f in glob.glob(str(state / "review" / "fix_work" / "*.select.json")):
        for c in json.loads(Path(f).read_text(encoding="utf-8")).values():
            pairs += [(a.get("ref", ""), a.get("hyp", "")) for a in c.get("all", [])]
    stat: dict[str, list] = collections.defaultdict(lambda: [0, 0, collections.Counter()])
    for ref, hyp in pairs:
        heard = tok(hyp)
        if not heard:
            continue
        joined, hs = "".join(heard), set(heard)
        plain_h = {_norm(h) for h in heard}
        plain_j = _norm(joined)
        for w in set(tok(ref)):
            st = stat[w]; st[0] += 1
            pw = _norm(w)       # accent / doubled-letter differences (gépágyús -> gépágyus, jobbra -> jobra) are ASR spelling
            if w in hs or w in joined or pw in plain_h or pw in plain_j:
                st[1] += 1
            else:
                st[2][max(heard, key=lambda h: difflib.SequenceMatcher(None, w, h).ratio())] += 1
    return {w: (n, ok, c.most_common(1)[0][0] if c else "") for w, (n, ok, c) in stat.items()}


def risk_text(text: str, diff: dict[str, tuple[int, int, str]], lexicon: set[str], p_map: dict[str, float] | None = None) -> str:
    """Risky words of ``text``: P(Drama 3 right) < 0.6 in ``state/review/d3_pronunciation.tsv`` (run.d3_lexicon), else
    wrong in >= 40 % of >= 5 takes, or listed in the TTS lexicon: ``word 35% ->heard``."""
    out = []
    for w in dict.fromkeys(re.findall(r"[a-záéíóöőúüű]+", (text or "").lower())):
        n, ok, heard = diff.get(w, (0, 0, ""))
        if p_map and w in p_map:
            if p_map[w] < 0.6 or w in lexicon:
                out.append(f"{w} {round(100 * p_map[w])}%" + (f" ->{heard}" if heard else ""))
            continue
        if w in lexicon or (n >= 5 and len(w) >= 3 and ok / n < 0.6):
            out.append(f"{w} {round(100 * ok / n) if n else '?'}% ->{heard}" if n else f"{w} (szótár)")
    return "; ".join(out)


def prep(chunk: int) -> None:
    english = {r["path"]: r["english"] for r in read_rows(paths.STATE / "english.tsv")}
    cues = {r["id"]: r for r in read_rows(paths.STATE / "review" / "emotion_cues.tsv")} \
        if (paths.STATE / "review" / "emotion_cues.tsv").is_file() else {}
    lines = {row_key(r): r for r in read_rows(paths.STATE / "lines.tsv")}
    diff = word_difficulty(paths.STATE)
    from common import tts_lexicon
    lexicon = {e.word for e in tts_lexicon.load() if e.status != "rejected"}
    from run import d3_lexicon
    p_map = d3_lexicon.load()
    out = ROOT / "chunks"
    out.mkdir(parents=True, exist_ok=True)
    tempo = load_tempo(paths.DATA / "out" / "preview" / "src_current_table.tsv")
    total = 0
    for table in sorted((paths.ROOT / "translation").glob("*.tsv")):
        rows = []
        for r in read_rows(table):
            line = lines.get(r["id"])
            if not line or line.get("rule") != "tts":
                continue
            tags, _ = split_tags(r.get("tts_text", ""))
            rows.append((r["id"], english.get(line["path"], ""), r["hungarian"], r.get("tts_text", ""),
                         cue_text(cues.get(r["id"])), risk_text(r["hungarian"], diff, lexicon, p_map),
                         tempo_text(tempo.get(r["id"]))))
        for n in range(0, len(rows), chunk):
            path = out / f"{table.stem}_{n // chunk + 1:02d}.tsv"
            with path.open("w", encoding="utf-8", newline="") as fh:
                w = csv.writer(fh, delimiter="\t", lineterminator="\n")
                w.writerow(("id", "english", "hungarian", "tts_text", "cue", "risk", "tempo"))
                w.writerows(rows[n:n + chunk])
            total += 1
    print(f"chunks: {total} -> {out}")


def apply(dry_run: bool) -> int:
    current = {r["id"]: r for t in sorted((paths.ROOT / "translation").glob("*.tsv")) for r in read_rows(t) if "hungarian" in r}
    props: dict[str, tuple[str, str]] = {}
    bad = 0
    for path in sorted((ROOT / "proposals").glob("*.tsv")):
        for r in read_rows(path):
            clip_id = (r.get("id") or "").strip()
            try:
                if clip_id not in current:
                    raise ValueError("unknown id")
                hu = clean_hungarian(r.get("new_hungarian") or "") or current[clip_id]["hungarian"]
                props[clip_id] = (validate_tts(r.get("new_tts_text") or "", hu, current[clip_id].get("tts_text", "")),
                                  clean_hungarian(r.get("new_hungarian") or ""))
            except (ValueError, KeyError) as error:
                bad += 1
                print(f"SKIP {path.name} {clip_id}: {error}")
    # every sentence carries its own tag group (owner 2026-12-01): proposals and every other line alike
    from pipeline.sentence_tags import fill
    props = {i: (fill(t), h) for i, (t, h) in props.items()}
    for clip_id, r in current.items():
        tts = r.get("tts_text") or ""
        if clip_id not in props and tts and fill(tts) != tts:
            props[clip_id] = (fill(tts), "")
    changed: set[str] = set()
    worded: set[str] = set()

    def patch(table: Path) -> int:
        text = table.read_text(encoding="utf-8").split("\n")
        header = text[0].split("\t")
        if not {"id", "tts_text", "hungarian"} <= set(header):
            return 0
        ii, ti, hi = header.index("id"), header.index("tts_text"), header.index("hungarian")
        n = 0
        for k in range(1, len(text)):
            cells = text[k].split("\t")
            if len(cells) <= max(ii, ti, hi) or cells[ii] not in props:
                continue
            tts, hu = props[cells[ii]]
            if tts == cells[ti] and (not hu or hu == cells[hi]):
                continue
            cells[ti] = tts
            if hu and hu != cells[hi]:
                cells[hi] = hu
                worded.add(cells[ii])
            text[k] = "\t".join(cells)
            changed.add(cells[ii])
            n += 1
        if n and not dry_run:
            tmp = table.with_suffix(".tsv.tmp")
            tmp.write_text("\n".join(text), encoding="utf-8")
            os.replace(tmp, table)
        return n

    n1 = sum(patch(t) for t in sorted((paths.ROOT / "translation").glob("*.tsv")))
    n2 = patch(paths.STATE / "lines.tsv")
    if not dry_run:
        ROOT.mkdir(parents=True, exist_ok=True)
        (ROOT / "changed_ids.txt").write_text("".join(f"{i}\n" for i in sorted(changed)), encoding="utf-8")
        from run import tts_inputs
        tts_inputs.main()   # the dashboard shows exactly what Drama 3 receives
    print(f"proposals {len(props)} (invalid {bad}); translation rows {n1}, lines rows {n2}, changed ids {len(changed)}"
          f" (new wording {len(worded)})" + (" (dry run)" if dry_run else ""))
    return 1 if bad else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=("prep", "apply"))
    parser.add_argument("--chunk", type=int, default=250)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.step == "prep":
        prep(args.chunk)
        return 0
    return apply(args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
