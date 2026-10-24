"""Resolve the English text of every installed TF2 voice line.

Three sources, in order of authority, all joined by exact file identity:

1. ``repo``   - path-keyed community transcripts (spelling authority).
2. ``phoneme``- the game's own ``game_sounds_vo_phonemes.txt`` PLAINTEXT block.
                Phonetic rather than orthographic, so corroboration and timing
                only, never the spelling authority.
3. ``event``  - MvM robot and giant lines have no transcript anywhere, but the
                game's soundscripts name the same response for the class, the
                normal robot and the mighty robot variant.  The class line's
                text is therefore reachable through the shared event identity.

Nothing here matches on file-name similarity: a stem test that ignored the
trailing number produced thousands of false matches and was discarded.
"""

from __future__ import annotations

import glob
import json
import os
import re
from dataclasses import dataclass

import srctools.vpk

TF_DIR = "/private/SteamLibrary/steamapps/common/Team Fortress 2/tf"
VO_VPK = os.path.join(TF_DIR, "tf2_sound_vo_english_dir.vpk")
MISC_VPK = os.path.join(TF_DIR, "tf2_misc_dir.vpk")
REPO_JSON = "thirdparty/voicesrc"

VO_PREFIX = "sound/vo/"


@dataclass(frozen=True)
class TextRecord:
    text: str            # raw transcript, annotations included
    source: str          # repo | phoneme | event

    @property
    def is_unresolved(self) -> bool:
        return not self.text.strip()


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------

def inventory() -> list[str]:
    """Every installed English voice file, relative to sound/vo/."""
    with srctools.vpk.VPK(VO_VPK) as vpk:
        return [
            re.search(r'"([^"]+)"', str(entry)).group(1)[len(VO_PREFIX):]
            for entry in vpk
        ]


# ---------------------------------------------------------------------------
# Source 1: path-keyed community transcripts
# ---------------------------------------------------------------------------

def _repo_transcripts() -> dict[str, dict]:
    records: dict[str, dict] = {}

    def walk(node):
        if isinstance(node, dict):
            keys = [k for k in node if isinstance(k, str)
                    and k.lower().startswith(VO_PREFIX)]
            if keys:
                for key in keys:
                    value = node[key] if isinstance(node[key], dict) else {}
                    rel = key[len(VO_PREFIX):].lower()
                    records[rel] = value
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for path in sorted(glob.glob(os.path.join(REPO_JSON, "*.json"))):
        if "_index" in path:
            continue
        with open(path, encoding="utf-8") as handle:
            walk(json.load(handle))
    return records


def repo_metadata() -> dict[str, dict]:
    """Raw repository records keyed by corpus-relative path.

    Used for situation evidence (criteria, rules, responses, events, scenes),
    never for text.
    """
    return _repo_transcripts()


# ---------------------------------------------------------------------------
# Source 2: the game's own phoneme file
# ---------------------------------------------------------------------------

def _phoneme_text() -> dict[str, str]:
    with srctools.vpk.VPK(MISC_VPK) as vpk:
        raw = bytes(vpk["scripts/game_sounds_vo_phonemes.txt"].read())
    lines = raw.decode("utf-8", "replace").splitlines()
    out: dict[str, str] = {}
    pattern = re.compile(r'^vo[\\/][^"]+\.(mp3|wav)$', re.I)
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not pattern.match(line):
            index += 1
            continue
        key = line.replace("\\", "/")[len("vo/"):].lower()
        cursor = index + 1
        while cursor < len(lines) and not lines[cursor].strip().startswith("PLAINTEXT"):
            cursor += 1
        body: list[str] = []
        if cursor < len(lines):
            cursor += 2                      # skip 'PLAINTEXT' and '{'
            while cursor < len(lines) and lines[cursor].strip() != "}":
                body.append(lines[cursor].strip())
                cursor += 1
        text = " ".join(part for part in body if part)
        # '[Textless]' means "no phoneme alignment", NOT "no words": 987 of the
        # 1,002 lines carrying it have a real transcript elsewhere.  It is never
        # treated as text here.
        if text and text != "[Textless]":
            out[key] = text
        index = cursor + 1
    return out


# ---------------------------------------------------------------------------
# Source 3: soundscript event identity
# ---------------------------------------------------------------------------

def _parse_kv(text: str):
    tokens = re.findall(r'"[^"]*"|//[^\n]*|[{}]', text)
    position = 0
    total = len(tokens)

    def block():
        nonlocal position
        items = []
        while position < total:
            token = tokens[position]
            if token.startswith("//"):
                position += 1
                continue
            if token == "}":
                position += 1
                return items
            if token == "{":
                position += 1
                items.append(("__anon__", block()))
                continue
            if token.startswith('"'):
                key = token[1:-1]
                position += 1
                value = None
                if position < total and tokens[position] == "{":
                    position += 1
                    value = block()
                elif position < total and tokens[position].startswith('"'):
                    value = tokens[position][1:-1]
                    position += 1
                items.append((key, value))
            else:
                position += 1
        return items

    return block()


def _collect_waves(nodes, out: list[str]) -> None:
    for key, value in nodes:
        if key == "__anon__":
            _collect_waves(value, out)
        elif key == "wave" and isinstance(value, str):
            out.append(value)
        elif isinstance(value, list):
            _collect_waves(value, out)


def _voice_events() -> dict[str, list[str]]:
    with srctools.vpk.VPK(MISC_VPK) as vpk:
        names = [re.search(r'"([^"]+)"', str(e)).group(1) for e in vpk]
        names = [n for n in names
                 if n.startswith("scripts/game_sounds_vo") and "phoneme" not in n]
        events: dict[str, list[str]] = {}
        for name in names:
            tree = _parse_kv(bytes(vpk[name].read()).decode("utf-8", "replace"))
            for key, value in tree:
                if key == "__anon__" or not isinstance(value, list):
                    continue
                waves: list[str] = []
                _collect_waves(value, waves)
                if waves:
                    events.setdefault(key.lower(), []).extend(
                        wave.replace("\\", "/").lower().split("sound/")[-1].lstrip("/")
                        for wave in waves
                    )
    return events


def _rel(wave: str) -> str:
    return wave[len("vo/"):] if wave.startswith("vo/") else wave


def _base_event(event: str) -> str:
    """Collapse a robot variant event onto its class event name."""
    return re.sub(r"^(.*?)\.(m_)?mvm_", r"\1.", event)


# ---------------------------------------------------------------------------
# Public loader
# ---------------------------------------------------------------------------

def _derivative_names(path: str) -> list[str]:
    """Names a robot/MvM line may carry outside the mvm directory.

    Only the ``mvm``/``m_`` markers are removed; digits, concept and class are
    preserved exactly, so this can never collapse ``taunts16`` onto ``taunts01``
    the way a stem test would.
    """
    name = path.rsplit("/", 1)[-1].lower()
    variants = {
        name.replace("_mvm_", "_").replace("mvm_", ""),
        name.replace("_mvm", "").replace("mvm_", ""),
        name.replace("_mvm_", "_").replace("mvm_", "").replace("_m_", "_"),
    }
    out: list[str] = []
    for variant in sorted(variants):
        if not variant:
            continue
        out.append(variant)
        speaker_dir = path.split("/")[2].lower() if path.count("/") >= 2 else ""
        if speaker_dir:
            out.append(f"taunts/{speaker_dir}/{variant}")
        out.append(f"taunts/{variant}")
    return list(dict.fromkeys(out))


def load() -> dict[str, TextRecord]:
    """Return ``path -> TextRecord`` for the whole installed corpus."""
    repo = _repo_transcripts()
    phoneme = _phoneme_text()
    events = _voice_events()

    file_to_events: dict[str, list[str]] = {}
    for event, waves in events.items():
        for wave in waves:
            file_to_events.setdefault(_rel(wave), []).append(event)

    def lookup(rel: str) -> tuple[str, str]:
        """Return (text, authority) where authority is repo or phoneme."""
        record = repo.get(rel) or {}
        text = (record.get("transcript") or "").strip()
        if text:
            return text, "repo"
        return phoneme.get(rel, ""), "phoneme"

    paths = inventory()
    resolved: dict[str, tuple[str, str]] = {}
    for path in paths:
        text, kind = lookup(path.lower())
        if text:
            resolved[path.lower()] = (text, kind)

    result: dict[str, TextRecord] = {}
    for path in paths:
        rel = path.lower()
        direct, authority = lookup(rel)
        if direct:
            result[path] = TextRecord(direct, authority)
            continue

        candidates: dict[str, str] = {}
        matched = False
        for event in file_to_events.get(rel, []):
            base = _base_event(event)
            if base not in events:
                continue
            matched = True
            for wave in events[base]:
                text, kind = lookup(_rel(wave))
                if text:
                    # A repo candidate outranks a phonetic one for the same
                    # line, so the spelling authority survives the join.
                    if text not in candidates or kind == "repo":
                        candidates[text] = kind
        if matched and len(candidates) == 1:
            text, kind = next(iter(candidates.items()))
            result[path] = TextRecord(text, f"{kind}_via_event")
            continue

        if candidates:
            # The event points at several different lines: the wording is not
            # determined by the event alone, so this needs a human or ASR.
            result[path] = TextRecord("", "ambiguous")
            continue

        # Tier 3: exact sanitised name derivative, used only for MvM lines whose
        # soundscript event is not declared (the Engineer robot set has none).
        derived = {
            resolved[name][0]
            for name in _derivative_names(path)
            if name in resolved and resolved[name][0]
        }
        if len(derived) == 1:
            result[path] = TextRecord(derived.pop(), "name_derivative")
        else:
            # Unresolved: needs ASR.  Never silently guessed.
            result[path] = TextRecord("", "unresolved")
    return result
