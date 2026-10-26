"""Translation interfaces with deterministic and callable backend adapters."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Protocol

from pipeline.text_normalizer import normalize_dialogue, validate_normalized_text


@dataclass(frozen=True)
class TranslationItem:
    item_id: str
    source_text: str
    seconds: float = 1.0
    context_note: str = ""
    delivery_note: str = ""


@dataclass(frozen=True)
class TranslationOutput:
    item_id: str
    target_text: str
    tags: str = ""
    backend_name: str = ""
    problems: tuple[str, ...] = ()


class TranslationBackend(Protocol):
    name: str

    def translate_batch(self, items: list[TranslationItem], *,
                        glossary_terms: dict[str, str] | None = None) -> list[TranslationOutput]: ...


class TableLookupBackend:
    def __init__(self, table: dict[str, tuple[str, str] | str], *, name: str = "table"):
        self.name = name
        self.table = table

    def translate_batch(self, items: list[TranslationItem], *,
                        glossary_terms: dict[str, str] | None = None) -> list[TranslationOutput]:
        del glossary_terms
        return [TranslationOutput(item.item_id,
                                  self.table[item.item_id][0] if isinstance(self.table[item.item_id], tuple)
                                  else self.table[item.item_id],
                                  self.table[item.item_id][1] if isinstance(self.table[item.item_id], tuple)
                                  else "", self.name)
                if item.item_id in self.table else TranslationOutput(
                    item.item_id, "", backend_name=self.name,
                    problems=("no table entry for item",)) for item in items]


class CallableTranslationBackend:
    def __init__(self, name: str,
                 translate: Callable[[list[TranslationItem], dict[str, str] | None], list[tuple[str, str]]]):
        self.name = name
        self.translate = translate

    def translate_batch(self, items: list[TranslationItem], *,
                        glossary_terms: dict[str, str] | None = None) -> list[TranslationOutput]:
        values = self.translate(items, glossary_terms)
        if len(values) != len(items):
            raise ValueError("translation backend returned a different number of outputs")
        return [TranslationOutput(item.item_id, target, tags, self.name)
                for item, (target, tags) in zip(items, values)]


def check_glossary_compliance(source_text: str, target_text: str, *,
                              never_translate: tuple[str, ...] = ()) -> list[str]:
    problems = []
    for token in never_translate:
        pattern = re.compile(rf"(?<!\w){re.escape(token)}(?!\w)", re.IGNORECASE)
        if pattern.search(source_text) and not pattern.search(target_text):
            problems.append(f"never-translate token missing from target: {token}")
    return problems


def translate_with_validation(backend: TranslationBackend, items: list[TranslationItem], *,
                              glossary_terms: dict[str, str] | None = None,
                              never_translate: tuple[str, ...] = ()) -> list[TranslationOutput]:
    raw_outputs = backend.translate_batch(items, glossary_terms=glossary_terms)
    by_id = {item.item_id: item for item in items}
    result = []
    for output in raw_outputs:
        item = by_id.get(output.item_id)
        normalized = normalize_dialogue(output.target_text)
        issues = list(output.problems)
        if item is None:
            issues.append("backend returned an unknown item id")
        else:
            issues.extend(check_glossary_compliance(item.source_text, normalized,
                                                    never_translate=never_translate))
        issues.extend(validate_normalized_text(normalized, output.tags))
        result.append(TranslationOutput(output.item_id, normalized, output.tags,
                                        output.backend_name or backend.name,
                                        tuple(dict.fromkeys(issues))))
    received = {output.item_id for output in raw_outputs}
    for item in items:
        if item.item_id not in received:
            result.append(TranslationOutput(item.item_id, "", backend_name=backend.name,
                                            problems=("backend omitted item",)))
    return result
