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
mangled, and nobody notices until listening.

**Chunking is off by default.**  The engine documents a long-form path with
tag-aware chunking, so the default is one request per line and the engine's own
splitter.  Our splitter exists because a measured problem needs a deterministic
answer, not because we distrust the documented one: it is opt-in through
`chunk_chars`, it splits at sentence boundaries, and it never cuts a scoped tag
in half.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

#: The model spec says speaker tags 0..15 select voices.
MAX_REFERENCES = 16

#: A sentence ends here.  Hungarian uses the same marks as English, and the
#: ellipsis is included because the corpus uses it inside lines.
_SENTENCE_BREAK = re.compile(r"(?<=[.!?\u2026])\s+")

#: An opening scoped tag.  `<emphasis>` opens, `</emphasis>` closes, and both
#: contain one `<` and one `>`, so counting angle brackets cannot tell them
#: apart — which is exactly the bug this pattern exists to avoid.
_OPEN_TAG = re.compile(r"<(?!/)")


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

    @property
    def prompt(self) -> str:
        """The exact string the engine reads for this line."""
        head = [part for part in (self.style.strip(), self.tags.strip()) if part]
        body = " ".join(head + [self.text.strip()])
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
        body = self.text.strip()
        if len(body) <= self.chunk_chars:
            return (self.prompt,)
        head = [part for part in (self.style.strip(), self.tags.strip()) if part]
        prefix = "".join(part + " " for part in head)
        hint = f" {self._language_hint}" if self._language_hint else ""
        return tuple(f"{prefix}{span}{hint}"
                     for span in _split(body, self.chunk_chars))

    def problems(self) -> list[str]:
        """Every way this request is wrong, as a list.  Empty means usable."""
        problems: list[str] = []

        if not self.line_id.strip():
            problems.append("empty line id")
        if not self.text.strip():
            problems.append("empty text")
        if not self.output_path.endswith(".wav"):
            problems.append(
                f"{self.output_path}: output path must end with .wav")
        if "[" in self.text or "]" in self.text:
            problems.append(
                "square bracket in the Hungarian: brackets are control "
                "syntax, never dialogue")
        if len(_OPEN_TAG.findall(self.text)) != self.text.count("</"):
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
        depth += len(_OPEN_TAG.findall(piece)) - piece.count("</")
        if depth <= 0:
            words.append(" ".join(buffer))
            buffer = []
            depth = 0
    if buffer:
        words.append(" ".join(buffer))
    return words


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
    return {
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
        "text": request.text.strip(),
    }


def to_canonical_json(request: Request) -> str:
    """Byte-stable JSON: sorted keys, real UTF-8, no wall clock."""
    return json.dumps(to_dict(request), ensure_ascii=False, sort_keys=True,
                      indent=1)
