"""Delivery-intensity tags from the English original's waveform (owner 2026-12-08: "too much [shouting], it almost screams compared to the original").

The emotion/attitude tags (sarcastic, mocking, proud ...) come from the earlier line review that read the text; the LOUDNESS tags
([shouting] / [screaming] / [emphasis]) had followed the exclamation mark, so 53 % of all lines shouted.  Here they follow the audio:

* a per-line score S from the English clip: integrated loudness, arousal (audeering model), loudest-400-ms peak over the body and
  f0 range, z-scored over the whole corpus (weights .45 / .35 / .10 / .10; calibrated on the writers' ALL-CAPS shouts: AUC 0.80);
* S >= LOUD_FROM (0.30; caps recall 63 %, plain-statement false positives 18 %) -> loud: [shouting] kept where it was; a new one only for an unmistakably loud original (S >= 0.50) with a "!" in the text,
  [screaming] only for S >= 0.70 where it was already there;  MID_FROM <= S -> mid: [emphasis] instead of [shouting];  below -> soft: no loudness tag;
* a speaker may shout in at most MAX_SHOUT_SHARE of the lines (the threshold rises to that speaker's percentile, Merasmus and the Manns are
  loud in their whole corpus);  quiet delivery tags ([calm], [whispering], [tired] ...) are never touched.

    python -m run.tag_intensity            # dry run: report only
    python -m run.tag_intensity --apply    # rewrite translation/*.tsv (tts_text) + state/review/tag_intensity.tsv, then rebuild with python -m mapping.lines
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import re
import statistics
from pathlib import Path

from common import paths

WEIGHTS = {"l": 0.45, "a": 0.35, "m": 0.10, "rg": 0.10}
LOUD_FROM = 0.30
MID_FROM = -0.10
SCREAM_FROM = 0.70
MAX_GROUP_TAGS = 3
ADD_FROM = 0.50          # a [shouting] that was not there is added only for an unmistakably loud original
MAX_SHOUT_SHARE = 0.55
LOUD_TAGS = {"shouting", "screaming"}
QUIET_TAGS = {"calm", "whispering", "tired", "sad", "relaxed", "resigned", "sleepy", "sighing", "sighs"}
GROUP = re.compile(r"((?:\[[^\]]+\])+)")
TAG = re.compile(r"\[([^\]]+)\]")


def delivery_class(s: float, loud_from: float = LOUD_FROM) -> str:
    return "loud" if s >= loud_from else ("mid" if s >= MID_FROM else "soft")


def score(f: dict, stats: dict) -> float:
    """f = {l: LUFS, a: arousal, m: peak over body, rg: f0 range}; stats = {key: (mean, sd)}."""
    return sum(w * (f[k] - stats[k][0]) / stats[k][1] for k, w in WEIGHTS.items())


def speaker_threshold(scores: list[float]) -> float:
    """The loud threshold of one speaker: the global one, raised so that at most MAX_SHOUT_SHARE of the lines reach it."""
    s = sorted(scores)
    cap = s[int(len(s) * (1 - MAX_SHOUT_SHARE))] if s else LOUD_FROM
    return max(LOUD_FROM, cap)


def retag(text: str, s: float, loud_from: float = LOUD_FROM) -> str:
    """Rewrite the loudness tags of every sentence group of ``text`` for the English original's score ``s``."""
    cls = delivery_class(s, loud_from)
    exclaim = "!" in TAG.sub("", text)

    def fix(m: re.Match) -> str:
        tags = TAG.findall(m.group(1))
        low = [t.lower() for t in tags]
        if any(t in QUIET_TAGS for t in low):
            return m.group(1)
        had = [t for t in low if t in LOUD_TAGS]
        base = [t for t in tags if t.lower() not in LOUD_TAGS]
        if cls == "loud":
            if not had and not (exclaim and s >= ADD_FROM):
                return m.group(1)
            add = "screaming" if ("screaming" in had and s >= SCREAM_FROM) else "shouting"
            if not had and len(base) >= MAX_GROUP_TAGS:
                return m.group(1)          # no room for a new shout: keep the group as it was
            base = [t for t in base if t.lower() != "emphasis"] if len(base) >= MAX_GROUP_TAGS else base
            return "".join(f"[{t}]" for t in base[:MAX_GROUP_TAGS - 1] + [add])
        if cls == "mid" and had and "emphasis" not in [t.lower() for t in base]:
            base = base + ["emphasis"]
        base = base[:MAX_GROUP_TAGS]
        if not base:                       # a group never ends up without a tag (the first tag carries the attitude)
            base = ["confident"]
        return "".join(f"[{t}]" for t in base)

    return GROUP.sub(fix, text)



def fix_groups(text: str) -> str:
    """Deduplicate the tags of every group and keep at most MAX_GROUP_TAGS (emotions first, one delivery tag last)."""
    def fix(m: re.Match) -> str:
        tags = list(dict.fromkeys(TAG.findall(m.group(1))))
        if len(tags) <= MAX_GROUP_TAGS and len(tags) == len(TAG.findall(m.group(1))):
            return m.group(1)
        delivery = [t for t in tags if t.lower() in LOUD_TAGS | {"emphasis"}]
        emo = [t for t in tags if t not in delivery]
        keep = emo[:MAX_GROUP_TAGS - min(1, len(delivery))] + delivery[:1]
        return "".join(f"[{t}]" for t in keep)
    return GROUP.sub(fix, text)


def source_text(official: str, whisper: str) -> str:
    """The English text of a clip: the game's official line when there is one, else the Whisper transcript."""
    official = (official or "").strip()
    return official if official and not official.startswith("[") else (whisper or "").strip()


def soften(text: str, cls: str, source_exclaims: bool) -> str:
    """Drop the terminal "!" of a Hungarian line whose English original is not loud and carries no "!" itself.

    Measured 2026-12-08 on the official English texts: 76-94 % of the Hungarian sentences ended in "!" against 30-74 % of the
    English ones, and the TTS reads every "!" as extra volume on top of the tags.  A loud original keeps its "!"."""
    if cls == "loud" or source_exclaims:
        return text
    return re.sub(r"\?!|!\?", "?", text).replace("!", ".")

# ---------------------------------------------------------------- corpus run
def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def load_features() -> dict[str, dict]:
    cue = {r["id"]: r for r in csv.DictReader((paths.STATE / "review" / "emotion_cues.tsv").open(encoding="utf-8"), delimiter="\t")}
    em = {r["id"]: r for r in csv.DictReader((paths.STATE / "review" / "emotion_meter.tsv").open(encoding="utf-8"), delimiter="\t")}
    out = {}
    for i, c in cue.items():
        e = em.get(i)
        f = {"l": _num(c.get("en_lufs")), "m": _num(c.get("en_mmax")), "rg": _num(c.get("en_range")), "a": _num(e.get("en_a")) if e else None}
        if None not in f.values() and f["l"] > -60:
            out[i] = f
    return out


def load_sources() -> dict[str, str]:
    """id -> English text (official line, else Whisper transcript)."""
    rd = lambda p: list(csv.DictReader(p.open(encoding="utf-8"), delimiter="\t"))
    off = {r["path"]: r["english"] for r in rd(paths.STATE / "tf2_phonemes_en.tsv")}
    wh = {r["path"]: r["english"] for r in rd(paths.STATE / "english.tsv")}
    return {r["id"]: source_text(off.get(r["path"], ""), wh.get(r["path"], "")) for r in rd(paths.STATE / "lines.tsv") if r.get("id")}


def run(apply: bool = False) -> dict:
    feats = load_features()
    src = load_sources()
    stats = {k: (statistics.mean(f[k] for f in feats.values()), statistics.pstdev([f[k] for f in feats.values()])) for k in WEIGHTS}
    files = sorted(Path(paths.ROOT / "translation").glob("*.tsv"))
    rows = []                                   # (file, line index, id, speaker, old, S)
    texts: dict[Path, list[list[str]]] = {}
    for f in files:
        data = [ln.split("\t") for ln in f.read_text(encoding="utf-8").split("\n")]
        head = data[0]
        if "tts_text" not in head:
            continue
        ti, ii = head.index("tts_text"), head.index("id")
        texts[f] = data
        for k, p in enumerate(data[1:], start=1):
            if len(p) > ti and p[ii] in feats:
                rows.append((f, k, p[ii], f.stem, p[ti], score(feats[p[ii]], stats), ti))
    by_sp = collections.defaultdict(list)
    for r in rows:
        by_sp[r[3]].append(r[5])
    thr = {sp: speaker_threshold(v) for sp, v in by_sp.items()}
    report, changed, before, after = [], 0, collections.Counter(), collections.Counter()
    for f, k, i, sp, old, s, ti in rows:
        new = fix_groups(soften(retag(old, s, thr[sp]), delivery_class(s, thr[sp]), "!" in src.get(i, "")))
        before[sp] += "[shouting]" in old or "[screaming]" in old
        after[sp] += "[shouting]" in new or "[screaming]" in new
        if new != old:
            changed += 1
            report.append([i, sp, f"{s:+.2f}", delivery_class(s, thr[sp]), old, new])
            texts[f][k][ti] = new
    if apply:
        for f, data in texts.items():
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text("\n".join("\t".join(p) for p in data), encoding="utf-8")
            os.replace(tmp, f)
        out = paths.STATE / "review" / "tag_intensity.tsv"
        with out.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["id", "speaker", "S", "class", "old", "new"])
            w.writerows(report)
    return {"lines": len(rows), "changed": changed, "thresholds": thr, "before": dict(before), "after": dict(after), "report": report}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    r = run(apply=ap.parse_args().apply)
    n = collections.Counter(x[1] for x in r["report"])
    print(f"{r['lines']} lines scored, {r['changed']} changed ({'applied' if ap.parse_args().apply else 'dry run'})")
    for sp in sorted(r["before"], key=lambda s: -r["before"][s]):
        print(f"  {sp:14s} shouting {r['before'][sp]:5d} -> {r['after'][sp]:5d}   threshold {r['thresholds'][sp]:+.2f}   lines changed {n[sp]}")
