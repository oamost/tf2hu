"""Read-only, derived readiness report for the TF2 Hungarian dubbing pipeline."""

from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
_HEADING = re.compile(r"^##\s+Tier\s+(\d+)\s+[—–-]\s+(.+?)\s*$")
_ROW = re.compile(r"^\|\s*(T\d+\.\d+)\s*\|")
_BATCH = re.compile(
    r"^\[(?P<timestamp>[^]]+)\].*?\[DUB\]\s+\[INFO\]\s+batch-complete\s+"
    r"speaker=(?P<speaker>\S+)\s+completed=(?P<count>\d+)\s+offset=(?P<offset>\d+)"
)


def parse_trackers(work_path: str | Path = ROOT / "WORK.md",
                   done_path: str | Path = ROOT / "DONE.md") -> dict:
    tiers: dict[int, dict] = {}

    def parse(path: str | Path, key: str) -> None:
        current = None
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            heading = _HEADING.match(line)
            if heading:
                number, title = int(heading.group(1)), heading.group(2)
                current = number
                tiers.setdefault(number, {"title": title, "done": [], "open": []})
                tiers[number]["title"] = title
                continue
            if current is not None:
                row = _ROW.match(line)
                if row:
                    tiers[current][key].append(row.group(1))

    parse(done_path, "done")
    parse(work_path, "open")
    tiers = dict(sorted(tiers.items()))
    by_tier = {}
    for number, tier in tiers.items():
        done, opened = len(tier["done"]), len(tier["open"])
        by_tier[number] = {"done": done, "open": opened,
                           "percent": round(100 * done / (done + opened), 1)
                           if done + opened else 100.0}
    return {"tiers": tiers,
            "done_total": sum(len(tier["done"]) for tier in tiers.values()),
            "open_total": sum(len(tier["open"]) for tier in tiers.values()),
            "by_tier": by_tier}


def _entries(path_map=None):
    if path_map is None:
        from mapping.path_map import build_path_map
        return build_path_map()
    return list(path_map)


def corpus_state(path_map=None, ledger_path: str | Path = ROOT / "state/dub_ledger.json") -> dict:
    entries = _entries(path_map)
    carried = sum(entry.verdict == "carry" for entry in entries)
    dropped = sum(entry.verdict == "drop" for entry in entries)
    synthesize = sum(entry.verdict == "translate" for entry in entries)
    by_speaker: dict[str, int] = {}
    for speaker, lines in _read_ledger(ledger_path).items():
        if isinstance(lines, dict):
            by_speaker[speaker] = len(lines)
    return {"extracted": len(entries), "total": len(entries) - dropped,
            "carried": carried, "dropped": dropped,
            "synthesize": synthesize,
            "ledger_lines": sum(by_speaker.values()),
            "outputs_on_disk": sum(entry.output_path.is_file() for entry in entries
                                   if entry.verdict != "drop"),
            "by_speaker": dict(sorted(by_speaker.items()))}


def _read_ledger(path: str | Path) -> dict:
    ledger = Path(path)
    if not ledger.is_file():
        return {}
    try:
        value = json.loads(ledger.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def production_rate(log_path: str | Path = ROOT / "log.txt", tail_lines: int = 4000,
                    gap_seconds: float = 1800.0) -> dict:
    """Rate over the most recent uninterrupted run, not over historic gaps.

    Batches from earlier ad-hoc runs are separated from the current run by long
    idle gaps. Averaging across those gaps understates throughput by an order of
    magnitude, so only the last contiguous segment is measured and the scope is
    reported alongside the number.
    """
    log = Path(log_path)
    if not log.is_file():
        return {"samples": 0, "lines_done": 0, "wall_seconds": 0.0,
                "lines_per_hour": None, "eta_hours": None,
                "scope": "no-log", "segments": 0}
    try:
        with log.open(encoding="utf-8", errors="replace") as stream:
            lines = list(deque(stream, maxlen=max(0, tail_lines)))
        from mapping.path_map import build_path_map
        valid_speakers = {entry.speaker for entry in build_path_map()
                          if entry.verdict == "translate"}
        records = []
        for line in lines:
            match = _BATCH.match(line)
            if match and match.group("speaker") in valid_speakers:
                try:
                    timestamp = datetime.fromisoformat(match.group("timestamp"))
                except ValueError:
                    continue
                records.append((timestamp, int(match.group("count"))))
    except OSError:
        records = []
    segments = 0
    segment = []
    for record in records:
        if segment and (record[0] - segment[-1][0]).total_seconds() > gap_seconds:
            segments += 1
            segment = []
        segment.append(record)
    if segment:
        segments += 1
    samples = len(segment)
    done = sum(count for _, count in segment)
    seconds = (segment[-1][0] - segment[0][0]).total_seconds() if samples >= 2 else 0.0
    hourly = done * 3600.0 / seconds if samples >= 2 and seconds > 0 else None
    if hourly:
        state = corpus_state()
        remaining = max(0, state["synthesize"] - state["ledger_lines"])
        eta = remaining / hourly
    else:
        eta = None
    return {"samples": samples, "lines_done": done, "wall_seconds": seconds,
            "lines_per_hour": hourly, "eta_hours": eta,
            "scope": "current_run" if segments else "no-runs", "segments": segments}


def _count(value) -> str:
    return str(value) if value is not None else "?"


def render_diagram(trackers=None, corpus=None, rate=None) -> str:
    trackers = trackers or parse_trackers()
    corpus = corpus or corpus_state()
    rate = rate or production_rate()
    qa_count = "?"  # no live QA ledger/count is read by this report
    install_count = "?"  # installation is not inspected as a readiness proxy
    tier_line = "Tracker tiers: " + ", ".join(f"Tier {tier}" for tier in trackers["tiers"])
    extracted = corpus.get("extracted", corpus["total"])
    return "\n".join((
        "Pipeline (counts are observed; ? = unavailable)",
        tier_line,
        f"[game VPK: {_count(extracted)}]",
        "        | extract",
        f"[input/: {_count(extracted)}]",
        "        |",
        f"[translation/: {_count(corpus['synthesize'])} active lines] + "
        f"[mapping/: {_count(extracted)} paths, {_count(corpus.get('dropped'))} dropped]",
        "        |",
        f"[pipeline/: synthesis {_count(rate['lines_done'])} batch lines / {_count(corpus['synthesize'])}; "
        f"RVC ?; mastering {_count(corpus['outputs_on_disk'])} outputs]",
        "        |",
        f"[output/: {_count(corpus['outputs_on_disk'])} files]",
        "        |",
        f"[qa/: {qa_count}]",
        "        |",
        f"[run/install_dub.py overlay: {install_count}]",
    ))


def render_readiness(trackers=None, corpus=None, rate=None) -> str:
    trackers = trackers or parse_trackers()
    corpus = corpus or corpus_state()
    rate = rate or production_rate()
    lines = ["Readiness", "Stages: game VPK -> input/ -> translation/ + mapping/ -> pipeline/ "
             "(synthesis -> RVC -> mastering) -> output/ -> qa/ -> run/install_dub.py overlay",
             "Tier | Done | Open | Percent", "-----|------|------|--------"]
    for tier, values in trackers["by_tier"].items():
        lines.append(f"Tier {tier} | {values['done']} | {values['open']} | {values['percent']:.1f}%")
    lines.extend(("", "Corpus", "Active | Dropped | Carried | Synthesize | Ledger lines | Outputs on disk",
                   "-------|---------|---------|------------|--------------|-----------------",
                   f"{corpus['total']} | {corpus.get('dropped', 0)} | {corpus['carried']} | {corpus['synthesize']} | "
                  f"{corpus['ledger_lines']} | {corpus['outputs_on_disk']}"))
    remaining = max(0, corpus["synthesize"] - corpus["ledger_lines"])
    lines.append("Status: production in progress" if remaining else "Status: synthesis ledger complete")
    lines.append(f"Production rate: {rate['lines_per_hour']:.2f} lines/hour"
                 if rate["lines_per_hour"] is not None else "Production rate: unknown (unproven)")
    lines.append(f"ETA: approximately {rate['eta_hours']:.2f} hours (estimate, not a promise)"
                 if rate["eta_hours"] is not None else "ETA: unknown (unproven)")
    lines.append(f"Rate samples: {rate['samples']}; measured batch lines: {rate['lines_done']}; "
                 f"wall time: {rate['wall_seconds']:.1f}s; scope: {rate.get('scope', 'unknown')}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--diagram", action="store_true")
    parser.add_argument("--readiness", action="store_true")
    parser.add_argument("--tail", type=int, default=4000)
    args = parser.parse_args(argv)
    trackers, corpus = parse_trackers(), corpus_state()
    rate = production_rate(tail_lines=args.tail)
    if args.as_json:
        print(json.dumps({"trackers": trackers, "corpus": corpus, "production_rate": rate},
                         ensure_ascii=False, sort_keys=True, indent=2))
        return 0
    show_diagram = not (args.diagram or args.readiness) or args.diagram
    show_readiness = not (args.diagram or args.readiness) or args.readiness
    if show_diagram:
        print(render_diagram(trackers, corpus, rate))
    if show_diagram and show_readiness:
        print()
    if show_readiness:
        print(render_readiness(trackers, corpus, rate))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
