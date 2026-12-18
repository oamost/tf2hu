#!/usr/bin/env python3
"""Render docs/img/status.svg and the generated tables of docs/STATUS.md from the live data (read-only).

Left: composition of the final material (Magyar take = green, MvM robot lines = blue, Angol marad = yellow).
Right: the same split per speaker.  GitHub cannot run scripts inside a README, so this is a snapshot: run it again after every
finalization (and the derived-MvM / release steps) and commit the SVG.

    /data/project/tf2hu/thirdparty/venv/bin/python docs/render_status.py [--out docs/img/status.svg]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common import paths  # noqa: E402
from run.tts_batch import read_rows, row_key  # noqa: E402

KINDS = (("hu", "Magyar szinkron", "#7f9f82"), ("mvm", "MvM magyar szinkron", "#5b8fd6"), ("en", "Angolul marad (sfx)", "#b29c55"))
BG, PANEL, BORDER, TEXT, MUTED, TRACK = "#1f242d", "#2a2f3a", "#3a404c", "#e4e8ee", "#8b95a3", "#171b22"


def collect(db: Path, lines: Path) -> dict[str, Counter]:
    """{speaker: Counter(kind)} over every finals row; kind = en (keep_original) | mvm (accepted, /mvm/ path) | hu (other accepted)."""
    rows = {row_key(r): r for r in read_rows(lines) if row_key(r)}
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    finals = con.execute("SELECT clip_id, speaker, source FROM finals").fetchall()
    con.close()
    out: dict[str, Counter] = defaultdict(Counter)
    for cid, speaker, source in finals:
        if source == "keep_original":
            kind = "en"
        elif "/mvm/" in (rows.get(cid) or {}).get("path", ""):
            kind = "mvm"
        else:
            kind = "hu"
        out[speaker][kind] += 1
    return out


MODES = (
    ("casual", "Casual mód"),
    ("competitive", "Competitive mód"),
    ("mvm", "Mann vs. Machine (MvM)"),
    ("halloween", "Halloween mód"),
    ("toughbreak", "Tough Break esemény"),
    ("pauling", "Pauling / szerződések"),
    ("killstreak", "Killstreak"),
    ("taunts", "Tauntok (minden mód)"),
    ("items", "Tárgyak / fegyverek"),
)
REASONS = (
    ("nonspeech", "Nem-beszéd hang (nevetés, kiáltás, mormogás, hanghatás)"),
    ("owner_reject", "A gazda a review-ban „angol maradjon” jelölést adott"),
    ("owner_keep", "A gazda kérésére angol marad (`mapping/keep_original.tsv`)"),
    ("machine_keep", "Minta alapján angolul hagyva (gépi javaslat, utólag átnézhető)"),
    ("no_pair", "Nincs magyar párja (származtatott MvM sor)"),
    ("no_audio", "Nincs magyar felvétele (MvM sor)"),
)


def mode_of(path: str) -> str:
    if "sound/vo/mvm/" in path:
        return "mvm"
    if "halloween" in path:
        return "halloween"
    for key, mode in (("compmode", "competitive"), ("taunts", "taunts"), ("items", "items"), ("toughbreak", "toughbreak"),
                      ("pauling", "pauling"), ("killstreak", "killstreak"), ("bot_worker", "bot_worker")):
        if f"sound/vo/{key}/" in path:
            return mode
    return "casual"


def _keep_original_notes(keep: Path) -> tuple[dict[str, str], dict[str, str]]:
    """(by id, by path) -> note of mapping/keep_original.tsv."""
    by_id: dict[str, str] = {}
    by_path: dict[str, str] = {}
    if not keep.is_file():
        return by_id, by_path
    with keep.open(encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh, delimiter="\t"):
            note = rec.get("note") or ""
            if (rec.get("id") or "").strip():
                by_id[rec["id"].strip()] = note
            by_path[rec.get("path") or ""] = note
    return by_id, by_path


def collect_coverage(db: Path, lines: Path, keep: Path) -> tuple[dict[str, Counter], Counter, list[tuple[str, str, str, str]]]:
    """Per-mode coverage (hu/en/pending) of syncable speech lines, the reasons of the lines that stay English, and the clip list."""
    rows = {row_key(r): r for r in read_rows(lines) if row_key(r)}
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    finals = dict(con.execute("SELECT clip_id, source FROM finals").fetchall())
    verdicts = dict(con.execute("SELECT clip_id, tags FROM verdicts").fetchall())
    con.close()
    no_pair: set[str] = set()
    report = paths.STATE / "v3" / "derive_report.json"
    if report.is_file():
        data = json.loads(report.read_text(encoding="utf-8"))
        for key in ("skipped", "missing"):
            no_pair.update(data.get(key) or {})
    notes_id, notes_path = _keep_original_notes(keep)
    modes: dict[str, Counter] = defaultdict(Counter)
    reasons: Counter = Counter()
    english: list[tuple[str, str, str, str]] = []
    for cid, row in rows.items():
        path = row.get("path", "")
        speech = row.get("category") == "speech"
        tts = speech and row.get("rule") == "tts"
        mode = mode_of(path)
        source = finals.get(cid)
        if source == "accepted":
            if tts:
                modes[mode]["hu"] += 1
            continue
        key = (row.get("id") or "").strip()
        note = notes_id.get(key, "") if key else notes_path.get(path, "")
        if source == "keep_original" or (source is None and not tts):
            if not speech:
                reason = "nonspeech"
            elif row.get("rule") == "copy":
                reason = "machine_keep" if note.startswith("machine suggestion") else "owner_keep"
            elif "angol maradjon" in (verdicts.get(cid) or ""):
                reason = "owner_reject"
            else:
                reason = "no_pair"
            reasons[reason] += 1
            if tts:
                modes[mode]["en"] += 1
            english.append((cid, row.get("speaker", ""), path, reason))
        elif source is None and tts:
            if key in no_pair or cid in no_pair:
                reasons["no_pair"] += 1
                english.append((cid, row.get("speaker", ""), path, "no_pair"))
            else:
                reasons["no_audio"] += 1
                english.append((cid, row.get("speaker", ""), path, "no_audio"))
            modes[mode]["en"] += 1
    return modes, reasons, english


BEGIN, END = "<!-- BEGIN GENERATED (docs/render_status.py) -->", "<!-- END GENERATED -->"
BEGIN_MODES, END_MODES = "<!-- BEGIN GENERATED:modes (docs/render_status.py) -->", "<!-- END GENERATED:modes -->"
BEGIN_ENGLISH, END_ENGLISH = "<!-- BEGIN GENERATED:english (docs/render_status.py) -->", "<!-- END GENERATED:english -->"


def markdown(data: dict[str, Counter], stamp: str) -> str:
    kinds = Counter()
    for c in data.values():
        kinds.update(c)
    total = sum(kinds.values())
    out = [BEGIN, "",
           f"*Generálva: {stamp} (a `review.db` `finals` tábla alapján; kézzel ne szerkeszd).*", "",
           "| Mutató | Klip |", "|---|---:|",
           f"| Véglegesített sor összesen | **{n(total)}** |",
           f"| ebből magyar hang (normál beszéd) | {n(kinds['hu'])} |",
           f"| ebből magyar hang (MvM robot-sorok) | {n(kinds['mvm'])} |",
           f"| ebből angolul marad | {n(kinds['en'])} |", "",
           "| Beszélő | Magyar | MvM | Angolul marad | Összesen |", "|---|---:|---:|---:|---:|"]
    for sp in sorted(data, key=lambda s: -sum(data[s].values())):
        c = data[sp]
        out.append(f"| {sp} | {n(c['hu'])} | {n(c['mvm'])} | {n(c['en'])} | {n(sum(c.values()))} |")
    out += [f"| **Összesen** | **{n(kinds['hu'])}** | **{n(kinds['mvm'])}** | **{n(kinds['en'])}** | **{n(total)}** |", "", END]
    return "\n".join(out)


def n(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def pct(part: int, whole: int) -> str:
    return f"{part * 100 / whole:.1f}".replace(".", ",") + " %" if whole else "-"


def modes_markdown(modes: dict[str, Counter], stamp: str) -> str:
    total: Counter = Counter()
    out = [BEGIN_MODES, "",
           f"*Generálva: {stamp} (a review.db finals tábla alapján; kézzel ne szerkeszd).*", "",
           "| Játékmód | Szinkronizálható sor | Magyar hang | Magyar lefedettség | Angolul marad | Állapot |",
           "|---|---:|---:|---:|---:|---|"]
    for key, label in MODES:
        c = modes[key]
        total.update(c)
        syncable = c["hu"]
        out.append(f"| {label} | {n(syncable)} | {n(c['hu'])} | {pct(c['hu'], syncable)} | {n(c['en'])} | kész |")
    syncable = total["hu"]
    out += [f"| **Összesen** | **{n(syncable)}** | **{n(total['hu'])}** | **{pct(total['hu'], syncable)}** | "
            f"**{n(total['en'])}** | |", "", END_MODES]
    return "\n".join(out)


def english_markdown(reasons: Counter, stamp: str) -> str:
    out = [BEGIN_ENGLISH, "",
           f"*Generálva: {stamp} (a review.db finals tábla alapján; kézzel ne szerkeszd).*", "",
           "| Ok | Klip |", "|---|---:|"]
    for key, label in REASONS:
        if reasons[key]:
            out.append(f"| {label} | {n(reasons[key])} |")
    out += [f"| **Összesen** | **{n(sum(reasons.values()))}** |", "", END_ENGLISH]
    return "\n".join(out)


def svg(data: dict[str, Counter], stamp: str) -> str:
    total = sum(sum(c.values()) for c in data.values())
    kinds = Counter()
    for c in data.values():
        kinds.update(c)
    speakers = sorted(data, key=lambda s: -sum(data[s].values()))
    rows_h, top = 27, 62
    height = max(330, top + len(speakers) * rows_h + 50)
    w = 1060
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{height}" viewBox="0 0 {w} {height}" font-family="DejaVu Sans, Noto Sans, Arial, sans-serif">',
         f'<rect width="{w}" height="{height}" rx="10" fill="{BG}"/>',
         f'<rect x="14" y="14" width="400" height="260" rx="10" fill="{PANEL}" stroke="{BORDER}"/>',
         f'<text x="34" y="44" fill="{TEXT}" font-size="16" font-weight="700">Végleges anyag összetétele</text>']
    cx, cy, r, sw = 110, 150, 62, 30
    circ = 2 * math.pi * r
    o.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{TRACK}" stroke-width="{sw}"/>')
    cum = 0.0
    for key, _, color in KINDS:
        v = kinds[key]
        if not v:
            continue
        ln = circ * v / total
        o.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-dasharray="{ln:.2f} {circ - ln:.2f}" '
                 f'stroke-dashoffset="{-cum:.2f}" transform="rotate(-90 {cx} {cy})"/>')
        cum += ln
    o.append(f'<text x="{cx}" y="{cy + 6}" fill="{TEXT}" font-size="22" font-weight="700" text-anchor="middle">Σ {n(total)}</text>')
    o.append(f'<text x="{cx}" y="{cy + 26}" fill="{MUTED}" font-size="11" text-anchor="middle">KLIP</text>')
    for i, (key, label, color) in enumerate(KINDS):
        y = 100 + i * 46
        v = kinds[key]
        o.append(f'<rect x="224" y="{y - 10}" width="12" height="12" rx="3" fill="{color}"/>')
        o.append(f'<text x="244" y="{y}" fill="{TEXT}" font-size="13">{escape(label)}</text>')
        o.append(f'<rect x="244" y="{y + 8}" width="110" height="8" rx="4" fill="{TRACK}"/>')
        o.append(f'<rect x="244" y="{y + 8}" width="{max(2, 110 * v / total) if v else 0:.1f}" height="8" rx="4" fill="{color}"/>')
        o.append(f'<text x="404" y="{y}" fill="{TEXT}" font-size="13" font-weight="700" text-anchor="end">{n(v)}</text>')
        o.append(f'<text x="404" y="{y + 16}" fill="{MUTED}" font-size="11" text-anchor="end">{v * 100 / total:.0f} %</text>')
    px = 430
    o.append(f'<rect x="{px}" y="14" width="{w - px - 14}" height="{height - 28}" rx="10" fill="{PANEL}" stroke="{BORDER}"/>')
    o.append(f'<text x="{px + 20}" y="44" fill="{TEXT}" font-size="16" font-weight="700">Beszélőnként</text>')
    top_max = max(sum(data[s].values()) for s in speakers)
    bx, bw = px + 140, w - px - 140 - 140
    for i, sp in enumerate(speakers):
        y = top + i * rows_h
        tot = sum(data[sp].values())
        o.append(f'<text x="{px + 20}" y="{y + 11}" fill="{TEXT}" font-size="13">{escape(sp)}</text>')
        o.append(f'<rect x="{bx}" y="{y + 2}" width="{bw}" height="12" rx="6" fill="{TRACK}"/>')
        x = bx
        for key, _, color in KINDS:
            v = data[sp][key]
            if v:
                seg = bw * v / top_max
                o.append(f'<rect x="{x:.1f}" y="{y + 2}" width="{max(seg, 1.5):.1f}" height="12" fill="{color}"/>')
                x += seg
        o.append(f'<text x="{w - 70}" y="{y + 12}" fill="{TEXT}" font-size="13" font-weight="700" text-anchor="end">{n(tot)}</text>')
        o.append(f'<text x="{w - 28}" y="{y + 12}" fill="{MUTED}" font-size="12" text-anchor="end">{tot * 100 / total:.0f} %</text>')
    o.append(f'<text x="30" y="{height - 22}" fill="{MUTED}" font-size="11">Pillanatkép: {escape(stamp)} · forrás: state/review/review.db (finals) · docs/render_status.py</text>')
    o.append("</svg>")
    return "\n".join(o)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "img" / "status.svg")
    ap.add_argument("--md", type=Path, nargs="*", default=[ROOT / "docs" / "STATUS.md", ROOT / "README.md"], help="files whose BEGIN/END GENERATED block is replaced (skipped when missing)")
    ap.add_argument("--english-tsv", type=Path, default=ROOT / "docs" / "english-clips.tsv", help="per-clip list of the lines that stay English")
    args = ap.parse_args()
    data = collect(paths.STATE / "review" / "review.db", paths.STATE / "lines.tsv")
    modes, reasons, english = collect_coverage(paths.STATE / "review" / "review.db", paths.STATE / "lines.tsv",
                                               ROOT / "mapping" / "keep_original.tsv")
    stamp = time.strftime("%Y-%m-%d %H:%M")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(svg(data, stamp), encoding="utf-8")
    blocks = ((BEGIN, END, markdown(data, stamp)),
              (BEGIN_MODES, END_MODES, modes_markdown(modes, stamp)),
              (BEGIN_ENGLISH, END_ENGLISH, english_markdown(reasons, stamp)))
    for md in args.md:
        if not md.is_file():
            continue
        text = md.read_text(encoding="utf-8")
        changed = False
        for begin, end, body in blocks:
            if begin in text and end in text:
                head, rest = text.split(begin, 1)
                text = head + body + rest.split(end, 1)[1]
                changed = True
        if changed:
            md.write_text(text, encoding="utf-8")
            print(f"updated {md}")
    args.english_tsv.parent.mkdir(parents=True, exist_ok=True)
    tsv = ["clip_id\tspeaker\tpath\treason"]
    tsv += [f"{cid}\t{speaker}\t{path}\t{reason}" for cid, speaker, path, reason in sorted(english, key=lambda e: (e[1], e[2]))]
    args.english_tsv.write_text("\n".join(tsv) + "\n", encoding="utf-8")
    print(f"wrote {args.english_tsv}: {len(english)} english clips = " + ", ".join(f"{key} {reasons[key]}" for key, _ in REASONS))
    kinds = Counter()
    for c in data.values():
        kinds.update(c)
    print(f"wrote {args.out}: {sum(kinds.values())} finals = " + ", ".join(f"{label} {kinds[key]}" for key, label, _ in KINDS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
