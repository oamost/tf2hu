"""Resolve the English text of every installed TF2 voice line.

Sources, in order of precedence, all joined by exact file identity:

1. ``owner_review`` - owner-confirmed exact-path wording or wordlessness.
2. ``repo``   - path-keyed community transcripts (spelling authority).
3. ``wiki_caption`` - exact installed-path captions from archived public pages,
                      with per-row provenance; not owner listening confirmation.
4. ``phoneme``- the game's own ``game_sounds_vo_phonemes.txt`` PLAINTEXT block.
                Phonetic rather than orthographic, so corroboration and timing
                only, never the spelling authority.
5. ``repo_via_audio_identity`` - a direct repo donor with the same raw game bytes.
6. ``twin``   - a robot/MvM line whose exact name, with only the ``mvm``/``m_``
                markers removed, is another installed line.  The MvM sets are
                re-processed recordings of the same response, so the wording is
                the same; measured identical on 3,390/3,390 lines that also had
                an event to check against.
7. ``event``  - lines with no twin, whose soundscripts name the same response
                for the class, the normal robot and the mighty robot variant.
8. ``asr``    - the last resort for lines no curated source resolves: a
                recogniser transcript of the clip itself, accepted only when the
                recogniser judged the clip to contain words.

Nothing here matches on approximate similarity: a stem test that ignored the
trailing number produced thousands of false matches and was discarded.
"""

from __future__ import annotations

import csv
import glob
import hashlib
import json
import os
import re
from dataclasses import dataclass
from urllib.parse import urlparse

import srctools.vpk
from mapping.roster import SFX, classify

TF_DIR = "/private/SteamLibrary/steamapps/common/Team Fortress 2/tf"
VO_VPK = os.path.join(TF_DIR, "tf2_sound_vo_english_dir.vpk")
MISC_VPK = os.path.join(TF_DIR, "tf2_misc_dir.vpk")
REPO_JSON = "thirdparty/voicesrc"
ASR_TSV = "bin/staging/asr_unresolved.tsv"
VOICE_REVIEWS_TSV = "mapping/voice_reviews.tsv"
AUDIO_ALIASES_TSV = "mapping/audio_aliases.tsv"
PUBLIC_TRANSCRIPTS_TSV = "mapping/public_transcripts.tsv"

VO_PREFIX = "sound/vo/"


@dataclass(frozen=True)
class TextRecord:
    text: str            # raw transcript, annotations included
    source: str          # authority or inherited source tier
    foreign: str = ""    # language the original switches into, already transliterated

    @property
    def is_unresolved(self) -> bool:
        return not self.text.strip()


#: Russian, so that a line the Heavy really speaks in Russian reaches the
#: translator as readable Latin text rather than Cyrillic.  The voice model is
#: trained on vowel-rich Latin-script speech and has no reason to have seen
#: Cyrillic, so the script is a synthesis hazard; the language is not.
_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}

#: The one Japanese phrase in the corpus, in the corpus.  Not a general
#: transliterator: anything else non-Latin is reported, not guessed at.
_KANA = {"こんにちは": "konnichiwa"}


def _latinize(text: str) -> tuple[str, str]:
    """Return ``(latin text, language)``; language is empty when already Latin."""
    language = ""
    if any("\u0400" <= ch <= "\u04ff" for ch in text):
        language = "Russian"
        text = "".join(
            _CYRILLIC.get(ch.lower(), ch).capitalize()
            if ch.isupper() else _CYRILLIC.get(ch, ch)
            for ch in text
        )
    if any("\u3040" <= ch <= "\u30ff" for ch in text):
        language = language or "Japanese"
        for phrase, latin in _KANA.items():
            text = text.replace(phrase, latin)
    return text, language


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

def _clean_transcript(text: str) -> str:
    """Strip community-transcript markup from a spoken line.

    The corpus is wiki-derived, so a few lines carry markup that the game never
    speaks: ``{{botignore|bat}}`` guards a word against being auto-linked, and
    one line carries an editor's note in an HTML comment.  Left in place they
    would be translated as if they were dialogue, so the template is reduced to
    its last parameter (the word that was protected) and the comment is dropped.
    """
    if not text:
        return ""
    text = re.sub(r"\{\{[^{}]*\|([^{}|]*)\}\}", r"\1", text)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return re.sub(r"\s+", " ", text).strip()


def _repo_transcripts() -> dict[str, dict]:
    records: dict[str, dict] = {}

    def walk(node):
        if isinstance(node, dict):
            keys = [k for k in node if isinstance(k, str)
                    and k.lower().startswith(VO_PREFIX)]
            if keys:
                for key in keys:
                    value = node[key] if isinstance(node[key], dict) else {}
                    if isinstance(value.get("transcript"), str):
                        value = dict(value)
                        value["transcript"] = _clean_transcript(value["transcript"])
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

def _marker_twins(rel: str) -> list[str]:
    """Exact-name twins of a robot/MvM line, with only the markers removed.

    Digits, concept and class are preserved exactly, so this can never collapse
    ``taunts16`` onto ``taunts01`` the way a stem test would.

    ``mvm`` also appears wedged in front of the trailing number
    (``engineer_mvm_dominationengineer_mvm01``), which is stripped as a whole so
    that the twin is ``engineer_dominationengineer01`` and not a broken name.

    Validated against the cases the soundscript event already resolved: of the
    3,390 resolved lines that also have a marker-stripped twin, the twin's
    wording is identical in 3,390 and different in 0.
    """
    name = rel.rsplit("/", 1)[-1]
    stems = {name, re.sub(r"_?mvm(_?\d+)(\.[^.]+)$", r"\1\2", name)}
    out: list[str] = []
    for stem in sorted(stems):
        out.extend((
            stem.replace("_mvm_m_", "_"),
            stem.replace("_mvm_", "_"),
            stem.replace("mvm_m_", ""),
            stem.replace("mvm_", ""),
        ))
    return [variant for variant in dict.fromkeys(out)
            if variant and variant != name]


def _asr_transcripts() -> dict[str, str]:
    """Speech-recognition text for lines no curated source resolves.

    Only used as the last resort, because a recogniser on a one-second
    stylised shout produces plausible-looking noise as easily as words.  A row
    is accepted only when the recogniser itself judged it to contain words: an
    empty transcript on a wordless line is evidence of wordlessness, not a
    transcription, and must not be pressed into service as English text.

    The file is produced outside the normal build, so its absence is normal and
    simply means no ASR tier yet.
    """
    path = ASR_TSV
    if not os.path.exists(path):
        return {}
    out: dict[str, str] = {}
    with open(path, encoding="utf-8") as handle:
        header = next(handle, "").rstrip("\n").split("\t")
        try:
            id_at = header.index("id")
            text_at = header.index("transcript")
            hint_at = header.index("verdict_hint")
        except ValueError:
            return {}
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) <= max(id_at, text_at, hint_at):
                continue
            transcript = parts[text_at].strip()
            if parts[hint_at].strip() != "words" or not transcript:
                continue
            out[parts[id_at].strip().lower()] = transcript
    return out


def _voice_reviews() -> dict[str, tuple[str, str]]:
    """Owner-confirmed wording and zero-word identities, never inferred from ASR."""
    reviews: dict[str, tuple[str, str]] = {}
    with open(VOICE_REVIEWS_TSV, encoding="utf-8", newline="") as handle:
        rows = csv.reader(handle, delimiter="\t")
        if next(rows, None) != ["id", "verdict", "transcript", "evidence"]:
            raise ValueError("invalid voice review header")
        for line, fields in enumerate(rows, 2):
            if (len(fields) != 4 or not fields[0].strip()
                    or fields[0] != fields[0].strip().lower()
                    or fields[1] not in ("carry", "translate")
                    or fields[2] != fields[2].strip()
                    or (fields[1] == "carry" and fields[2])
                    or (fields[1] == "translate" and not fields[2])
                    or not fields[3].strip()
                    or fields[0] in reviews):
                raise ValueError(f"invalid or duplicate voice review at line {line}")
            reviews[fields[0]] = (fields[1], fields[2])
    return reviews


def _public_transcripts() -> dict[str, str]:
    """Audited archived captions, keyed only to installed voice-file identities.

    URLs are inert provenance: resolution never downloads or matches media names.
    An absent or malformed table is a data error, not permission to guess.
    """
    captions: dict[str, str] = {}
    installed = {path.lower() for path in inventory()}
    with open(PUBLIC_TRANSCRIPTS_TSV, encoding="utf-8", newline="") as handle:
        rows = csv.reader(handle, delimiter="\t")
        if next(rows, None) != ["id", "transcript", "source_url", "media_url", "evidence"]:
            raise ValueError("invalid public transcript header")
        for line, fields in enumerate(rows, 2):
            if len(fields) != 5:
                raise ValueError(f"invalid public transcript at line {line}")
            target, transcript, source_url, media_url, evidence = fields
            safe_path = (bool(re.fullmatch(r"[a-z0-9_/-]+\.(?:mp3|wav)", target))
                         and all(part not in ("", ".", "..") for part in target.split("/")))
            def valid_url(url: str) -> bool:
                parsed = urlparse(url)
                return (url == url.strip() and parsed.scheme == "https"
                        and bool(parsed.netloc) and not any(ch.isspace() for ch in url))
            if (not safe_path or target not in installed or target in captions
                    or not transcript.strip() or transcript != transcript.strip()
                    or not valid_url(source_url) or not valid_url(media_url)
                    or not evidence.strip()):
                raise ValueError(f"invalid or duplicate public transcript at line {line}")
            captions[target] = transcript
    return captions


def _audio_aliases() -> dict[str, tuple[str, str]]:
    """Measured raw-file identities; neither ASR nor name resemblance is evidence."""
    aliases: dict[str, tuple[str, str]] = {}
    with open(AUDIO_ALIASES_TSV, encoding="utf-8", newline="") as handle:
        rows = csv.reader(handle, delimiter="\t")
        if next(rows, None) != ["target", "donor", "sha256", "evidence"]:
            raise ValueError("invalid audio alias header")
        for line, fields in enumerate(rows, 2):
            if len(fields) != 4:
                raise ValueError(f"invalid audio alias at line {line}")
            target, donor, digest, evidence = fields
            safe = lambda path: (bool(re.fullmatch(r"[a-z0-9_/-]+\.(?:mp3|wav)", path))
                                 and all(part not in ("", ".", "..") for part in path.split("/")))
            if (not safe(target) or not safe(donor) or target == donor
                    or target in aliases or not re.fullmatch(r"[0-9a-f]{64}", digest)
                    or not evidence.strip() or classify(target) != classify(donor)
                    or classify(target) in ("unknown", SFX)):
                raise ValueError(f"invalid audio alias at line {line}")
            aliases[target] = (donor, digest)
    if any(donor in aliases for donor, _ in aliases.values()):
        raise ValueError("audio alias donor must not be another alias target")
    return aliases


def _audio_bytes(path: str) -> bytes:
    """Read pristine compressed bytes, not decoded sound or a generated output."""
    with srctools.vpk.VPK(VO_VPK) as vpk:
        return bytes(vpk[VO_PREFIX + path].read())


def load() -> dict[str, TextRecord]:
    """Return ``path -> TextRecord`` for the whole installed corpus."""
    repo = _repo_transcripts()
    phoneme = _phoneme_text()
    events = _voice_events()
    asr = _asr_transcripts()
    reviews = _voice_reviews()
    public = _public_transcripts()
    aliases = _audio_aliases()

    file_to_events: dict[str, list[str]] = {}
    for event, waves in events.items():
        for wave in waves:
            file_to_events.setdefault(_rel(wave), []).append(event)

    #: Phoneme entries are keyed with their original extension, and for 50 lines
    #: the shipped file was converted (mp3 <-> wav) without the key following.
    #: The stem is still an exact identity, and no stem carries two different
    #: texts, so a stem fallback cannot mix up two lines the way approximate
    #: name matching did.
    phoneme_stem: dict[str, str] = {}
    for key in phoneme:
        stem = key.rsplit(".", 1)[0]
        if stem in phoneme_stem and phoneme_stem[stem] != phoneme[key]:
            phoneme_stem[stem] = ""
        else:
            phoneme_stem[stem] = key
    phoneme_stem = {stem: key for stem, key in phoneme_stem.items() if key}

    def phoneme_text(rel: str) -> str:
        if rel in phoneme:
            return phoneme[rel]
        key = phoneme_stem.get(rel.rsplit(".", 1)[0])
        return phoneme[key] if key else ""

    def lookup(rel: str, *, allow_public: bool = True) -> tuple[str, str, str]:
        """Return (text, authority, foreign language) for one file."""
        record = repo.get(rel) or {}
        text = (record.get("transcript") or "").strip()
        kind = "repo"
        if not text and allow_public and rel in public:
            text, kind = public[rel], "wiki_caption"
        if not text:
            text, kind = phoneme_text(rel), "phoneme"
        if not text:
            return "", "", ""
        text, language = _latinize(text)
        return text, kind, language

    paths = inventory()
    installed = {path.lower() for path in paths}
    for target, (donor, digest) in aliases.items():
        if target not in installed or donor not in installed:
            raise ValueError(f"audio alias references absent installed file: {target} -> {donor}")
        donor_text = (repo.get(donor) or {}).get("transcript") or ""
        if not donor_text.strip():
            raise ValueError(f"audio alias donor has no direct repo transcript: {donor}")
        if any(hashlib.sha256(_audio_bytes(path)).hexdigest() != digest
               for path in (target, donor)):
            raise ValueError(f"audio alias bytes changed: {target} -> {donor}")
    resolved: dict[str, tuple[str, str, str]] = {}
    taunt_index: dict[str, list[str]] = {}
    for path in paths:
        rel = path.lower()
        text, kind, language = lookup(rel)
        if text:
            resolved[rel] = (text, kind, language)
        if rel.startswith("taunts/"):
            taunt_index.setdefault(rel.rsplit("/", 1)[-1], []).append(rel)

    # A hash-verified alias is eligible as a twin donor, but its own donor is
    # always a direct repo transcript (enforced by _audio_aliases/load above).
    # Thus inheritance stays one hop and cannot promote ASR or another alias.
    for target, (donor, _) in aliases.items():
        text, language = _latinize(repo[donor]["transcript"].strip())
        resolved.setdefault(target, (text, "repo_via_audio_identity", language))

    def twins(rel: str) -> list[str]:
        """Marker-stripped twins that carry text, with repo authority preferred."""
        out: list[str] = []
        for name in _marker_twins(rel):
            for candidate in [name, *taunt_index.get(name, [])]:
                if candidate in resolved and resolved[candidate][1] != "wiki_caption":
                    out.append(candidate)
        return list(dict.fromkeys(out))

    result: dict[str, TextRecord] = {}
    for path in paths:
        rel = path.lower()
        if path in reviews:
            verdict, transcript = reviews[path]
            result[path] = TextRecord(
                transcript if verdict == "translate" else "(wordless)", "owner_review")
            continue
        if rel in resolved:
            text, kind, language = resolved[rel]
            result[path] = TextRecord(text, kind, language)
            continue

        if rel in aliases:
            donor, _ = aliases[rel]
            text, language = _latinize(repo[donor]["transcript"].strip())
            result[path] = TextRecord(text, "repo_via_audio_identity", language)
            continue

        # Robot/MvM twin of this exact response. It outranks the
        # soundscript event, because an event can point at several lines while
        # the name identifies one response slot.
        twin_texts = {resolved[t][0]: resolved[t][1:]
                      for t in twins(rel)}
        if len(twin_texts) == 1:
            text, (kind, language) = next(iter(twin_texts.items()))
            result[path] = TextRecord(text, f"{kind}_via_twin", language)
            continue
        if twin_texts:
            # Twins disagree: the naming is not trustworthy for this line.
            result[path] = (TextRecord(asr[rel], "asr") if rel in asr
                            else TextRecord("", "ambiguous"))
            continue

        # Shared soundscript event identity.
        candidates: dict[str, tuple[str, str]] = {}
        matched = False
        for event in file_to_events.get(rel, []):
            base = _base_event(event)
            if base not in events:
                continue
            matched = True
            for wave in events[base]:
                text, kind, language = lookup(_rel(wave), allow_public=False)
                if text:
                    # A repo candidate outranks a phonetic one for the same
                    # line, so the spelling authority survives the join.
                    if text not in candidates or kind == "repo":
                        candidates[text] = (kind, language)
        if matched and len(candidates) == 1:
            text, (kind, language) = next(iter(candidates.items()))
            result[path] = TextRecord(text, f"{kind}_via_event", language)
            continue
        if candidates:
            # The event points at several different lines and no twin settles
            # it: this needs a human or ASR.
            result[path] = (TextRecord(asr[rel], "asr") if rel in asr
                            else TextRecord("", "ambiguous"))
            continue

        # Recognition of the clip itself. Last resort and labelled as
        # such, because an ASR transcript is evidence of wording, not authority
        # on spelling: the package tells the translator to check it by ear.
        if rel in asr:
            result[path] = TextRecord(asr[rel], "asr")
            continue

        # Unresolved: needs ASR.  Never silently guessed.
        result[path] = TextRecord("", "unresolved")
    return result
