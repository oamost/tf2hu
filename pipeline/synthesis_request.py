"""What to synthesise, stated once, with no engine in it.

The feasibility spike decides *how* the engine is driven: which precision fits,
how many expert banks live on the CPU, how many references to give it, how long
a chunk may be.  This module decides *what* a line is, and it has to be right
before any of those numbers exist, because the answer must not change when a
measurement changes.

Three things are deliberately fixed here:

**The prompt order.**  Style prefix, then the line's own performance tags, then
the Hungarian, then the language hint.  The prefix goes first because it scopes
the whole line; the hint goes last because that is the documented form.  This
is the same order the accent layer composes, and a test in `qa/` pins the two
together so they cannot drift apart and make the accent A/B measure something
other than what ships.

**Square brackets are control syntax, never dialogue.**  `drama3_tags` already
states this as a rule for authors; here it becomes a refusal, because a line
that reaches the engine with a stray bracket is either read aloud or silently
mangled, and nobody notices until listening.  Authored tts_text inlines
performance tags into the text, so a bracket token is accepted only when it is
a documented tag; the engine's ``<|speaker:N|>`` slot markers are the same
kind of documented control syntax and are carved out of the scoped-tag
balance check.

**Chunking is off by default.**  The engine documents a long-form path with
tag-aware chunking, so the default is one request per line and the engine's own
splitter.  Our splitter exists because a measured problem needs a deterministic
answer, not because we distrust the documented one: it is opt-in through
`chunk_chars`, it splits at sentence boundaries, and it never cuts a scoped tag
in half.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass

from pipeline import drama3_tags

#: The model spec says speaker tags 0..15 select voices.
MAX_REFERENCES = 16

#: A sentence ends here.  Hungarian uses the same marks as English, and the
#: ellipsis is included because the corpus uses it inside lines.
_SENTENCE_BREAK = re.compile(r"(?<=[.!?\u2026])\s+")

#: An opening scoped tag.  `<emphasis>` opens, `</emphasis>` closes, and both
#: contain one `<` and one `>`, so counting angle brackets cannot tell them
#: apart — which is exactly the bug this pattern exists to avoid.
_OPEN_TAG = re.compile(r"<(?!/)")
#: The engine's multi-speaker slot marker (``<|speaker:0|>`` through
#: ``<|speaker:15|>``).  Documented control syntax that does not open a
#: scoped span, so it is carved out of the balance check.
_SPEAKER_SLOT = re.compile(r"<\|speaker:(\d+)\|>")
_BRACKET_TOKEN = re.compile(r"\[[^\]]*\]")

#: Every tag the model documents, compared as a whole token.  Authored
#: tts_text inlines these into the text; anything else in brackets is
#: dialogue and stays forbidden.
_DOCUMENTED_TAGS = frozenset(
    {tag.lower() for tag, _, _ in drama3_tags.VOCABULARY}
    | {tag.lower() for tag, _ in drama3_tags.EVENTS})


@dataclass(frozen=True)
class Reference:
    """One reference clip and the words spoken in it.

    The transcript is not optional.  A reference without one forces the engine
    to guess what it heard, and the clone drifts towards the guess.
    """

    audio_path: str
    text: str


@dataclass(frozen=True)
class Sampling:
    """Sampling settings, defaulted to the values the model spec documents.

    `seed` and `max_tokens` are `None` rather than filled in, because an
    invented default is a decision nobody made: an unset seed means the engine
    picks one, and an unset token budget means the engine's own.  Production
    must set a seed so a take can be reproduced.
    """

    temperature: float = 1.0
    top_p: float = 0.9
    top_k: int = 30
    seed: int | None = None
    max_tokens: int | None = None


@dataclass(frozen=True)
class PerformanceCue:
    """Text-hash-bound direction at a Unicode codepoint offset or [start,end).

    The source text stays lexical and unchanged. Engine bindings decide which
    point/scoped tag names they support; this layer validates identity/geometry.
    """

    cue_id: str
    kind: str
    tag: str
    start: int
    text_sha256: str
    end: int | None = None


def _cue_problems(text: str, cues: tuple[PerformanceCue, ...]) -> list[str]:
    problems = []
    if cues and any(char in text for char in "<>[]"):
        problems.append("structured cues cannot mix with inline control markup")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    ids, points, spans = set(), set(), []
    for cue in cues:
        if not isinstance(cue, PerformanceCue):
            problems.append("cue must be PerformanceCue metadata")
            continue
        if not isinstance(cue.cue_id, str) or not cue.cue_id.strip() or cue.cue_id in ids:
            problems.append("empty or duplicate cue id")
        else:
            ids.add(cue.cue_id)
        if cue.text_sha256 != digest:
            problems.append(f"cue {cue.cue_id}: stale text SHA-256")
        if not isinstance(cue.tag, str) or not re.fullmatch(r"[a-z]+(?: [a-z]+)*", cue.tag):
            problems.append(f"cue {cue.cue_id}: malformed tag name")
        if type(cue.start) is not int or not 0 <= cue.start <= len(text):
            problems.append(f"cue {cue.cue_id}: invalid start offset")
            continue
        if cue.kind == "point":
            if cue.end is not None:
                problems.append(f"cue {cue.cue_id}: point cannot have end offset")
            if cue.start in points:
                problems.append("ambiguous point cues at the same offset")
            points.add(cue.start)
        elif cue.kind == "span":
            if type(cue.end) is not int or not cue.start < cue.end <= len(text):
                problems.append(f"cue {cue.cue_id}: invalid end offset")
                continue
            if not text[cue.start:cue.end].strip():
                problems.append(f"cue {cue.cue_id}: empty spoken span")
            spans.append((cue.start, cue.end))
        else:
            problems.append(f"cue {cue.cue_id}: unsupported cue kind")
    ordered = sorted(spans)
    if any(start < previous_end for (_, previous_end), (start, _) in zip(ordered, ordered[1:])):
        problems.append("overlapping scoped cues are unsupported")
    return problems


def _render_cues(text: str, cues: tuple[PerformanceCue, ...]) -> str:
    problems = _cue_problems(text, cues)
    if problems:
        raise ValueError("; ".join(problems))
    boundaries: dict[int, list[tuple[int, str]]] = {}
    for cue in cues:
        if cue.kind == "point":
            boundaries.setdefault(cue.start, []).append((0, f"[{cue.tag}]"))
        else:
            boundaries.setdefault(cue.start, []).append((1, f"<{cue.tag}>"))
            boundaries.setdefault(cue.end, []).append((-1, f"</{cue.tag}>"))
    output = []
    for index in range(len(text) + 1):
        output.extend(token for _, token in sorted(boundaries.get(index, ())))
        if index < len(text):
            output.append(text[index])
    return "".join(output)


@dataclass(frozen=True)
class Request:
    """One line of dialogue, ready to become one or more engine requests."""

    line_id: str
    text: str
    output_path: str
    style: str = ""
    tags: str = ""
    language: str = ""
    references: tuple[Reference, ...] = ()
    sampling: Sampling = Sampling()
    speaker_tag: int = 0
    chunk_chars: int = 0
    cues: tuple[PerformanceCue, ...] = ()

    @property
    def prompt(self) -> str:
        """The exact string the engine reads for this line."""
        head = [part for part in (self.style.strip(), self.tags.strip()) if part]
        text = _render_cues(self.text, self.cues) if self.cues else self.text
        body = " ".join(head + [text.strip()])
        hint = self._language_hint
        return f"{body} {hint}" if hint else body

    @property
    def _language_hint(self) -> str:
        language = self.language.strip()
        return f"[language: {language}]" if language else ""

    def chunks(self) -> tuple[str, ...]:
        """The prompts to synthesise, in order.

        `chunk_chars` is the budget for the *spoken text* only; the style
        prefix and the language hint are direction overhead and are repeated on
        every chunk so that no chunk loses the accent or the language.
        """
        if self.chunk_chars <= 0:
            return (self.prompt,)
        body = (_render_cues(self.text, self.cues) if self.cues else self.text).strip()
        if len(body) <= self.chunk_chars:
            return (self.prompt,)
        head = [part for part in (self.style.strip(), self.tags.strip()) if part]
        prefix = "".join(part + " " for part in head)
        hint = f" {self._language_hint}" if self._language_hint else ""
        spans = _split_cued(body, self.chunk_chars) if self.cues else _split(body, self.chunk_chars)
        return tuple(f"{prefix}{span}{hint}" for span in spans)

    def problems(self) -> list[str]:
        """Every way this request is wrong, as a list.  Empty means usable."""
        problems: list[str] = _cue_problems(self.text, self.cues) if self.cues else []

        if not self.line_id.strip():
            problems.append("empty line id")
        if not self.text.strip():
            problems.append("empty text")
        if not self.output_path.endswith(".wav"):
            problems.append(
                f"{self.output_path}: output path must end with .wav")
        if self.text.count("[") != self.text.count("]"):
            problems.append("unbalanced bracket in the text")
        for token in _BRACKET_TOKEN.findall(self.text):
            if token.lower() not in _DOCUMENTED_TAGS:
                problems.append(
                    f"undocumented bracket in the text: {token} "
                    "(brackets are control syntax, never dialogue)")
        for number in _SPEAKER_SLOT.findall(self.text):
            slot = int(number)
            if not 0 <= slot < MAX_REFERENCES:
                problems.append(f"speaker slot {slot} outside 0..15")
        text_without_slots = _SPEAKER_SLOT.sub("", self.text)
        if len(_OPEN_TAG.findall(text_without_slots)) != \
                text_without_slots.count("</"):
            problems.append("unclosed scoped tag in the Hungarian")
        if self.style.strip() and not _bracketed(self.style):
            problems.append("style must be bracketed")
        if self.tags.strip() and not _bracketed(self.tags):
            problems.append("tags must be bracketed")
        if not 0 <= self.speaker_tag < MAX_REFERENCES:
            problems.append(
                f"speaker tag {self.speaker_tag} outside 0..15")
        if len(self.references) > MAX_REFERENCES:
            problems.append(
                f"more than {MAX_REFERENCES} references "
                f"({len(self.references)} given)")
        for index, reference in enumerate(self.references):
            if not reference.audio_path.strip():
                problems.append(f"reference {index}: missing reference audio")
            if not reference.text.strip():
                problems.append(f"reference {index}: missing reference transcript")
        if self.chunk_chars < 0:
            problems.append("chunk_chars must not be negative")

        sampling = self.sampling
        if sampling.temperature < 0:
            problems.append("temperature must not be negative")
        if not 0 <= sampling.top_p <= 1:
            problems.append("top_p must be within 0..1")
        if sampling.top_k < 1:
            problems.append("top_k must be at least 1")
        if sampling.max_tokens is not None and sampling.max_tokens < 1:
            problems.append("max_tokens must be at least 1")
        if sampling.seed is not None and sampling.seed < 0:
            problems.append("seed must not be negative")

        return problems


def _bracketed(value: str) -> bool:
    text = value.strip()
    return text.startswith("[") and text.endswith("]")


def _atomic_words(text: str) -> list[str]:
    """Words, with a scoped tag kept whole even though it contains spaces."""
    words: list[str] = []
    buffer: list[str] = []
    depth = 0
    for piece in text.split():
        buffer.append(piece)
        depth += (len(_OPEN_TAG.findall(piece)) - piece.count("</")
                  + piece.count("[") - piece.count("]"))
        if depth <= 0:
            words.append(" ".join(buffer))
            buffer = []
            depth = 0
    if buffer:
        words.append(" ".join(buffer))
    return words


def _split_cued(text: str, limit: int) -> list[str]:
    """Keep every scoped span and multiword point event indivisible.

    A span may exceed the lexical budget rather than losing its scope. Event
    tags count as direction overhead, not spoken characters.
    """
    result, current = [], ""
    for word in _atomic_words(text):
        joined = f"{current} {word}" if current else word
        lexical = re.sub(r"<[^>]*>|\[[^\]]*\]", "", joined)
        if current and len(lexical) > limit:
            result.append(current)
            current = word
        else:
            current = joined
    if current:
        result.append(current)
    return result


def _split(text: str, limit: int) -> list[str]:
    """Split at sentence boundaries, then at spaces, never inside a tag."""
    spans: list[str] = []
    for sentence in _SENTENCE_BREAK.split(text.strip()):
        if len(sentence) <= limit:
            spans.append(sentence)
            continue
        current = ""
        for word in _atomic_words(sentence):
            if not current:
                current = word
            elif len(current) + 1 + len(word) <= limit:
                current = f"{current} {word}"
            else:
                spans.append(current)
                current = word
        if current:
            spans.append(current)
    return spans


def limit_references(references: tuple[Reference, ...],
                     count: int) -> tuple[Reference, ...]:
    """Keep the first `count` references; zero means the whole set.

    The spike sweeps 1, 3 and 5, so the set is ordered once and then cut, never
    re-picked per condition — otherwise the sweep measures the selection and not
    the count.
    """
    return references if count <= 0 else references[:count]


def to_dict(request: Request) -> dict:
    """The canonical, engine-neutral form of one request."""
    sampling = request.sampling
    result = {
        "chunk_chars": request.chunk_chars,
        "language": request.language.strip(),
        "line_id": request.line_id,
        "output_path": request.output_path,
        "prompt": request.prompt,
        "references": [{"audio_path": r.audio_path, "text": r.text}
                       for r in request.references],
        "sampling": {
            "max_tokens": sampling.max_tokens,
            "seed": sampling.seed,
            "temperature": sampling.temperature,
            "top_k": sampling.top_k,
            "top_p": sampling.top_p,
        },
        "speaker_tag": request.speaker_tag,
        "style": request.style.strip(),
        "tags": request.tags.strip(),
        "text": request.text if request.cues else request.text.strip(),
    }
    if request.cues:
        result["cues"] = [asdict(cue) for cue in request.cues]
    return result


def to_canonical_json(request: Request) -> str:
    """Byte-stable JSON: sorted keys, real UTF-8, no wall clock."""
    return json.dumps(to_dict(request), ensure_ascii=False, sort_keys=True,
                      indent=1)
