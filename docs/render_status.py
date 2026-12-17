#!/usr/bin/env python3
"""Render docs/img/status.svg and the generated tables of docs/STATUS.md from the live data (read-only).

Left: composition of the final material (Magyar take = green, MvM robot lines = blue, Angol marad = yellow).
Right: the same split per speaker.  GitHub cannot run scripts inside a README, so this is a snapshot: run it again after every
finalization (and the derived-MvM / release steps) and commit the SVG.

    /data/project/tf2hu/thirdparty/venv/bin/python docs/render_status.py [--out docs/img/status.svg]
"""
from __future__ import annotations

import argparse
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

KINDS = (("hu", "Magyar take", "#7f9f82"), ("mvm", "MvM (robot-sorok)", "#5b8fd6"), ("en", "Angol marad", "#b29c55"))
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


def remaining(plan: Path, candidates: Path, lines: Path) -> Counter:
    """{speaker: planned clips that were never generated} (plan ids without an entry in candidates.json)."""
    speaker = {row_key(r): r["speaker"] for r in read_rows(lines) if row_key(r)}
    have = set(json.loads(candidates.read_text(encoding="utf-8")))
    planned = {i for b in json.loads(plan.read_text(encoding="utf-8"))["batches"] for i in b["ids"]}
    return Counter(speaker.get(i, "?") for i in planned - have)


BEGIN, END = "<!-- BEGIN GENERATED (docs/render_status.py) -->", "<!-- END GENERATED -->"


def markdown(data: dict[str, Counter], left: Counter, stamp: str) -> str:
    kinds = Counter()
    for c in data.values():
        kinds.update(c)
    total = sum(kinds.values())
    out = [BEGIN, "",
           f"*Generálva: {stamp} (a `review.db` `finals` tábla és a `state/v3/plan.json` alapján; kézzel ne szerkeszd).*", "",
           "| Mutató | Klip |", "|---|---:|",
           f"| Véglegesített sor összesen | **{n(total)}** |",
           f"| ebből magyar hang (normál beszéd) | {n(kinds['hu'])} |",
           f"| ebből magyar hang (MvM robot-sorok) | {n(kinds['mvm'])} |",
           f"| ebből angolul marad | {n(kinds['en'])} |",
           f"| Saját szövegű MvM-sor (2. fázis), amelyet még nem gyártottunk le | {n(sum(left.values()))} |", "",
           "| Beszélő | Magyar | MvM | Angolul marad | Összesen | Saját szövegű MvM, még nem legyártott |", "|---|---:|---:|---:|---:|---:|"]
    for sp in sorted(set(data) | set(left), key=lambda s: -sum(data[s].values()) if s in data else 0):
        c = data.get(sp, Counter())
        out.append(f"| {sp} | {n(c['hu'])} | {n(c['mvm'])} | {n(c['en'])} | {n(sum(c.values()))} | {n(left[sp])} |")
    out += [f"| **Összesen** | **{n(kinds['hu'])}** | **{n(kinds['mvm'])}** | **{n(kinds['en'])}** | **{n(total)}** | **{n(sum(left.values()))}** |", "", END]
    return "\n".join(out)


def n(value: int) -> str:
    return f"{value:,}".replace(",", " ")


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
    o.append(f'<text x="{cx}" y="{cy + 6}" fill="{TEXT}" font-size="26" font-weight="700" text-anchor="middle">{n(total)}</text>')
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
    args = ap.parse_args()
    data = collect(paths.STATE / "review" / "review.db", paths.STATE / "lines.tsv")
    stamp = time.strftime("%Y-%m-%d %H:%M")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(svg(data, stamp), encoding="utf-8")
    left = remaining(paths.STATE / "v3" / "plan.json", paths.STATE / "review" / "candidates.json", paths.STATE / "lines.tsv")
    for md in args.md:
        if not md.is_file():
            continue
        text = md.read_text(encoding="utf-8")
        if BEGIN in text and END in text:
            head, rest = text.split(BEGIN, 1)
            tail = rest.split(END, 1)[1]
            md.write_text(head + markdown(data, left, stamp) + tail, encoding="utf-8")
            print(f"updated {md}")
    kinds = Counter()
    for c in data.values():
        kinds.update(c)
    print(f"wrote {args.out}: {sum(kinds.values())} finals = " + ", ".join(f"{label} {kinds[key]}" for key, label, _ in KINDS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
