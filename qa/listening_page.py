"""Build one static HTML page for single-pair or blind comparison listening.

The page is self-contained: no server, no network, no build step. It takes a JSON
manifest of items and writes a single file with audio players, a play-sequence
control, and lightweight per-line feedback kept in browser local storage.

Single-pair manifest shape (a JSON list):

    [{"id": "...", "speaker": "...", "kind": "...",
       "english_audio": "/abs/path.mp3", "hungarian_audio": "/abs/path.wav",
       "english_text": "...", "hungarian_text": "..."}]

Any item may also include optional free-text ``"notes"`` (for example,
``"model 4c447d - pretrained 40ep"``), shown in small text on its card.
``build_html`` and ``write_page`` accept an optional ``summary`` mapping such as
``{"medic": "model 4c447d - pretrained 40ep"}``, rendered in a collapsed
"Speaker models" header block, sorted by speaker. The JSON manifest remains a
list; page summaries are supplied through the Python API, not the CLI. All notes
and summary text are escaped. Without either addition, HTML is unchanged.

Comparison items use ``{"id": "...", "speaker": "...", "kind": "comparison",
"clips": [{"label": "private arm name", "audio": "/abs/path.wav"}, ...],
"text": "Hungarian text (optional)", "reference_text": "English (optional)",
"blind": true, "seed": "optional"}``. Clip labels are never rendered; blind
items are deterministically shuffled per id and seed.

Audio paths may be absolute; they are rewritten relative to the output page so the
page keeps working when the tree is moved.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import hashlib
import html
import json
import os
from pathlib import Path
import random
import sys


REQUIRED_FIELDS = ("id",)


def _validate_item(item: dict) -> None:
    has_clips = "clips" in item
    has_pair = "english_audio" in item or "hungarian_audio" in item
    if has_clips and has_pair:
        raise ValueError("ambiguous manifest: use clips or english_audio/hungarian_audio, not both")
    if has_clips:
        if not isinstance(item["clips"], list) or not item["clips"]:
            raise ValueError("comparison item clips must be a non-empty list")
        if any(not isinstance(clip, dict) or "audio" not in clip for clip in item["clips"]):
            raise ValueError("each comparison clip must contain audio")
    elif not ("english_audio" in item and "hungarian_audio" in item):
        raise ValueError("items missing required fields: each item needs either comparison clips or english_audio/hungarian_audio")


def _relative(target: str | Path, base_dir: str | Path) -> str:
    """Return a page-relative POSIX path, leaving absolute URLs untouched."""
    value = str(target)
    if "://" in value:
        return value
    path = Path(value)
    if not path.is_absolute():
        return path.as_posix()
    # A page usually lives in a staging directory far from the game tree, so the
    # relative path may climb out of it with "..": that is expected and correct.
    return Path(os.path.relpath(path.resolve(), Path(base_dir).resolve())).as_posix()


def _escaped(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _feedback_namespace(items: list[dict], base: Path) -> str:
    """Bind regenerated pages to their presented text and local audio bytes.

    Remote or absent audio is identified by its URL/path, not falsely given a
    content hash. Real owner sign-off pages must be rendered with --check-files.
    """
    identities = []
    for item in items:
        audio = ([clip["audio"] for clip in item["clips"]] if "clips" in item else
                 [item["english_audio"], item["hungarian_audio"]])
        fingerprints = []
        for value in audio:
            if "://" in str(value):
                fingerprints.append({"url": str(value)})
                continue
            path = Path(value)
            if not path.is_absolute():
                path = base / path
            if path.is_file():
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                fingerprints.append({"sha256": digest.hexdigest()})
            else:
                fingerprints.append({"missing": str(path.resolve())})
        identities.append({"item": item, "audio": fingerprints})
    digest = hashlib.sha256(json.dumps(identities, sort_keys=True, default=str).encode()).hexdigest()
    return "tf2hu-listening-flags-" + digest


def _identity_html(item: dict) -> str:
    """Render the measured identity score, when a take has one.

    The score is an ECAPA cosine against the character's own reference
    centroid, so it is only readable next to that speaker's self-similarity
    ceiling. Anything that is not a number is not rendered at all: a page must
    never show an unmeasured or wrongly typed value as if it were a result.
    """
    score = item.get("identity_score")
    if not isinstance(score, (int, float)):
        return ""
    label = f"id {float(score):.3f}"
    ceiling = item.get("identity_ceiling")
    if isinstance(ceiling, (int, float)):
        label += f" / {float(ceiling):.3f}"
        ratio = item.get("identity_ratio")
        if isinstance(ratio, (int, float)):
            label += f" ({float(ratio) * 100:.0f}% of ceiling)"
    title = ("ECAPA cosine to this speaker's own reference centroid, against "
             "the self-similarity ceiling of those same clips")
    return f'\n        <span class="identity" title="{_escaped(title)}">{_escaped(label)}</span>'


def _row(item: dict, base_dir: Path) -> str:
    line_id = _escaped(item["id"])
    speaker = _escaped(item.get("speaker", ""))
    kind = _escaped(item.get("kind", ""))
    notes = (f'\n      <p class="item-notes"><small>{_escaped(item["notes"])}</small></p>'
             if item.get("notes") else "")
    comparison = "clips" in item
    if comparison:
        clips = list(item["clips"])
        if item.get("blind"):
            key = f'{item["id"]}\0{item.get("seed", "")}'.encode("utf-8")
            rng = random.Random(int.from_bytes(hashlib.sha256(key).digest(), "big"))
            rng.shuffle(clips)
        players = "\n".join(
            f'        <div class="side"><label>{chr(65 + index)}</label>'
            f'<audio controls preload="none" src="{_escaped(_relative(clip["audio"], base_dir))}"></audio></div>'
            for index, clip in enumerate(clips))
        english_text = _escaped(item.get("reference_text", ""))
        hungarian_text = _escaped(item.get("text", ""))
        text = f'<p class="text"><span class="hu">{hungarian_text}</span><span class="en">{english_text}</span></p>'
        choices = [chr(65 + index) for index in range(len(clips))] + ["tie", "neither"]
        pref_controls = '''<span class="preferences">''' + "".join(
            f'<button type="button" data-preference="{choice}">{choice}</button>'
            for choice in choices) + "</span>"
    else:
        english_audio = _escaped(_relative(item["english_audio"], base_dir))
        hungarian_audio = _escaped(_relative(item["hungarian_audio"], base_dir))
        english_text = _escaped(item.get("english_text", ""))
        hungarian_text = _escaped(item.get("hungarian_text", ""))
        players = f'''        <div class="side"><label>HU</label><audio controls preload="none" src="{hungarian_audio}"></audio></div>
        <div class="side"><label>EN</label><audio controls preload="none" src="{english_audio}"></audio></div>'''
        text = f'<p class="text"><span class="hu">{hungarian_text}</span><span class="en">{english_text}</span></p>'
        pref_controls = ""
    return f"""    <section class="line" data-id="{line_id}" data-speaker="{speaker}"
             data-kind="{kind}">
      <header>
        <span class="who">{speaker}</span>
        <span class="id">{line_id}</span>
        <span class="kind">{kind}</span>{_identity_html(item)}
        <span class="flags">
          <button type="button" class="ok" title="sounds right">&#10003;</button>
          <button type="button" class="bad" title="flag a problem">&#10007;</button>
          {pref_controls}
        </span>
      </header>{notes}
      <div class="pair">{players}
      </div>
      {text}
      <input class="note" type="text" placeholder="what is wrong? (optional)">
    </section>"""


def build_html(items: list[dict], *, title: str, base_dir: str | Path,
               summary: Mapping[str, str] | None = None) -> str:
    """Return the complete page for the given manifest items."""
    if not items:
        raise ValueError("at least one item is required")
    missing = [str(index) for index, item in enumerate(items)
               if any(field not in item for field in REQUIRED_FIELDS)]
    if missing:
        raise ValueError(f"items missing required fields: {', '.join(missing)}")
    identifiers = [item["id"] for item in items]
    if any(not isinstance(value, str) or not value.strip()
           or any(separator in value for separator in "\t\r\n")
           for value in identifiers):
        raise ValueError("item IDs must be nonempty strings without TSV separators")
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("duplicate item ids would share saved listening verdicts")
    for item in items:
        _validate_item(item)
    base = Path(base_dir)
    feedback_key = _feedback_namespace(items, base)
    speakers = sorted({str(item.get("speaker", "")) for item in items})
    options = "\n".join(f'          <option value="{_escaped(name)}">{_escaped(name)}</option>'
                        for name in speakers)
    rows = "\n".join(_row(item, base) for item in items)
    metadata_styles = ""
    if any(item.get("notes") for item in items):
        metadata_styles += "  .item-notes { margin: .25rem 0; opacity: .75; }\n"
    summary_html = ""
    if summary:
        entries = "\n".join(f'    <dt>{_escaped(name)}</dt><dd>{_escaped(description)}</dd>'
                            for name, description in sorted(summary.items()))
        summary_html = f'''
<details class="model-summary">
  <summary>Speaker models</summary>
  <dl>
{entries}
  </dl>
</details>'''
        metadata_styles += """  .model-summary { margin: .5rem 0; font-size: .9em; overflow-wrap: anywhere; }
  .model-summary summary { cursor: pointer; }
  .model-summary dl { display: grid; grid-template-columns: auto minmax(0, 1fr);
                      gap: .15rem .75rem; margin: .5rem 0; }
  .model-summary dt { font-weight: 600; }
  .model-summary dd { margin: 0; }
"""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_escaped(title)}</title>
<style>
  :root {{ color-scheme: light dark; --edge: #8884; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0 auto; max-width: 1100px; padding: 1rem 1.25rem 4rem;
         font: 15px/1.45 system-ui, sans-serif; }}
  h1 {{ font-size: 1.25rem; margin: 0 0 .25rem; }}
  .toolbar {{ position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap;
             gap: .6rem; align-items: center; padding: .6rem 0;
             background: Canvas; border-bottom: 1px solid var(--edge); }}
  .toolbar select, .toolbar input, .toolbar button {{ font: inherit; padding: .25rem .5rem; }}
  .toolbar button {{ cursor: pointer; }}
  #status {{ opacity: .7; margin-left: auto; font-variant-numeric: tabular-nums; }}
  .line {{ border: 1px solid var(--edge); border-radius: 8px; padding: .6rem .75rem;
          margin: .75rem 0; }}
  .line.ok {{ border-color: #2a7; box-shadow: 0 0 0 1px #2a7 inset; }}
  .line.bad {{ border-color: #c33; box-shadow: 0 0 0 1px #c33 inset; }}
  .line.playing {{ background: color-mix(in srgb, Canvas 85%, Highlight); }}
  .line header {{ display: flex; flex-wrap: wrap; gap: .6rem; align-items: center; }}
  .who {{ font-weight: 600; }}
  .id, .kind {{ font-family: ui-monospace, monospace; font-size: .85em; opacity: .8; }}
  .identity {{ font-family: ui-monospace, monospace; font-size: .85em; opacity: .8;
    border: 1px solid currentColor; border-radius: .25em; padding: 0 .3em; }}
  .flags {{ margin-left: auto; display: flex; gap: .3rem; }}
  .flags button {{ width: 2rem; height: 1.8rem; cursor: pointer; font-size: 1rem; }}
  .flags button.ok.on {{ background: #2a7; color: #fff; border-color: #2a7; }}
  .flags button.bad.on {{ background: #c33; color: #fff; border-color: #c33; }}
  .preferences {{ display: flex; gap: .25rem; }}
  .preferences button {{ cursor: pointer; }}
  .preferences button.on {{ background: Highlight; color: HighlightText; }}
  .pair {{ display: grid; gap: .5rem; grid-template-columns: 1fr 1fr; margin: .5rem 0; }}
  .side {{ display: flex; align-items: center; gap: .5rem; min-width: 0; }}
  .side label {{ font-weight: 600; width: 2rem; }}
  .side audio {{ width: 100%; height: 34px; }}
  .text {{ margin: .25rem 0; display: flex; flex-wrap: wrap; gap: .35rem 1.25rem; }}
  .text .en {{ opacity: .65; }}
  .text .hu {{ font-weight: 600; }}
  .note {{ width: 100%; font: inherit; padding: .25rem .4rem; margin-top: .35rem; }}
{metadata_styles}  @media (max-width: 760px) {{ .pair {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<h1>{_escaped(title)}</h1>{summary_html}
<div class="toolbar">
  <button type="button" id="sequence">Play sequence</button>
  <button type="button" id="stop">Stop</button>
  <label>speaker <select id="speaker"><option value="">all</option>
{options}
  </select></label>
  <label><input type="checkbox" id="flagged"> flagged only</label>
  <button type="button" id="export">Copy findings</button>
  <span id="status"></span>
</div>
<main>
{rows}
</main>
<script>
const KEY = "{feedback_key}";
const rows = [...document.querySelectorAll(".line")];
const status = document.getElementById("status");
const store = () => {{
  try {{ return JSON.parse(localStorage.getItem(KEY) || "{{}}"); }} catch {{ return {{}}; }}
}};
const save = (data) => localStorage.setItem(KEY, JSON.stringify(data));

function paint() {{
  const data = store();
  rows.forEach((row) => {{
    const entry = data[row.dataset.id] || {{}};
    row.classList.toggle("ok", entry.verdict === "ok");
    row.classList.toggle("bad", entry.verdict === "bad");
    row.querySelector(".ok").classList.toggle("on", entry.verdict === "ok");
    row.querySelector(".bad").classList.toggle("on", entry.verdict === "bad");
    row.querySelectorAll("[data-preference]").forEach((button) =>
      button.classList.toggle("on", entry.preference === button.dataset.preference));
    const note = row.querySelector(".note");
    if (document.activeElement !== note) {{ note.value = entry.note || ""; }}
  }});
  const flagged = Object.values(store()).filter((e) => e.verdict || e.preference || e.note).length;
  const visible = rows.filter((r) => !r.hidden).length;
  status.textContent = `${{visible}} shown \\u00b7 ${{flagged}} flagged`;
}}

function setFlag(row, verdict) {{
  const data = store();
  const entry = data[row.dataset.id] || {{}};
  entry.verdict = entry.verdict === verdict ? "" : verdict;
  data[row.dataset.id] = entry;
  save(data);
  paint();
}}

rows.forEach((row) => {{
  row.querySelector(".ok").onclick = () => setFlag(row, "ok");
  row.querySelector(".bad").onclick = () => setFlag(row, "bad");
  row.querySelectorAll("[data-preference]").forEach((button) => {{
    button.onclick = () => {{
      const data = store();
      const entry = data[row.dataset.id] || {{}};
      entry.preference = entry.preference === button.dataset.preference ? "" : button.dataset.preference;
      data[row.dataset.id] = entry;
      save(data);
      paint();
    }};
  }});
  row.querySelector(".note").oninput = (event) => {{
    const data = store();
    data[row.dataset.id] = {{...data[row.dataset.id], note: event.target.value}};
    save(data);
    status.textContent = "note saved";
  }};
}});

const speakerFilter = document.getElementById("speaker");
const flaggedOnly = document.getElementById("flagged");
function applyFilter() {{
  const who = speakerFilter.value;
  const data = store();
  rows.forEach((row) => {{
    const entry = data[row.dataset.id] || {{}};
    const keep = (!who || row.dataset.speaker === who)
      && (!flaggedOnly.checked || entry.verdict || entry.preference || entry.note);
    row.hidden = !keep;
  }});
  paint();
}}
speakerFilter.onchange = applyFilter;
flaggedOnly.onchange = applyFilter;

let sequenceStop = false;
const wait = (audio) => new Promise((resolve) => {{
  const done = () => {{ audio.removeEventListener("ended", done);
                        audio.removeEventListener("error", done); resolve(); }};
  audio.addEventListener("ended", done);
  audio.addEventListener("error", done);
}});
document.getElementById("sequence").onclick = async () => {{
  sequenceStop = false;
  for (const row of rows.filter((r) => !r.hidden)) {{
    if (sequenceStop) break;
    const players = [...row.querySelectorAll("audio")];
    document.querySelectorAll(".playing").forEach((r) => r.classList.remove("playing"));
    row.classList.add("playing");
    row.scrollIntoView({{ block: "center", behavior: "smooth" }});
    for (const audio of players) {{
      if (sequenceStop) break;
      audio.currentTime = 0;
      audio.play().catch(() => {{}});
      await wait(audio);
    }}
  }}
  document.querySelectorAll(".playing").forEach((r) => r.classList.remove("playing"));
}};
document.getElementById("stop").onclick = () => {{
  sequenceStop = true;
  document.querySelectorAll("audio").forEach((a) => a.pause());
}};

document.getElementById("export").onclick = async () => {{
  const data = store();
  const lines = rows.filter((r) => data[r.dataset.id]?.verdict || data[r.dataset.id]?.preference || data[r.dataset.id]?.note)
    .map((r) => {{
      const e = data[r.dataset.id];
      return `${{r.dataset.id}}\\t${{r.dataset.speaker}}\\t${{r.dataset.kind}}\\t`
        + `${{e.verdict || ""}}\\t${{e.preference || ""}}\\t${{(e.note || "").replace(/\\t/g, " ")}}`;
    }});
  const body = ["id\\tspeaker\\tkind\\tverdict\\tpreference\\tnote", ...lines].join("\\n");
  try {{
    await navigator.clipboard.writeText(body);
    status.textContent = `${{lines.length}} finding(s) copied`;
  }} catch {{
    const area = document.createElement("textarea");
    area.value = body; document.body.appendChild(area); area.select();
    document.execCommand("copy"); area.remove();
    status.textContent = "findings copied";
  }}
}};

paint();
</script>
</body>
</html>
"""


def write_page(items: list[dict], output: str | Path, *, title: str,
               summary: Mapping[str, str] | None = None) -> Path:
    """Write the page next to audio it can reach and return its path."""
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(build_html(items, title=title, base_dir=target.parent, summary=summary),
                      encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a static A/B listening page")
    parser.add_argument("--items", required=True, help="JSON manifest of listening items")
    parser.add_argument("--output", required=True, help="HTML file to write")
    parser.add_argument("--title", default="Listening")
    parser.add_argument("--check-files", action="store_true",
                        help="fail if any referenced audio file is missing")
    args = parser.parse_args(argv)
    try:
        items = json.loads(Path(args.items).read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("manifest must be a JSON list")
        if args.check_files:
            missing = [str(audio) for item in items
                       for audio in ([clip.get("audio", "") for clip in item.get("clips", [])]
                                     if "clips" in item else
                                     [item.get("english_audio", ""), item.get("hungarian_audio", "")])
                       if not Path(str(audio)).is_file()]
            if missing:
                raise ValueError("missing audio files: " + ", ".join(missing[:5]))
        target = write_page(items, args.output, title=args.title)
    except (OSError, ValueError, KeyError) as error:
        print(f"listening page failed: {error}", file=sys.stderr)
        return 1
    print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
