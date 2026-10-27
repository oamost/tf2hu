"""Build deterministic, leakage-aware RVC training manifests from the TF2 catalogue."""
from __future__ import annotations

import csv
import hashlib
import re
import sys
from collections import defaultdict
from pathlib import Path

from mapping.build_lines import build
from mapping.reference_set import voice_owner_for_path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "mapping" / "train_manifest.tsv"
COLUMNS = ("speaker", "path", "seconds", "group", "role", "reason")
VARIANT_MARKERS = {"norm", "mght", "normal", "robot"}
OWNER_NAMES = {"scout", "soldier", "pyro", "demoman", "heavy", "engineer",
               "medic", "sniper", "spy", "blutarch", "redmond"}
REPEATED_EVENT = re.compile(r"(pain|laugh|death|attack|idle|alert|taunt|cheer|hurt)\d*$")
MERASMUS_GHOST_BOO_PATHS = {f"halloween_boo{number}.mp3" for number in range(1, 8)}


def identity_exclusion_reason(path: str, speaker: str) -> str:
    """Return why a clip cannot teach this speaker's clean identity, or empty."""
    if path.lower().startswith("mvm/"):
        return "robot-processed MvM variant; identity training uses clean voice"
    owner = voice_owner_for_path(path, speaker)
    if owner != speaker:
        return f"voice owned by {owner}"
    return ""


def _text_key(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _event_key(path: str, speaker: str) -> str:
    parts = [p for p in path.lower().split("/") if p not in VARIANT_MARKERS]
    name = parts[-1].rsplit(".", 1)[0]
    tokens = [t for t in re.sub(r"^cm_", "", name).split("_")
              if t and t not in VARIANT_MARKERS and t != "mvm" and t not in OWNER_NAMES]
    if tokens:
        tokens[-1] = REPEATED_EVENT.sub(r"\1", tokens[-1])
    # Directories are not identity: same event under mvm/norm and mvm/mght
    # must meet in the same group. The lexical key separately catches repeats.
    return f"{speaker}/{'_'.join(tokens)}".strip("/")


def generate() -> list[dict]:
    catalogue = build()
    parent = list(range(len(catalogue)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    keys: dict[tuple[str, str], int] = {}
    for i, row in enumerate(catalogue):
        if row["verdict"] != "translate":
            continue
        speaker, path = row["speaker"], row["id"]
        for typ, value in (("text", _text_key(row["english"])),
                           ("event", _event_key(path, speaker))):
            if value:
                key = (typ, f"{speaker}/{value}")
                if key in keys:
                    union(i, keys[key])
                else:
                    keys[key] = i

    members: dict[int, list[str]] = defaultdict(list)
    for i, row in enumerate(catalogue):
        if row["verdict"] == "translate":
            members[find(i)].append(row["id"])
    group_for = {root: hashlib.sha256("\n".join(sorted(paths)).encode()).hexdigest()[:16]
                 for root, paths in members.items()}
    bot_worker_groups = sorted(
        {group_for[find(i)] for i, row in enumerate(catalogue)
         if row["verdict"] == "translate" and row["speaker"] == "bot_worker"},
        key=lambda group: hashlib.sha256(group.encode("utf-8")).digest(),
    )
    bot_worker_holdout_groups = set(bot_worker_groups[:2])

    rows = []
    for i, row in enumerate(catalogue):
        path, speaker, verdict = row["id"], row["speaker"], row["verdict"]
        if verdict == "carry":
            role, reason, group = "excluded", "wordless", ""
        elif verdict != "translate":
            role, reason, group = "excluded", "unresolved_text", ""
        else:
            root = find(i)
            group = group_for[root]
            is_holdout = (
                group in bot_worker_holdout_groups if speaker == "bot_worker"
                else int(hashlib.sha256(group.encode()).hexdigest()[:8], 16) % 10 == 0
            )
            role = "holdout" if is_holdout else "train"
            if speaker == "mann_brothers":
                reason = "shared recording; not a solo owner"
            elif speaker == "bot_worker":
                reason = "sparse voice"
            else:
                reason = "word-bearing source"
            exclusion = identity_exclusion_reason(path, speaker)
            if exclusion:
                role, reason = "excluded", exclusion
        if path in MERASMUS_GHOST_BOO_PATHS:
            role, reason = "excluded", "Halloween.GhostBoo; not Merasmus voice"
        rows.append({"speaker": speaker, "path": path,
                     "seconds": f"{float(row['seconds']):.6f}", "group": group,
                     "role": role, "reason": reason})
    return rows


def write(path: Path = OUT) -> list[dict]:
    rows = generate()
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return rows


def report(rows: list[dict]) -> None:
    print(f"rows: {len(rows)}")
    print(f"groups: {len({r['group'] for r in rows if r['group']})}")
    for speaker in sorted({r["speaker"] for r in rows}):
        print(f"{speaker}: " + ", ".join(
            f"{role}={sum(1 for r in rows if r['speaker']==speaker and r['role']==role)} clips/"
            f"{sum(float(r['seconds']) for r in rows if r['speaker']==speaker and r['role']==role):.3f}s"
            for role in ("train", "holdout", "excluded")))
    print("FEASIBILITY bot_worker: sparse (8 word-bearing clips, ~5.5s); not silently omitted")
    print("FEASIBILITY mann_brothers: 28 shared recordings; not two solo voices")
    print("FEASIBILITY hhh/monoculus: wordless only; excluded from RVC speech training")


def main() -> int:
    rows = write()
    report(rows)
    print(f"written: {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
