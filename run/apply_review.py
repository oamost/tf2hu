"""Apply the owner's dashboard review (state/review/review.db) to the pipeline, per speaker.

    python -m run.apply_review plan     --speaker heavy      # classify the rejected clips by their comments -> fixes (planned)
    python -m run.apply_review keep     --speaker heavy      # "maradjon az angol": rule=copy (mapping/keep_original.tsv + state/lines.tsv)
    python -m run.apply_review f5       --speaker heavy      # abolished (owner 2026-11-30): a no-op
    python -m run.apply_review drama3   --speaker heavy      # Drama 3 candidates with fresh seeds / varied tags (venv python)
    python -m run.apply_review select   --speaker heavy      # Whisper + low-band scoring, install the best candidate (rvc_env python)
    python -m run.apply_review rvc      --speaker heavy      # RVC re-conversion of the replaced clips (venv python)
    python -m run.apply_review record   --speaker heavy      # write the applied fixes to the database (the dashboard shows them)
    bash run/apply_review.sh heavy                           # all of it, in order, with the right interpreters

Comment classes (Hungarian, case-insensitive):  "maradjon az (eredeti) angol" -> keep_original;  "drama 3" -> drama3 (never F5);
"f5" -> f5;  tag / emotion / shouting complaints -> drama3_tags (varied tags);  everything else that asks for a new take -> drama3.
Accepted clips are never touched.  The owner's rejection is final for the old take: the verifier must not swap it back, so the
new take is installed by this module and the old one is kept under ``<tts dir>/_takes/review/``.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import wave
from pathlib import Path

from common import paths
from run.tts_batch import output_path, read_rows, relative_clip, row_key

DB = paths.STATE / "review" / "review.db"
WORK = paths.STATE / "review" / "fix_work"
KEEP_FILE = paths.ROOT / "mapping" / "keep_original.tsv"
ROUND = 1   # review round: round N uses its own Drama 3 attempts / F5 seeds and its own candidates (set by --round)


def d3_attempts() -> tuple[int, ...]:
    return tuple(61 + 3 * (ROUND - 1) + k for k in range(3))


def f5_seeds() -> tuple[int, ...]:
    return tuple(41 + 4 * (ROUND - 1) + k for k in range(4))


def round_names() -> set[str]:
    return {f"d3_a{a}.wav" for a in d3_attempts()} | {f"f5_s{x}.wav" for x in f5_seeds()}


def text_overrides(speaker: str) -> dict[str, dict]:
    """``fix_work/<speaker>.r<N>.text_overrides.tsv`` (written by the LLM from the owner's comments): id, hungarian, variants (``||``-separated tts_text), note."""
    path = WORK / f"{speaker}.r{ROUND}.text_overrides.tsv"
    out: dict[str, dict] = {}
    if path.is_file():
        for r in read_rows(path):
            out[r["id"]] = {"hungarian": r["hungarian"], "variants": [v.strip() for v in r["variants"].split("||") if v.strip()], "note": r.get("note", "")}
    return out


def also_f5(speaker: str) -> list[str]:
    path = WORK / f"{speaker}.r{ROUND}.also_f5.txt"
    return [x.strip() for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.is_file() else []
LONG_RATIO = 1.35
HARD_RATIO = 1.6   # a take this much longer than the original almost always loops the line: never install it when a plausible take exists
LOW_CAP, LOW_SUSPECT = 0.20, 0.69   # energy share below 300 Hz: accepted takes median 0.09, p90 0.34, p99 0.69; thin takes ~0.02. Credit up to 0.20; above p99 = rumble or distortion


def drop_looping(candidates: list[dict], orig: float | None) -> list[dict]:
    """Drop candidates far longer than the original (Drama 3 sometimes repeats the whole line).

    Duration ratios are only meaningful from about a second on; for very short lines the take is kept as is.
    When every candidate looks looped the caller still needs one, so the list is returned unchanged.
    """
    if not orig or orig < 1.0:
        return candidates
    plausible = [c for c in candidates if c["ratio"] <= HARD_RATIO]
    return plausible or candidates


def install_blocked(best: dict, orig: float | None) -> bool:
    """True when even the best candidate loops (every take is far longer than the original).

    Such a clip keeps its rejected take: a new text variant is needed, not another seed.
    """
    return bool(orig) and orig >= 1.0 and best["ratio"] > HARD_RATIO


# --------------------------------------------------------------------------- database
def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB, timeout=30)
    con.execute("""CREATE TABLE IF NOT EXISTS fixes(
        clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, action TEXT NOT NULL, original_comment TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, applied_at TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS fix_log(clip_id TEXT NOT NULL, applied_at TEXT NOT NULL, action TEXT NOT NULL DEFAULT '',
        original_comment TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '', PRIMARY KEY(clip_id, applied_at))""")
    cols = {r[1] for r in con.execute("PRAGMA table_info(fix_log)")}
    for name in ("action", "original_comment", "detail"):
        if name not in cols:
            con.execute(f"ALTER TABLE fix_log ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
    con.execute("""INSERT OR IGNORE INTO fix_log(clip_id, applied_at, action, original_comment, detail)
                   SELECT clip_id, applied_at, action, original_comment, detail FROM fixes""")
    con.execute("""CREATE TABLE IF NOT EXISTS finals(
        clip_id TEXT PRIMARY KEY, speaker TEXT NOT NULL, finalized_at TEXT NOT NULL, source TEXT NOT NULL, files TEXT NOT NULL DEFAULT '{}')""")
    return con


def now() -> str:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return stamp[:-2] + ":" + stamp[-2:]   # +01:00 (the dashboard parses both, the colon form is portable)


# Review v2 reason chips (dashboard tags) -> action.  F5 is abolished (owner 2026-11-30): Drama 3 errors are fixed
# with fresh seeds, varied tags or alternative wording (text overrides / tts_lexicon), never with F5.
TAG_ACTIONS = {"érzelemszegény": "drama3_tags", "magyar legyen": "revert_keep", "angol maradjon": "keep_original",
               "maradjon angol": "keep_original"}


def classify(comment: str, tags=None) -> str:
    """Action for a rejected clip: the v2 reason tags decide first, then the free comment (v1 wording)."""
    tags = [str(t).strip().lower() for t in (json.loads(tags) if isinstance(tags, str) and tags.startswith("[") else (tags or []))]
    for tag in tags:
        if tag in TAG_ACTIONS and TAG_ACTIONS[tag] != "drama3_tags":
            return TAG_ACTIONS[tag]
    low = (comment or "").lower()
    if re.search(r"angol", low) and re.search(r"maradjon|marad\b|tartsuk meg", low) and "angolul" not in low:
        return "keep_original"
    if re.search(r"magyar legyen|legyen magyar", low):
        return "revert_keep"
    other = [t for t in tags if t not in TAG_ACTIONS]
    if "érzelemszegény" in tags and not other:
        return "drama3_tags"
    if not other and re.search(r"\btag|érzelem|kiabál", low):
        return "drama3_tags"
    return "drama3"


def rejected(speaker: str) -> list[tuple[str, str, str]]:
    """(clip id, comment, tags JSON) of the clips the owner rejected and that are not finalized."""
    con = connect()
    rows = con.execute("""SELECT clip_id, comment, tags FROM verdicts WHERE speaker=? AND verdict='reject'
                          AND clip_id NOT IN (SELECT clip_id FROM finals) ORDER BY clip_id""", (speaker,)).fetchall()
    con.close()
    return rows


def lines_of(speaker: str) -> dict[str, dict]:
    """The lines table rows of a speaker by dashboard id (empty ids -> NS-<sha1>)."""
    return {row_key(r): r for r in read_rows(paths.STATE / "lines.tsv") if r["speaker"] == speaker and row_key(r)}


def suggested_keeps(con: sqlite3.Connection | None, speaker: str) -> set[str]:
    """Clips whose English original was kept by a machine suggestion (``suggest-keep``), not by the owner.

    The source of truth is ``mapping/keep_original.tsv`` (note starts with "machine suggestion"): the review
    tables were reset for review v2, the mapping file survives."""
    if not KEEP_FILE.is_file():
        return set()
    paths_ = {r["path"] for r in read_rows(KEEP_FILE)
              if r.get("speaker") == speaker and (r.get("note") or "").startswith("machine suggestion")}
    return {i for i, r in lines_of(speaker).items() if r["path"] in paths_}


def planned(speaker: str) -> dict[str, list[tuple[str, str]]]:
    """Rejected clips by action.  A rejected machine keep-suggestion is reverted to Hungarian first
    (``revert_keep``) unless the comment itself asks to keep the English original."""
    by: dict[str, list[tuple[str, str]]] = {}
    suggested = suggested_keeps(None, speaker)
    extra = os.environ.get("APPLY_EXTRA_FILE")   # +2 variants for clips that keep their current take as A
    if extra:
        by["extra"] = [(i.strip(), "extra variants (v1 final)") for i in Path(extra).read_text(encoding="utf-8").splitlines() if i.strip()]
        return by
    bulk = os.environ.get("APPLY_BULK_FILE")   # review v2 bulk regeneration: ids from a file, no verdict needed
    if bulk:
        for line in Path(bulk).read_text(encoding="utf-8").splitlines():
            clip_id = line.strip()
            if clip_id:
                by.setdefault("drama3", []).append((clip_id, "bulk regeneration (line review / F5 replacement)"))
        return by
    for clip_id, comment, tags in rejected(speaker):
        action = classify(comment, tags)
        if clip_id in suggested and action != "keep_original":
            action = "revert_keep"
        by.setdefault(action, []).append((clip_id, comment))
    return by


# ------------------------------------------------------------------ machine keep-English suggestions
SUGGEST_SPEAKERS = ("demoman", "engineer", "heavy", "medic", "pyro", "scout", "sniper", "soldier", "spy")
_INTERJECTION = re.compile(r"^(?:(?:h[aáoóeé]+)+h*|[aáoóuúüűeéöő]+h*|hú+|uh+|ah+|jaj+|aj+|nyá+h*|hm+|öh+|éh+|juhú+|jé+|hé+|ugh|"
                           r"grr+|hah[aá]*|hihi|hehe|ja+|na|hopp?|uff|puff|bumm)$")
# words the owner usually kept Hungarian (<= 50 % kept English in the first 5580 decisions): never a suggestion
_MEANINGFUL = re.compile(r"^(?:ja+|hé+|hahó+|na|puff)$")
SUGGEST_COMMENT = "(gépi javaslat) maradjon az eredeti angol"
SUGGEST_DETAIL = ("Gépi javaslat a korábbi döntéseid mintája alapján (nevetés / nyögés / taunt-hang / indulatszó): "
                  "az angol eredeti szól. Elfogadod = angol marad; elutasítod (pl. „magyar legyen”) = visszaáll a magyar take.")


def is_interjection(text: str) -> bool:
    """True when every word of ``text`` is a laugh / grunt / interjection (``Haha!``, ``Hú hú!``, ``Nyááh!``)."""
    words = re.findall(r"[\wáéíóöőúüű]+", (text or "").lower())
    return (bool(words) and all(_INTERJECTION.match(w) for w in words)
            and not any(_MEANINGFUL.match(w) for w in words))


def suggest_keep_row(row: dict) -> bool:
    """The owner's keep-English pattern (93 % precision on 5580 reviewed clips): non-speech or pure interjection."""
    return row.get("rule") in ("tts", "rvc_only") and (row.get("category") == "nonspeech" or is_interjection(row.get("hungarian", "")))


def _set_rule(paths_to_rule: dict[str, str], keep: bool) -> int:
    """Patch ``state/lines.tsv``: rule and the ``[EN]`` tag of the given paths; returns the changed row count."""
    table = paths.STATE / "lines.tsv"
    with table.open(encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t"); header = next(reader); rows = list(reader)
    ip, ir, it = header.index("path"), header.index("rule"), header.index("tags")
    changed = 0
    for r in rows:
        if r[ip] not in paths_to_rule:
            continue
        rule = paths_to_rule[r[ip]]
        tags = r[it] if keep else re.sub(r"^\[EN\]\s*", "", r[it])
        if keep and "[EN]" not in tags:
            tags = "[EN] " + tags if tags else "[EN]"
        if (r[ir], r[it]) != (rule, tags):
            r[ir], r[it] = rule, tags; changed += 1
    tmp = table.with_suffix(".tsv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(header) + "\n")
        for r in rows:
            fh.write("\t".join(r) + "\n")
    os.replace(tmp, table)
    return changed


def step_suggest_keep(speaker: str, apply: bool = False) -> None:
    """Machine keep-English suggestions for clips the owner has not judged yet (status ``suggested``:
    yellow in the dashboard, never finalized without the owner's accept)."""
    if speaker not in SUGGEST_SPEAKERS:
        print(f"suggest-keep: {speaker} is not a validated speaker, nothing to do")
        return
    con = connect()
    judged = {r[0] for r in con.execute("SELECT clip_id FROM verdicts")}
    fixed = {r[0] for r in con.execute("SELECT clip_id FROM fixes")}
    picks = [(i, r) for i, r in sorted(lines_of(speaker).items())
             if i not in judged and i not in fixed and suggest_keep_row(r)]
    print(f"suggest-keep {speaker}: {len(picks)} clips" + ("" if apply else " (dry run, --apply writes)"))
    if not apply or not picks:
        con.close(); return
    existing = {r["path"] for r in read_rows(KEEP_FILE)} if KEEP_FILE.is_file() else set()
    with KEEP_FILE.open("a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerows((r["path"], speaker, r.get("id", ""), "machine suggestion (owner pattern), not yet confirmed")
                    for _, r in picks if r["path"] not in existing)
    changed = _set_rule({r["path"]: "copy" for _, r in picks}, keep=True)
    for clip_id, _ in picks:
        write_fix(con, clip_id, speaker, "keep_original", SUGGEST_COMMENT, SUGGEST_DETAIL, status="suggested")
    con.commit(); con.close()
    print(f"suggest-keep {speaker}: applied, lines.tsv rows changed: {changed}")


def step_revert_keep(speaker: str) -> None:
    """Rejected machine keep-suggestions go back to the Hungarian take (the converted clip is still there)."""
    items = planned(speaker).get("revert_keep", [])
    if not items:
        print("revert_keep: nothing"); return
    lines = lines_of(speaker)
    rows = {i: lines[i] for i, _ in items if i in lines}
    back = {r["path"]: ("rvc_only" if r.get("category") == "nonspeech" else "tts") for r in rows.values()}
    if KEEP_FILE.is_file():
        kept = [r for r in read_rows(KEEP_FILE) if r["path"] not in back]
        with KEEP_FILE.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(("path", "speaker", "id", "note"))
            w.writerows((r["path"], r["speaker"], r["id"], r["note"]) for r in kept)
    changed = _set_rule(back, keep=False)
    con = connect()
    for clip_id, comment in items:
        if clip_id in rows:
            write_fix(con, clip_id, speaker, "revert_keep", comment,
                      "A gépi „maradjon angol” javaslatot elutasítottad: újra a magyar take szól.")
    con.commit(); con.close()
    print(f"revert_keep: {len(rows)} clips back to Hungarian, lines.tsv rows changed: {changed}")


def write_fix(con: sqlite3.Connection, clip_id: str, speaker: str, action: str, comment: str, detail: str, status: str = "applied") -> None:
    stamp = now()
    con.execute("INSERT OR REPLACE INTO fix_log(clip_id, applied_at, action, original_comment, detail) VALUES(?,?,?,?,?)",
                (clip_id, stamp, action, comment, detail))   # fix history + the epoch boundary of the listening counter
    con.execute("""INSERT INTO fixes(clip_id, speaker, action, original_comment, detail, status, applied_at) VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(clip_id) DO UPDATE SET action=?, original_comment=?, detail=?, status=?, applied_at=?""",
                (clip_id, speaker, action, comment, detail, status, stamp, action, comment, detail, status, stamp))


# --------------------------------------------------------------------------- steps
def step_plan(speaker: str) -> None:
    by = planned(speaker)
    for action, items in sorted(by.items()):
        print(f"{action:14s} {len(items)}")
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / f"{speaker}.plan.json").write_text(json.dumps({a: i for a, i in by.items()}, ensure_ascii=False, indent=1), encoding="utf-8")


def step_keep(speaker: str) -> None:
    by, lines = planned(speaker), lines_of(speaker)
    items = by.get("keep_original", [])
    if not items:
        print("keep_original: nothing")
        return
    existing = {r["path"] for r in read_rows(KEEP_FILE)} if KEEP_FILE.is_file() else set()
    new_rows = []
    for clip_id, comment in items:
        row = lines.get(clip_id)
        if row is None:
            print(f"keep_original: {clip_id} not in lines.tsv")
            continue
        if row["path"] not in existing:
            new_rows.append((row["path"], speaker, row["id"], "owner review: the English original stays"))
    if new_rows:
        header_needed = not KEEP_FILE.is_file()
        with KEEP_FILE.open("a", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            if header_needed:
                w.writerow(("path", "speaker", "id", "note"))
            w.writerows(new_rows)
    keep_paths = {lines[i]["path"] for i, _ in items if i in lines}
    # patch the current lines table (mapping/lines.py applies the same override when it is regenerated)
    table = paths.STATE / "lines.tsv"
    with table.open(encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t"); header = next(reader); rows = list(reader)
    ip, ir, it = header.index("path"), header.index("rule"), header.index("tags")
    changed = 0
    for r in rows:
        if r[ip] in keep_paths:
            if r[ir] != "copy":
                r[ir] = "copy"; changed += 1
            if "[EN]" not in r[it]:   # mark the English original on the dashboard (mapping/lines.py does the same on rebuild)
                r[it] = "[EN] " + r[it] if r[it] else "[EN]"
    tmp = table.with_suffix(".tsv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(header) + "\n")
        for r in rows:
            fh.write("\t".join(r) + "\n")
    os.replace(tmp, table)
    con = connect()
    for clip_id, comment in items:
        if clip_id in lines:
            write_fix(con, clip_id, speaker, "keep_original", comment,
                      "Az angol eredeti marad: rule=copy (mapping/keep_original.tsv), a csomagba bájtazonosan kerül; az RVC és a mastering kihagyja.")
    con.commit(); con.close()
    print(f"keep_original: {len(items)} clips, lines.tsv rows changed: {changed}, new override rows: {len(new_rows)}")


def tag_variants(row: dict, comment: str, k: int) -> str:
    """The tts_text of candidate ``k`` for a clip with a tag / emotion complaint."""
    text = (row.get("tts_text") or "").strip()
    tags = re.findall(r"\[[^\]]+\]", text)
    body = re.sub(r"^(\s*\[[^\]]+\])+\s*", "", text)
    low = comment.lower()
    if "kiabál" in low or "elég érzelem" in low:
        options = [f"[angry][shouting] {body.upper()}", f"[shouting][angry] {body.rstrip('!.')}!!", "[excited][shouting] " + body]
    elif "több érzelem" in low:
        options = ["[delighted][excited] " + body, "[excited] " + body, "[delighted][shouting] " + body]
    else:   # tag variation asked ("tagek variálása"): other direction tags around the same words
        options = ["[shouting] " + body, "[angry][shouting] " + body, "[determined][shouting] " + body]
    return options[k % len(options)]


def work_ids(speaker: str, actions: tuple[str, ...]) -> list[tuple[str, str, str]]:
    by = planned(speaker)
    items = [(i, c, a) for a in actions for i, c in by.get(a, [])]
    only = os.environ.get("APPLY_ONLY_IDS")
    if only:   # a later round often concerns a subset: the fixed clips must not be regenerated
        wanted = {line.strip() for line in Path(only).read_text(encoding="utf-8").splitlines() if line.strip()}
        items = [item for item in items if item[0] in wanted]
    return items


# ------------------------------------------------------------------ second failure -> the LLM rewords the line
REWORD_MIN_VARIANTS = 3   # one reworded tts_text per Drama 3 candidate of the round


def needs_reword(items, regen_rounds: dict[str, int], overrides: dict[str, dict]) -> list[str]:
    """Ids rejected again after at least one regeneration round that still lack >= 3 reworded variants.

    Owner rule (2026-11-30): a clip that is still faulty at its second review gets a WORD-LEVEL rewrite by the LLM
    (alternative words / phrasing, same meaning, fitting the original length) and the 3 Drama 3 candidates of the
    round use the 3 rewritten texts (``fix_work/<speaker>.r<N>.text_overrides.tsv``).  A clip flagged "érzelemszegény"
    (action drama3_tags) always gets 3 LLM-written tag variants: stronger / different tags at the start AND where the
    emotion changes inside the line (``[calm] Rendben. [angry][shouting] De most már elég!``), same words."""
    out = []
    for clip_id, _comment, action in items:
        second = regen_rounds.get(clip_id, 0) >= 1
        emotion = action == "drama3_tags"   # flat emotion: the LLM writes 3 tag variants (also inside the line), not a fixed recipe
        if (second or emotion) and len(overrides.get(clip_id, {}).get("variants", [])) < REWORD_MIN_VARIANTS:
            out.append(clip_id)
    return out


def step_reword(speaker: str) -> None:
    """Gate before the Drama 3 step: list the second-failure clips that need the LLM's reworded variants and stop."""
    if os.environ.get("APPLY_BULK_FILE"):
        print("reword: bulk regeneration (no owner rejection): skipped"); return
    items = work_ids(speaker, ("drama3", "drama3_tags"))
    con = connect()
    rounds = dict(con.execute("""SELECT clip_id, COUNT(*) FROM fix_log WHERE action IN ('drama3','drama3_tags','f5')
                                 GROUP BY clip_id""").fetchall())
    con.close()
    missing = needs_reword(items, rounds, text_overrides(speaker))
    path = WORK / f"{speaker}.r{ROUND}.reword_needed.tsv"
    if not missing:
        print("reword: nothing (no second failures without reworded variants)")
        if path.is_file():
            path.unlink()
        return
    lines, comments = lines_of(speaker), {i: c for i, c, _ in items}
    english = {r["path"]: r["english"] for r in read_rows(paths.STATE / "english.tsv")} if (paths.STATE / "english.tsv").is_file() else {}
    flags = {r["id"]: r.get("heard", "") or r.get("words", "") for r in read_rows(paths.STATE / "review" / "word_flags.tsv")} \
        if (paths.STATE / "review" / "word_flags.tsv").is_file() else {}
    WORK.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(("id", "failed_rounds", "hungarian", "tts_text", "english", "original_duration_sec", "comment", "word_flags"))
        for i in missing:
            r = lines.get(i, {})
            w.writerow((i, rounds.get(i, 0), r.get("hungarian", ""), r.get("tts_text", ""), english.get(r.get("path", ""), ""),
                        r.get("original_duration_sec", ""), comments.get(i, "").replace("\t", " "), flags.get(i, "")))
    print(f"reword: {len(missing)} clips failed again after a fix -> the LLM must write {REWORD_MIN_VARIANTS} reworded tts_text "
          f"variants each into {WORK / f'{speaker}.r{ROUND}.text_overrides.tsv'} (columns id, hungarian, variants, note); list: {path}")
    raise SystemExit(3)


def also_d3_ids() -> set[str]:
    """``APPLY_ALSO_D3``: ids that must get Drama 3 candidates although their comment classified them as F5-only.

    The owner's "f5 fallback" means "regenerate, F5 is the fallback", not "F5 only": when every F5 seed mis-says a
    very short line there has to be another engine to fall back on."""
    path = os.environ.get("APPLY_ALSO_D3")
    if not path:
        return set()
    return {x.strip() for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()}


def drama3_items(speaker: str) -> list[tuple[str, str, str]]:
    """The clips the Drama 3 step works on: drama3/drama3_tags plus the forced F5-classified ones, rule=tts only."""
    items = work_ids(speaker, ("drama3", "drama3_tags"))
    forced = also_d3_ids()
    if forced:
        items += [item for item in work_ids(speaker, ("f5",)) if item[0] in forced]
    lines = lines_of(speaker)
    return [(i, c, a) for i, c, a in items if i in lines and lines[i]["rule"] == "tts"]


def snapshot_rejected(speaker: str, lines: dict[str, dict], items: list[tuple[str, str, str]],
                      tts_root: Path | None = None) -> int:
    """Copy the rejected take (the current final file) to ``_takes/review/`` before ``tts_batch`` moves it away.

    ``tts_batch`` archives the current file to ``_takes/`` before every synthesis, and ``restore_missing``
    only restores MISSING files, so by ``step_select`` the final file holds the last Drama 3 candidate, not
    the take the owner rejected -- capture the rejected take up front, at the start of the Drama 3 step.
    """
    n = 0
    for clip_id, _, _ in items:
        row = lines.get(clip_id)
        if row is None:
            continue
        wav = output_path(speaker, row["path"], tts_root)
        name = f"{wav.stem}.rejected.wav" if ROUND == 1 else f"{wav.stem}.rejected_r{ROUND}.wav"
        marker = wav.parent / "_takes" / "review" / name
        if wav.is_file() and not marker.exists():
            marker.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(wav, marker)
            n += 1
    return n


def step_drama3(speaker: str) -> None:
    extra_mode = bool(os.environ.get("APPLY_EXTRA_FILE"))
    items = [(i, c, "extra") for i, c in planned(speaker).get("extra", [])] if extra_mode else drama3_items(speaker)
    lines = lines_of(speaker)
    over = text_overrides(speaker)
    print(f"drama3 candidates (round {ROUND}): {len(items)} clips x {len(d3_attempts())} attempts")
    WORK.mkdir(parents=True, exist_ok=True)
    ids_file = WORK / f"{speaker}.d3_ids.txt"
    ids_file.write_text("".join(f"{i}\n" for i, _, _ in items), encoding="utf-8")
    print(f"drama3: rejected-take snapshots {snapshot_rejected(speaker, lines, items)}")
    py = sys.executable
    for k, attempt in enumerate(d3_attempts()[:EXTRA_TAKES] if extra_mode else d3_attempts()):
        tmp = WORK / f"{speaker}.d3_lines_{attempt}.tsv"
        all_rows = read_rows(paths.STATE / "lines.tsv")
        variants = {i: c for i, c, a in items if a == "drama3_tags"}
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            fh.write("\t".join(all_rows[0].keys()) + "\n")
            for r in all_rows:
                key = row_key(r)
                if r["speaker"] == speaker and key in over and over[key]["variants"]:
                    r = dict(r, tts_text=over[key]["variants"][k % len(over[key]["variants"])])
                elif r["speaker"] == speaker and key in variants:
                    r = dict(r, tts_text=tag_variants(r, variants[key], k))
                fh.write("\t".join(r.values()) + "\n")
        done_marker = WORK / f"{speaker}.d3_done_{attempt}"
        if done_marker.exists():
            print(f"attempt {attempt}: already done"); continue
        # the table carries the row ids; tts_batch matches --only-ids against the row id column (NS ids have none: those are never retaken)
        cmd = [py, "-m", "run.tts_batch", "--speaker", speaker, "--lines", str(tmp), "--only-ids", str(ids_file), "--attempt", str(attempt),
               "--batch-size", "48", "--threads", "8", "--cpu-expert-layers", "10"]
        print("run:", " ".join(cmd[2:]), flush=True)
        rc = subprocess.run(cmd, check=False).returncode
        print(f"attempt {attempt}: rc={rc}")
        for i, _, _ in items:
            wav = output_path(speaker, lines[i]["path"])
            if wav.is_file():
                dest = WORK / "cands" / i
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copy2(wav, dest / f"d3_a{attempt}.wav")
        done_marker.write_text(now())
    # whatever the last run left as the final file is just one more candidate: put the ORIGINAL (rejected) take back for now
    subprocess.run([py, "-m", "run.restore_missing", "--speaker", speaker], check=False)


def step_f5(speaker: str) -> None:
    """Abolished (owner 2026-11-30): Drama 3 errors are fixed with alternative wording, not with F5."""
    print("f5: abolished (owner decision 2026-11-30); nothing to do")


def wav_stats(path: Path) -> tuple[float, float]:
    """(seconds, share of the spectral energy below 300 Hz): a thin, head-voice take has almost none of it."""
    import numpy as np
    with wave.open(str(path), "rb") as fh:
        n, rate, width, ch = fh.getnframes(), fh.getframerate(), fh.getsampwidth(), fh.getnchannels()
        data = np.frombuffer(fh.readframes(n), dtype=np.int16 if width == 2 else np.int32).astype(np.float64)
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    seconds = len(data) / rate
    frame, hop = 1024, 512
    if len(data) < frame:
        return seconds, 0.0
    win = np.hanning(frame)
    spec = np.abs(np.array([np.fft.rfft(data[i:i + frame] * win) for i in range(0, len(data) - frame, hop)])) ** 2
    freq = np.fft.rfftfreq(frame, 1 / rate)
    return seconds, float(spec[:, freq < 300].sum() / (spec.sum() + 1e-9))


def step_select(speaker: str) -> None:
    from run import tts_verify as verify
    lines = lines_of(speaker)
    plan = {i: (c, a) for i, c, a in work_ids(speaker, ("drama3", "drama3_tags", "f5"))}
    engine = verify.whisper_transcriber()
    results: dict[str, dict] = {}
    for clip_id, (comment, action) in plan.items():
        cdir = WORK / "cands" / clip_id
        cands = sorted(p for p in cdir.glob("*.wav") if p.name in round_names()) if cdir.is_dir() else []
        if not cands or clip_id not in lines:
            continue
        row = lines[clip_id]
        orig = float(row.get("original_duration_sec") or 0) or None
        hyps = engine([str(p) for p in cands])
        scored = []
        for path, hyp in zip(cands, hyps):
            ev = verify.evaluate(row["hungarian"], hyp)
            seconds, low = wav_stats(path)
            ratio = (seconds / orig) if orig else 1.0
            scored.append({"file": path.name, "wer": ev["wer"], "metric": ev.get("metric"), "verdict": ev["verdict"], "hyp": ev["hyp_text"], "ref": ev["ref_text"],
                           "low": round(low, 4), "seconds": round(seconds, 3), "ratio": round(ratio, 3)})
        thin = "vékony" in comment.lower()
        kept = drop_looping(scored, orig)
        if len(kept) < len(scored):
            print(f"{clip_id}: dropped {len(scored) - len(kept)} looping candidate(s) (ratio > {HARD_RATIO})", flush=True)
        scored = kept
        def key(s):
            base = (0 if s["verdict"] == "ok" else 1, 1 if s["low"] > LOW_SUSPECT else 0, 1 if s["ratio"] > LONG_RATIO else 0)
            low = min(s["low"], LOW_CAP)   # a deeper voice is better only up to the natural range
            return base + ((-low, s["wer"]) if thin else (s["wer"], -low))
        scored.sort(key=key)
        if install_blocked(scored[0], orig):
            print(f"{clip_id}: every candidate loops (best ratio {scored[0]['ratio']:.2f}); the rejected take stays", flush=True)
            results[clip_id] = {"best": scored[0], "all": scored, "thin": thin, "action": action, "comment": comment, "skip": True}
            continue
        results[clip_id] = {"best": scored[0], "all": scored, "thin": thin, "action": action, "comment": comment}
        print(f"{clip_id} {action:12s} best={scored[0]['file']} verdict={scored[0]['verdict']} wer={scored[0]['wer']:.2f} low={scored[0]['low']:.3f} ({len(scored)} cands)", flush=True)
    (WORK / f"{speaker}.select.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    # install: the rejected take goes to _takes/review/, the chosen candidate becomes the final file
    state_rows: dict[str, list[tuple]] = {"verify": [], "fallback": []}
    for clip_id, res in results.items():
        if res.get("skip"):   # every candidate loops: a text change is needed, not another take
            continue
        row = lines[clip_id]
        final = output_path(speaker, row["path"])
        keep_dir = final.parent / "_takes" / "review"
        keep_dir.mkdir(parents=True, exist_ok=True)
        old_marker = keep_dir / (f"{final.stem}.rejected.wav" if ROUND == 1 else f"{final.stem}.rejected_r{ROUND}.wav")
        if final.is_file() and not old_marker.exists():
            shutil.copy2(final, old_marker)
        src = WORK / "cands" / clip_id / res["best"]["file"]
        tmp = final.with_name(final.name + ".review.tmp")
        shutil.copy2(src, tmp)
        os.replace(tmp, final)
        b = res["best"]
        attempt = 70 + (int(re.search(r"(\d+)\.wav$", b["file"]).group(1)) if re.search(r"\d+\.wav$", b["file"]) else 0)
        state_rows["verify"].append((clip_id, str(final), b["ref"], b["hyp"], f"{b['wer']:.4f}", b.get("metric") or "wer", b["verdict"], attempt, "", 0))
        if b["file"].startswith("f5"):
            state_rows["fallback"].append((clip_id, "f5", attempt, "native_imre", f"{b['seconds']:.3f}", f"{float(row.get('original_duration_sec') or 0):.3f}"))
    for table, key in (("tts_verify", "verify"), ("fallback_run", "fallback")):
        if not state_rows[key]:
            continue
        path = paths.STATE / table / f"{speaker}.tsv"
        with path.open("a", encoding="utf-8", newline="") as fh:
            for r in state_rows[key]:
                fh.write("\t".join(str(x) for x in r) + "\n")
    print(f"installed {len(results)} takes")


def step_retext(speaker: str) -> None:
    """Apply the owner's text corrections (translation/<speaker>.tsv + state/lines.tsv) from the round's text_overrides file."""
    over = text_overrides(speaker)
    if not over:
        print("retext: nothing"); return
    def patch(table: Path, id_col: str, hu_col: str, tts_col: str) -> int:
        lines = table.read_text(encoding="utf-8").split("\n")
        header = lines[0].split("\t"); ii, hi, ti = header.index(id_col), header.index(hu_col), header.index(tts_col)
        n = 0
        for k in range(1, len(lines)):
            cells = lines[k].split("\t")
            if len(cells) > max(ii, hi, ti) and cells[ii] in over:
                o = over[cells[ii]]
                if o["hungarian"]:
                    cells[hi] = o["hungarian"]
                if o["variants"]:
                    cells[ti] = o["variants"][0]
                lines[k] = "\t".join(cells); n += 1
        tmp = table.with_suffix(".tsv.tmp"); tmp.write_text("\n".join(lines), encoding="utf-8"); os.replace(tmp, table)
        return n
    n1 = patch(paths.ROOT / "translation" / f"{speaker}.tsv", "id", "hungarian", "tts_text")
    n2 = patch(paths.STATE / "lines.tsv", "id", "hungarian", "tts_text")
    print(f"retext: translation rows {n1}, lines rows {n2}")


def step_rvc(speaker: str) -> None:
    ids = [i for i, _, _ in work_ids(speaker, ("drama3", "drama3_tags", "f5"))]
    lines = lines_of(speaker)
    rows = read_rows(paths.STATE / "lines.tsv")
    tmp = WORK / f"{speaker}.rvc_lines.tsv"
    wanted = set(ids)
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(rows[0].keys()) + "\n")
        for r in rows:
            if r["speaker"] == speaker and row_key(r) in wanted:
                fh.write("\t".join(r.values()) + "\n")
    cmd = [sys.executable, "-m", "pipeline.rvc_batch", "--speaker", speaker, "--lines", str(tmp)]
    print("run:", " ".join(cmd[2:]), flush=True)
    rc = subprocess.run(cmd, check=False).returncode
    if rc != 0:   # long lines can OOM a big chunk: retry small
        rc = subprocess.run(cmd + ["--chunk-size", "2"], check=False).returncode
    print(f"rvc_batch rc={rc}")
    if rc != 0:
        raise SystemExit(rc)


# ------------------------------------------------------------------ review v2: all 3 candidates go through the pipeline
LABELS = "ABCDEFGHIJKLMNO"   # pipeline v3: A-J variant takes (5 current + 5 swapped text), K-O five original takes (review v2 used A-C)
LEGACY_CANDIDATES = 3                      # review v2 fix rounds keep 3 candidates (A-C)
CAND_ROOT = paths.DATA / "review_candidates"            # <k>/{tts,converted,final}/<speaker>/<rel>.wav
CAND_PREVIEW = paths.DATA / "out" / "preview" / "candidates"   # <k>/<speaker>/<rel>.wav (mastered like the preview pack)
CAND_JSON = paths.STATE / "review" / "candidates.json"


def ranked_candidates(res: dict) -> list[dict]:
    """The round's candidates in the select order (best first), at most 3: A = the installed default."""
    return list(res.get("all", []))[:LEGACY_CANDIDATES]


EXTRA_TAKES = 2   # owner 2026-11-30: v1-final clips keep their take as A and get two new ones (B, C)


def run_candidate_pipeline(speaker: str, k: int, sources: dict[str, Path], lines: dict[str, dict]) -> None:
    """Candidate slot ``k`` (A=0, B=1, C=2): TTS takes -> RVC -> voice isolator -> preview mastering in its own roots."""
    label = LABELS[k]
    rows = read_rows(paths.STATE / "lines.tsv")
    env_py = {"rvc": paths.THIRDPARTY / "rvc_env" / "bin" / "python", "iso": paths.THIRDPARTY / "isolator_env" / "bin" / "python"}
    root = CAND_ROOT / str(k)
    table = root / f"{speaker}.lines.tsv"
    root.mkdir(parents=True, exist_ok=True)
    with table.open("w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(rows[0].keys()) + "\n")
        for r in rows:
            if r["speaker"] == speaker and row_key(r) in sources:
                fh.write("\t".join(r.values()) + "\n")
    for i, src in sources.items():
        dst = output_path(speaker, lines[i]["path"], root / "tts")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    for cmd in ([str(env_py["rvc"]), "-m", "pipeline.rvc_batch", "--speaker", speaker, "--lines", str(table),
                 "--tts-root", str(root / "tts"), "--out-root", str(root / "converted")],
                [str(env_py["iso"]), "-m", "pipeline.voice_isolator", "--speaker", speaker,
                 "--src-root", str(root / "converted"), "--dst-root", str(root / "final"), "--state-root", str(root / "state")],
                [sys.executable, "-m", "run.preview_master", "--speaker", speaker, "--src", str(root / "final"),
                 "--out", str(CAND_PREVIEW / str(k)), "--no-copy"]):
        print(f"candidates {label}: run", " ".join(cmd[2:5]), flush=True)
        rc = subprocess.run(cmd, check=False).returncode
        if rc != 0 and "pipeline.rvc_batch" in cmd:   # long lines can OOM a big chunk: retry small
            rc = subprocess.run(cmd + ["--chunk-size", "2"], check=False).returncode
        if rc != 0:
            raise SystemExit(f"candidates {label}: {cmd[2]} rc={rc}")


def step_extra(speaker: str) -> None:
    """+2 variants: the current take stays A (the mastered clip the game plays), the two new Drama 3 takes become B and C,
    each through RVC -> isolator -> mastering; the owner may pick B or C on the dashboard (``choose`` installs it)."""
    items = [i for i, _ in planned(speaker).get("extra", [])]
    lines = lines_of(speaker)
    attempts = d3_attempts()[:EXTRA_TAKES]
    todo = {i: [WORK / "cands" / i / f"d3_a{a}.wav" for a in attempts] for i in items if i in lines}
    todo = {i: [p for p in ps if p.is_file()] for i, ps in todo.items()}
    todo = {i: ps for i, ps in todo.items() if ps}
    if not todo:
        print("extra: nothing"); return
    for k in range(1, EXTRA_TAKES + 1):
        ids = {i: ps[k - 1] for i, ps in todo.items() if len(ps) >= k}
        if ids:
            run_candidate_pipeline(speaker, k, ids, lines)
    current = paths.DATA / "out" / "preview" / "src_current"      # symlink: always the newest mastered current take
    data = json.loads(CAND_JSON.read_text(encoding="utf-8")) if CAND_JSON.is_file() else {}
    for i, ps in todo.items():
        rel = relative_clip(lines[i]["path"]) + ".wav"
        takes = [{"label": "A", "file": "current", "hyp": "", "wer": None, "wav": str(current / speaker / rel)}]
        takes += [{"label": LABELS[k], "file": p.name, "hyp": "", "wer": None, "wav": str(CAND_PREVIEW / str(k) / speaker / rel)}
                  for k, p in enumerate(ps, start=1)]
        data[i] = {"speaker": speaker, "round": ROUND, "installed": "A", "takes": takes}
    CAND_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = CAND_JSON.with_suffix(".json.tmp"); tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"); os.replace(tmp, CAND_JSON)
    print(f"extra: {len(todo)} clips now have A (current) + {sum(len(p) for p in todo.values())} new takes -> {CAND_JSON}")


def step_candidates(speaker: str) -> None:
    """Owner rule (2026-11-30): every candidate of a fix round is shown, nobody knows the best take in advance.

    Each of the (up to) 3 Drama 3 candidates runs RVC -> voice isolator -> preview mastering into its own root; the
    dashboard plays A/B/C and the owner picks one (``choose`` installs it).  Needs the GPU (RVC + isolator)."""
    results = json.loads((WORK / f"{speaker}.select.json").read_text(encoding="utf-8")) if (WORK / f"{speaker}.select.json").is_file() else {}
    lines = lines_of(speaker)
    todo = {i: ranked_candidates(r) for i, r in results.items() if i in lines and ranked_candidates(r)}
    if not todo:
        print("candidates: nothing"); return
    for k, label in enumerate(LABELS):
        ids = [i for i, c in todo.items() if len(c) > k]
        if ids:
            run_candidate_pipeline(speaker, k, {i: WORK / "cands" / i / todo[i][k]["file"] for i in ids}, lines)
    # A = the take `select` installed: its isolator output becomes the main final/ clip (the pack is built from final/)
    for i in todo:
        rel = relative_clip(lines[i]["path"]) + ".wav"
        src = CAND_ROOT / "0" / "final" / speaker / rel
        if src.is_file():
            dst = paths.FINAL / speaker / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".cand.tmp"); shutil.copy2(src, tmp); os.replace(tmp, dst)
    data = json.loads(CAND_JSON.read_text(encoding="utf-8")) if CAND_JSON.is_file() else {}
    for i, cands in todo.items():
        rel = relative_clip(lines[i]["path"]) + ".wav"
        data[i] = {"speaker": speaker, "round": ROUND, "installed": "A",
                   "takes": [{"label": LABELS[k], "file": c["file"], "hyp": c.get("hyp", ""), "wer": c.get("wer"),
                              "wav": str(CAND_PREVIEW / str(k) / speaker / rel)} for k, c in enumerate(cands)]}
    CAND_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = CAND_JSON.with_suffix(".json.tmp"); tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"); os.replace(tmp, CAND_JSON)
    print(f"candidates: {len(todo)} clips with {sum(len(c) for c in todo.values())} takes -> {CAND_JSON}")


def chosen_label(tags) -> str | None:
    """The owner's pick from the verdict tags (``változat:B``)."""
    tags = json.loads(tags) if isinstance(tags, str) else (tags or [])
    for tag in tags:
        if isinstance(tag, str) and tag.startswith("változat:") and tag[-1:] in LABELS:
            return tag[-1]
    return None


def step_choose(speaker: str) -> None:
    """Install the take the owner picked (accept + tag ``változat:X``): its TTS take and its RVC conversion."""
    if not CAND_JSON.is_file():
        print("choose: no candidates"); return
    data = json.loads(CAND_JSON.read_text(encoding="utf-8"))
    con = connect()
    picks = {i: chosen_label(t) for i, t in con.execute("SELECT clip_id, tags FROM verdicts WHERE speaker=? AND verdict='accept'", (speaker,))}
    con.close()
    lines, n = lines_of(speaker), 0
    for clip_id, label in picks.items():
        item = data.get(clip_id)
        if not label or not item or item.get("installed") == label or clip_id not in lines:
            continue
        k = LABELS.index(label)
        path = lines[clip_id]["path"]; rel = relative_clip(path) + ".wav"
        for src, dst in ((output_path(speaker, path, CAND_ROOT / str(k) / "tts"), output_path(speaker, path)),
                         (CAND_ROOT / str(k) / "converted" / speaker / rel, paths.CONVERTED / speaker / rel),
                         (CAND_ROOT / str(k) / "final" / speaker / rel, paths.FINAL / speaker / rel)):
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                tmp = dst.with_name(dst.name + ".choose.tmp"); shutil.copy2(src, tmp); os.replace(tmp, dst)
        item["installed"] = label; n += 1
    tmp = CAND_JSON.with_suffix(".json.tmp"); tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"); os.replace(tmp, CAND_JSON)
    print(f"choose: {n} clips switched to the owner's pick")


def step_record(speaker: str) -> None:
    sel_path = WORK / f"{speaker}.select.json"
    sel = json.loads(sel_path.read_text(encoding="utf-8")) if sel_path.is_file() else {}
    lines = lines_of(speaker)
    con = connect()
    n = 0
    for clip_id, res in sel.items():
        if res.get("skip"):
            continue
        b, row = res["best"], lines.get(clip_id, {})
        rel = relative_clip(row["path"]) if row else ""
        low_rvc = None
        conv = paths.CONVERTED / speaker / (rel + ".wav")
        if conv.is_file():
            low_rvc = wav_stats(conv)[1]
        engine = "F5-TTS fallback (anyanyelvi referencia)" if b["file"].startswith("f5") else "Drama 3"
        what = {"drama3": "új Drama 3 take friss seeddel", "drama3_tags": "új Drama 3 take más tagekkel / hangsúllyal", "f5": "F5-TTS fallback"}[res["action"]]
        detail = (f"{what}: {len(res['all'])} jelölt közül a legjobb ({b['file']}), motor: {engine}. Whisper: {b['verdict']} (WER {b['wer']:.2f}); "
                  f"alsó-sáv arány {b['low']:.3f}" + (f", az RVC után {low_rvc:.3f}" if low_rvc is not None else "") +
                  f"; hossz {b['seconds']:.2f} s (eredeti ×{b['ratio']:.2f}). A régi, elutasított take: _takes/review/. Az RVC újrakonvertálva.")
        if ROUND > 1:
            detail = f"{ROUND}. javítási kör. " + detail
        note = text_overrides(speaker).get(clip_id, {}).get("note")
        if note:
            detail = f"{note} " + detail
        write_fix(con, clip_id, speaker, res["action"], res["comment"], detail)
        n += 1
    con.commit(); con.close()
    print(f"recorded {n} fixes")


def deliverable_files(speaker: str, row: dict, kept: bool) -> dict[str, Path]:
    """The files that make up the clip as delivered: the English original (kept), or the Hungarian take and its RVC conversion."""
    rel = relative_clip(row["path"])
    if kept:
        return {"original": paths.INPUT / row["path"]}
    files = {"tts": output_path(speaker, row["path"]), "rvc": paths.CONVERTED / speaker / (rel + ".wav")}
    return {k: v for k, v in files.items() if v.is_file()}


def sha256_of(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def step_finalize(speaker: str) -> None:
    """Finalize the accepted clips and the applied keep-original fixes: locked in the dashboard, content hashes recorded.

    Run by the LLM after a review wave, on the owner's report - the owner cannot finalize from the dashboard."""
    con = connect()
    lines = lines_of(speaker)
    done = {r[0] for r in con.execute("SELECT clip_id FROM finals")}
    todo: list[tuple[str, str]] = [(i, "accepted") for (i,) in con.execute(
        "SELECT clip_id FROM verdicts WHERE speaker=? AND verdict='accept'", (speaker,))]
    todo += [(i, "keep_original") for (i,) in con.execute(
        """SELECT f.clip_id FROM fixes f LEFT JOIN verdicts v ON v.clip_id=f.clip_id
           WHERE f.speaker=? AND f.action='keep_original' AND f.status='applied' AND (v.updated_at IS NULL OR v.updated_at<=f.applied_at)""", (speaker,))]
    n = 0
    for clip_id, source in todo:
        if clip_id in done or clip_id not in lines:
            continue
        kept = source == "keep_original" or lines[clip_id].get("rule") == "copy"   # accepted machine keep-suggestion
        files = {k: sha256_of(p) for k, p in deliverable_files(speaker, lines[clip_id], kept).items()}
        source = "keep_original" if kept else source
        con.execute("INSERT INTO finals(clip_id, speaker, finalized_at, source, files) VALUES(?,?,?,?,?)",
                    (clip_id, speaker, now(), source, json.dumps(files)))
        done.add(clip_id); n += 1
    con.commit(); con.close()
    print(f"finalized {n} clips of {speaker}")


def step_unfinalize(speaker: str) -> None:
    """Unlock clips again (explicit owner request only): UNFINALIZE_IDS=ID,ID,..."""
    ids = [i for i in os.environ.get("UNFINALIZE_IDS", "").split(",") if i]
    if not ids:
        raise SystemExit("set UNFINALIZE_IDS=ID1,ID2 (only on the owner's explicit request)")
    con = connect()
    con.executemany("DELETE FROM finals WHERE clip_id=? AND speaker=?", [(i, speaker) for i in ids])
    con.commit(); con.close()
    print(f"unfinalized {len(ids)} clips")


def step_finals_check(speaker: str) -> None:
    """Verify that the delivered files of every finalized clip are still byte-identical to what was finalized."""
    con = connect()
    lines = lines_of(speaker)
    bad = 0
    for clip_id, source, files in con.execute("SELECT clip_id, source, files FROM finals WHERE speaker=?", (speaker,)).fetchall():
        row = lines.get(clip_id)
        if row is None:
            continue
        now_files = deliverable_files(speaker, row, source == "keep_original")
        for name, digest in json.loads(files).items():
            if name not in now_files or sha256_of(now_files[name]) != digest:
                print(f"CHANGED {clip_id} {name}"); bad += 1
    con.close()
    print(f"finals check {speaker}: {bad} changed files")
    if bad:
        raise SystemExit(1)


STEPS = {"retext": step_retext, "finalize": step_finalize, "unfinalize": step_unfinalize, "finals-check": step_finals_check, "plan": step_plan, "keep": step_keep, "drama3": step_drama3, "f5": step_f5, "select": step_select, "rvc": step_rvc, "record": step_record,
         "suggest-keep": step_suggest_keep, "revert-keep": step_revert_keep, "reword": step_reword,
         "candidates": step_candidates, "choose": step_choose, "extra": step_extra}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=sorted(STEPS))
    parser.add_argument("--speaker", required=True)
    parser.add_argument("--round", type=int, default=int(os.environ.get("APPLY_ROUND", "1")), help="review round (candidate attempts / seeds / files differ per round)")
    parser.add_argument("--apply", action="store_true", help="suggest-keep: write the suggestions (default: dry run)")
    args = parser.parse_args(argv)
    global ROUND
    ROUND = args.round
    if args.step == "suggest-keep":
        step_suggest_keep(args.speaker, apply=args.apply)
    else:
        STEPS[args.step](args.speaker)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
