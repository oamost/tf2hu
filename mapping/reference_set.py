"""Frozen, deterministic conditioning references and T3.9 spike requests."""

from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from mapping import context
from pipeline.synthesis_request import Reference, Request, Sampling

ROOT = Path(__file__).resolve().parent.parent
PRODUCTION_SPEAKERS = (
    "administrator", "blutarch", "bombinomicon", "bot_worker", "demoman",
    "engineer", "heavy", "mann_brothers", "medic", "merasmus", "pauling",
    "pyro", "redmond", "scout", "sniper", "soldier", "spy", "wheatley",
)
CARRY_ONLY_SPEAKERS = ("hhh", "monoculus")
# Owner-approved identity substitution: Bot Worker's 4.2 s cannot train a model.
VOICE_DONORS = {"bot_worker": "scout"}
# Owner decision 2026-10-30: the shared Mann lines use Drama 3's
# multi-speaker feature. Slot order is fixed: 0 = Redmond, 1 = Blutarch,
# 2 = Zepheniah (appears in MB-0027/MB-0028).
MANN_BROTHERS_SLOTS = (("redmond", 0), ("blutarch", 1), ("zepheniah", 2))
MAX_REFS_PER_SPEAKER = 5
DEFAULT_REF_COUNT = 3
REGISTERS = (
    "laughter_nonverbal", "flat_neutral", "story_whisper", "battlecry_shout",
    "urgent_clipped", "announcement_theatrical", "gloat_triumph",
)
UNTRUSTED_SOURCES = {"asr", "unresolved", "ambiguous", "phoneme", "phoneme_via_twin"}
PURE_NOISE = re.compile(r"^(?:short |evil |hearty |quiet |long |a )*"
                        r"(?:laugh(?:ter|s|ing)?|chuckle|giggle|scream|grunt|groan|burp)"
                        r"(?:\s+(?:\d+|a hearty laugh))?[.! ]*$", re.I)


@dataclass(frozen=True)
class ReferenceClip:
    speaker: str
    clip_id: str
    audio_path: str
    text: str
    seconds: float
    source: str


@dataclass(frozen=True)
class SpikeStimulus:
    speaker: str
    role: str
    clip_id: str
    line_id: str
    seconds: float
    english: str
    hungarian: str
    tags: str
    mode: str
    evidence: str


@lru_cache(maxsize=1)
def _catalogue() -> tuple[dict, ...]:
    from mapping.build_lines import build
    return tuple(build())


@lru_cache(maxsize=1)
def _evaluation_ids() -> frozenset[str]:
    with (ROOT / "mapping" / "listening_samples.tsv").open(
            encoding="utf-8", newline="") as stream:
        return frozenset(row["id"] for row in csv.DictReader(stream, delimiter="\t"))


def _translation_rows(speaker: str) -> dict[str, dict[str, str]]:
    path = ROOT / "translation" / f"{speaker}.tsv"
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as stream:
        return {row["path"]: row for row in csv.DictReader(stream, delimiter="\t")}


def voice_owner_for_path(rel_path: str, default_speaker: str) -> str:
    """Resolve the Bombinomicon's sf12 lines without rewriting frozen line IDs."""
    return "bombinomicon" if "sf12_bcon" in rel_path.lower() else default_speaker


@lru_cache(maxsize=1)
def _source_aliases() -> dict[str, frozenset[str]]:
    """Transitive equivalence groups from the verified raw-byte alias manifest."""
    neighbors: dict[str, set[str]] = {}
    with (ROOT / "mapping" / "audio_aliases.tsv").open(
            encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            left, right = row["target"].lower(), row["donor"].lower()
            neighbors.setdefault(left, set()).add(right)
            neighbors.setdefault(right, set()).add(left)
    groups: dict[str, frozenset[str]] = {}
    for first in neighbors:
        if first in groups:
            continue
        visited = {first}
        pending = [first]
        while pending:
            current = pending.pop()
            for other in neighbors[current] - visited:
                visited.add(other)
                pending.append(other)
        group = frozenset(visited)
        groups.update((member, group) for member in group)
    return groups


def _audio_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _matches_target(candidate_id: str, target_id: str,
                    input_root: str | Path) -> bool:
    """Reject the original recording, verified aliases and equal raw audio bytes.

    Avoid treating equal transcripts as equal recordings: a different spoken
    performance is an independent reference, while identical audio is not.
    Fail closed if the target itself is missing, rather than claiming that a
    filename-only check establishes conditioning independence.
    """
    target_id = target_id.replace("\\", "/")
    candidate_id = candidate_id.replace("\\", "/")
    target_key, candidate_key = target_id.lower(), candidate_id.lower()
    if candidate_key == target_key or candidate_key in _source_aliases().get(target_key, ()):
        return True
    # The game may use mixed-case filenames on a case-sensitive filesystem.
    base = Path(input_root) / "sound" / "vo"
    target = base / target_id
    candidate = base / candidate_id
    if not target.is_file():
        raise FileNotFoundError(f"reference target audio is missing: {target}")
    if not candidate.is_file() or target.stat().st_size != candidate.stat().st_size:
        return False
    return _audio_digest(target) == _audio_digest(candidate)


def _clip_matches_target(clip: ReferenceClip, target_id: str,
                         input_root: str | Path) -> bool:
    return _matches_target(clip.clip_id, target_id, input_root)


def voice_donor_for(speaker: str) -> str | None:
    """Return only an explicit, valid donor; never guess an identity substitute."""
    if speaker not in VOICE_DONORS:
        return None
    donor = VOICE_DONORS[speaker]
    if speaker not in PRODUCTION_SPEAKERS or donor not in PRODUCTION_SPEAKERS or donor == speaker:
        raise ValueError(f"invalid voice donor for {speaker}: {donor}")
    return donor


def classify_delivery_register(delivery: str, tags: str = "",
                               path: str = "") -> tuple[str, str]:
    """Classify performance before source-path hints; delivery overrides tags."""
    path = path.lower()
    variant = ("mvm_giant" if path.startswith("mvm/mght/") else
               "mvm_normal" if path.startswith("mvm/") else
               "compmode" if path.startswith("compmode/") else "base")
    d, t = delivery.lower(), tags.lower()
    if re.search(r"laugh|chuckl|giggl|snort|cachinnat", d + " " + t):
        reg = "laughter_nonverbal"
    elif re.search(r"shout|yell|scream|battlecry|full voice|bellow", d):
        reg = "battlecry_shout"
    elif re.search(r"mutter|whisper|hush|story|narrat|quiet|softly", d):
        reg = "story_whisper"
    elif re.search(r"urgent|clippe|alarm|panick|sharp|fast|hurr|breathless", d):
        reg = "urgent_clipped"
    elif re.search(r"gloat|triumph|victor|winning|gleeful|elated|pleased|"
                   r"mock|taunt|satisfied|vindictive|spiteful|delighted", d):
        reg = "gloat_triumph"
    elif re.search(r"announc|theatr|command|project|menac|dramatic|perform", d):
        reg = "announcement_theatrical"
    elif re.search(r"flat|neutral|grim|matter.of.fact|businesslike|unhurried", d):
        reg = "flat_neutral"
    elif "[shouting]" in t or "[angry]" in t:
        reg = "battlecry_shout"
    elif "[whispering]" in t:
        reg = "story_whisper"
    elif "[panicked" in t:
        reg = "urgent_clipped"
    elif "[mocking]" in t or "[excited]" in t:
        reg = "gloat_triumph"
    elif re.search(r"(?:^|[/_])(?:battlecry|battle_cry|cheers|jeers|attack)", path):
        reg = "battlecry_shout"
    elif re.search(r"(?:^|[/_])(?:laugh|chuckle)", path):
        reg = "laughter_nonverbal"
    elif re.search(r"(?:^|[/_])(?:taunt|domination|killstreak)", path):
        reg = "gloat_triumph"
    elif re.search(r"(?:^|[/_])(?:announcer|admin|alert)", path):
        reg = "announcement_theatrical"
    else:
        reg = "flat_neutral"
    return reg, variant


def select_reference_clips(speaker: str, count: int = MAX_REFS_PER_SPEAKER,
                           *, input_root: str | Path = ROOT / "input",
                           exclude_target: str = ""
                           ) -> tuple[ReferenceClip, ...]:
    if speaker in CARRY_ONLY_SPEAKERS:
        return ()
    if speaker not in PRODUCTION_SPEAKERS:
        raise KeyError(f"unknown speaker: {speaker}")
    if not 1 <= count <= MAX_REFS_PER_SPEAKER:
        raise ValueError(f"count must be between 1 and {MAX_REFS_PER_SPEAKER}")
    eligible = []
    for row in _catalogue():
        clip_id = row["id"]
        if (row["speaker"] != speaker or row["verdict"] != "translate"
                or voice_owner_for_path(clip_id, speaker) != speaker):
            continue
        source = row.get("source", row.get("text_source", ""))
        if source in UNTRUSTED_SOURCES:
            continue
        spoken, _ = context.split_annotation(row["english"])
        spoken = spoken.strip()
        if not spoken or "[" in spoken or "]" in spoken or clip_id in _evaluation_ids():
            continue
        seconds = float(row["seconds"])
        eligible.append((clip_id, spoken, seconds, source))
    if not eligible:
        raise ValueError(f"no eligible reference clips for {speaker}")
    non_mvm = [item for item in eligible
               if "/mvm/" not in f"/{item[0].lower()}/" and "mvm_" not in item[0].lower()]
    if non_mvm:
        eligible = non_mvm
    preferred = sorted((item for item in eligible
                        if 1.8 <= item[2] <= 7.0 and len(item[1].split()) >= 3),
                       key=lambda item: item[0])
    if len(preferred) >= MAX_REFS_PER_SPEAKER:
        from qa.accent_directions import _evenly
        chosen = _evenly(preferred, MAX_REFS_PER_SPEAKER)
    else:
        chosen = list(preferred)
        remaining = sorted((item for item in eligible if item not in chosen),
                           key=lambda item: (abs(item[2] - 3.5), item[0]))
        chosen.extend(remaining[:MAX_REFS_PER_SPEAKER - len(chosen)])
    chosen.sort(key=lambda item: (abs(item[2] - 3.5), item[0]))
    if exclude_target:
        # Preserve the established default pack whenever it is independent.
        # Replacements use unused frozen-pack members first, then the trusted
        # pool in deterministic duration/path order. Never silently reuse the
        # target when a speaker has too few independent references.
        original = chosen[:count]
        kept = [item for item in original
                if not _matches_target(item[0], exclude_target, input_root)]
        if len(kept) != count:
            already = {item[0] for item in kept}
            original_ids = {item[0] for item in chosen}
            alternatives = chosen[count:] + sorted(
                (item for item in eligible if item[0] not in original_ids),
                key=lambda item: (abs(item[2] - 3.5), item[0]))
            for item in alternatives:
                if (item[0] not in already
                        and not _matches_target(item[0], exclude_target, input_root)):
                    kept.append(item)
                    already.add(item[0])
                    if len(kept) == count:
                        break
            if len(kept) != count:
                raise ValueError(
                    f"fewer than {count} independent reference clips for {speaker}"
                    f" excluding {exclude_target}")
        chosen = kept
    return tuple(ReferenceClip(
        speaker=speaker, clip_id=clip_id,
        audio_path=str(Path(input_root) / "sound" / "vo" / clip_id),
        text=text, seconds=seconds, source=source)
        for clip_id, text, seconds, source in chosen[:count])


def select_register_reference_clips(
        speaker: str, *, delivery: str = "", tags: str = "", path: str = "",
        register: str | None = None, count: int = DEFAULT_REF_COUNT,
        input_root: str | Path = ROOT / "input") -> tuple[ReferenceClip, ...]:
    """Pick trusted same-voice clips by variant/register without target leakage."""
    actual_speaker = voice_owner_for_path(path, speaker)
    if actual_speaker in CARRY_ONLY_SPEAKERS:
        return ()
    if actual_speaker not in PRODUCTION_SPEAKERS:
        raise KeyError(f"unknown speaker: {actual_speaker}")
    if not 1 <= count <= MAX_REFS_PER_SPEAKER:
        raise ValueError(f"count must be between 1 and {MAX_REFS_PER_SPEAKER}")
    target_register, variant = classify_delivery_register(delivery, tags, path)
    if register is not None:
        if register not in REGISTERS:
            raise ValueError(f"unknown delivery register: {register}")
        target_register = register
    translations = _translation_rows(actual_speaker)
    pool = []
    fallback_pool = []
    for row in _catalogue():
        clip_id = row["id"]
        if (row["speaker"] != actual_speaker or row["verdict"] != "translate"
                or clip_id == path or clip_id in _evaluation_ids()
                or voice_owner_for_path(clip_id, actual_speaker) != actual_speaker):
            continue
        source = row.get("source", row.get("text_source", ""))
        if source in UNTRUSTED_SOURCES:
            continue
        text, _ = context.split_annotation(row["english"])
        text = text.strip()
        if not text or "[" in text or "]" in text or PURE_NOISE.fullmatch(text):
            continue
        seconds = float(row["seconds"])
        audio_path = Path(input_root) / "sound" / "vo" / clip_id
        if not audio_path.is_file():
            continue
        clip = ReferenceClip(actual_speaker, clip_id, str(audio_path), text, seconds, source)
        fallback_pool.append(clip)
        if 1.5 <= seconds <= 8.0:
            candidate_register, candidate_variant = classify_delivery_register(
                row.get("delivery", ""), translations.get(clip_id, {}).get("tags", ""),
                clip_id)
            pool.append((clip, candidate_register, candidate_variant))

    chosen: list[ReferenceClip] = []
    used = set()
    neutral_energy = {"flat_neutral", "urgent_clipped", "battlecry_shout"}
    tiers = (
        lambda reg, var: var == variant and reg == target_register,
        lambda reg, var: var == variant and reg in neutral_energy,
        lambda reg, var: var == variant,
        lambda reg, var: reg == target_register,
    )
    for tier in tiers:
        for clip, candidate_register, candidate_variant in sorted(
                pool, key=lambda entry: (abs(entry[0].seconds - 3.5), entry[0].clip_id)):
            if (clip.clip_id not in used and tier(candidate_register, candidate_variant)
                    and (not path or not _clip_matches_target(clip, path, input_root))):
                chosen.append(clip)
                used.add(clip.clip_id)
                if len(chosen) == count:
                    return tuple(chosen)

    # A short or sparse register (notably bot_worker) falls back to the
    # established pack, then other trusted independent clips.
    for clip in select_reference_clips(actual_speaker, count=count,
                                       input_root=input_root, exclude_target=path):
        if clip.clip_id not in used:
            chosen.append(clip)
            used.add(clip.clip_id)
            if len(chosen) == count:
                return tuple(chosen)
    for clip in sorted(fallback_pool, key=lambda c: (abs(c.seconds - 3.5), c.clip_id)):
        if clip.clip_id not in used and (not path or not _clip_matches_target(clip, path, input_root)):
            chosen.append(clip)
            used.add(clip.clip_id)
            if len(chosen) == count:
                return tuple(chosen)
    raise ValueError(f"fewer than {count} independent reference clips for {actual_speaker}")


def references_for_line(
        speaker: str, *, delivery: str = "", tags: str = "", path: str = "",
        count: int = DEFAULT_REF_COUNT,
        input_root: str | Path = ROOT / "input") -> tuple[Reference, ...]:
    if speaker == "mann_brothers":
        return _mann_brothers_slot_references(count=count, input_root=input_root)
    return tuple(Reference(audio_path=clip.audio_path, text=clip.text)
                 for clip in select_register_reference_clips(
                     speaker, delivery=delivery, tags=tags, path=path,
                     count=count, input_root=input_root))


def exclude_target_references(
        speaker: str, *, target_path: str, references: tuple[Reference, ...],
        input_root: str | Path = ROOT / "input") -> tuple[Reference, ...]:
    """Protect default production references without changing independent packs."""
    base = Path(input_root) / "sound" / "vo"
    if not target_path:
        raise ValueError("target_path is required for production references")
    for ref in references:
        try:
            clip_id = Path(ref.audio_path).relative_to(base).as_posix()
        except ValueError as exc:
            # Existing callers may pass deliberately unresolved synthetic refs
            # in a fixture. Never silently permit a *real* external source.
            if Path(ref.audio_path).is_file():
                raise ValueError(f"reference outside input sound/vo: {ref.audio_path}") from exc
            continue
        if _matches_target(clip_id, target_path, input_root):
            selected = select_reference_clips(
                speaker, count=len(references), input_root=input_root,
                exclude_target=target_path)
            return tuple(Reference(audio_path=clip.audio_path, text=clip.text)
                         for clip in selected)
    return references


def mann_brothers_text(text: str) -> str:
    """Rewrite the authored <name> markers into the engine's speaker slots."""
    for name, slot in MANN_BROTHERS_SLOTS:
        text = text.replace(f"<{name}>", f"<|speaker:{slot}|>")
    return text


def _mann_brothers_slot_references(
        *, count: int = DEFAULT_REF_COUNT,
        input_root: str | Path = ROOT / "input") -> tuple[Reference, ...]:
    """One reference per speaker slot; prefix-stable like the frozen packs.

    Zepheniah has no speaker of his own: his audio lives in the shared
    mann_brothers pool, which is the only available Zepheniah source.
    """
    pools = {"zepheniah": "mann_brothers"}
    refs = []
    for name, _slot in MANN_BROTHERS_SLOTS[:max(1, count)]:
        clips = select_reference_clips(pools.get(name, name), count=1,
                                       input_root=input_root)
        refs.append(Reference(audio_path=clips[0].audio_path, text=clips[0].text))
    return tuple(refs)


def references_for(speaker: str, count: int = DEFAULT_REF_COUNT,
                   *, input_root: str | Path = ROOT / "input") -> tuple[Reference, ...]:
    if speaker == "mann_brothers":
        return _mann_brothers_slot_references(count=count, input_root=input_root)
    return tuple(Reference(audio_path=clip.audio_path, text=clip.text)
                 for clip in select_reference_clips(speaker, count=count,
                                                    input_root=input_root))


def all_reference_packs(count: int = MAX_REFS_PER_SPEAKER,
                        *, input_root: str | Path = ROOT / "input"
                        ) -> dict[str, tuple[ReferenceClip, ...]]:
    return {speaker: select_reference_clips(speaker, count=count,
                                            input_root=input_root)
            for speaker in PRODUCTION_SPEAKERS}


@lru_cache(maxsize=1)
def _stimuli() -> tuple[SpikeStimulus, ...]:
    with (ROOT / "mapping" / "listening_samples.tsv").open(
            encoding="utf-8", newline="") as stream:
        samples = list(csv.DictReader(stream, delimiter="\t"))
    catalogue = {row["id"]: row for row in _catalogue()}
    result = []
    for sample in samples:
        speaker, clip_id = sample["speaker"], sample["id"]
        translation = _translation_rows(speaker).get(clip_id)
        build_row = catalogue.get(clip_id)
        if translation and build_row:
            english = context.split_annotation(build_row["english"])[0]
            result.append(SpikeStimulus(
                speaker, sample["role"], clip_id, translation["id"],
                float(sample["seconds"]), english, translation["hungarian"],
                translation["tags"], "synthesize", sample["evidence"]))
        else:
            result.append(SpikeStimulus(
                speaker, sample["role"], clip_id, "", float(sample["seconds"]),
                "", "", "", "carry", sample["evidence"]))
    pyro = next(row for row in _translation_rows("pyro").values()
                if row["id"] == "PYRO-0001")
    pyro_build = next(row for row in _catalogue() if row["id"] == pyro["path"])
    result.append(SpikeStimulus(
        "pyro", "mumble_translated", pyro["path"], pyro["id"],
        float(pyro_build["seconds"]),
        context.split_annotation(pyro_build["english"])[0], pyro["hungarian"],
        pyro["tags"], "synthesize", "first translated pyro line in frozen corpus"))
    return tuple(result)


def spike_stimuli() -> list[SpikeStimulus]:
    return list(_stimuli())


def build_spike_requests(*, out_dir: str | Path,
                         input_root: str | Path = ROOT / "input",
                         ref_count: int = DEFAULT_REF_COUNT, seed: int = 42,
                         sensitivity_speakers: tuple[str, ...] = (
                             "scout", "medic", "heavy", "administrator"),
                         variance_speakers: tuple[str, ...] = (
                             "scout", "medic", "heavy", "administrator"),
                         variance_seeds: tuple[int, ...] = (101, 102, 103),
                         include_sensitivity: bool = True,
                         include_variance: bool = True,
                         include_accent_ab: bool = True
                         ) -> tuple[list[Request], list[dict]]:
    from qa.accent_directions import experiment_manifest

    requests: list[Request] = []
    meta_rows: list[dict] = []
    base = Path(out_dir)

    def emit(arm: str, stimulus: SpikeStimulus, output: Path, *,
             refs: tuple[Reference, ...], sampling: Sampling,
             style: str = "", tags: str | None = None) -> None:
        req = Request(line_id=stimulus.line_id, text=stimulus.hungarian,
                      output_path=str(output), style=style,
                      tags=stimulus.tags if tags is None else tags,
                      language="hu", references=refs, sampling=sampling)
        problems = req.problems()
        if problems:
            raise ValueError(f"{arm} {stimulus.line_id}: {'; '.join(problems)}")
        requests.append(req)
        meta_rows.append({
            "arm": arm, "speaker": stimulus.speaker, "line_id": stimulus.line_id,
            "clip_id": stimulus.clip_id, "role": stimulus.role,
            "ref_count": len(refs), "seed": sampling.seed, "style": style,
            "output_path": str(output), "original_seconds": stimulus.seconds,
            "original_audio_path": str(Path(input_root) / "sound" / "vo" / stimulus.clip_id),
            "english": stimulus.english, "hungarian": stimulus.hungarian,
        })

    stimuli = spike_stimuli()
    for stimulus in stimuli:
        if stimulus.mode != "synthesize":
            continue
        emit("t39_listening", stimulus,
             base / "t39" / stimulus.speaker /
             f"{stimulus.line_id}_{stimulus.role}.wav",
             refs=references_for(stimulus.speaker, ref_count, input_root=input_root),
             sampling=Sampling(seed=seed, max_tokens=512))

    def primary(speaker: str) -> SpikeStimulus:
        options = [s for s in stimuli if s.speaker == speaker and s.mode == "synthesize"]
        if not options:
            raise ValueError(f"no synthesis stimulus for {speaker}")
        return next((s for s in options if s.role == "plain_statement"), options[0])

    if include_sensitivity:
        for speaker in sensitivity_speakers:
            stim = primary(speaker)
            for count in (1, 3, 5):
                emit("ref_sensitivity", stim,
                     base / "ref_sensitivity" / speaker / f"{stim.line_id}_k{count}.wav",
                     refs=references_for(speaker, count, input_root=input_root),
                     sampling=Sampling(seed=seed, max_tokens=512))
                meta_rows[-1]["ref_count"] = count
    if include_variance:
        for speaker in variance_speakers:
            stim = primary(speaker)
            for variant_seed in variance_seeds:
                emit("take_variance", stim,
                     base / "take_variance" / speaker /
                     f"{stim.line_id}_seed{variant_seed}.wav",
                     refs=references_for(speaker, ref_count, input_root=input_root),
                     sampling=Sampling(seed=variant_seed, temperature=1.0, top_p=0.9,
                                       top_k=30, max_tokens=512))
    if include_accent_ab:
        translated = {speaker: _translation_rows(speaker)
                      for speaker in PRODUCTION_SPEAKERS}
        for trial in experiment_manifest():
            row = next((r for r in translated[trial.speaker].values()
                        if r["id"] == trial.line_id), None)
            if row is None:
                raise ValueError(f"missing translation for accent trial {trial.line_id}")
            build_row = next((r for r in _catalogue() if r["id"] == row["path"]), None)
            english = context.split_annotation(build_row["english"])[0] if build_row else ""
            stimulus = SpikeStimulus(
                trial.speaker, "accent_ab", row["path"], row["id"], trial.seconds,
                english, row["hungarian"], trial.tags, "synthesize", "accent A/B manifest")
            refs = references_for(trial.speaker, ref_count, input_root=input_root)
            target_source = (Path(input_root) / "sound" / "vo" /
                             stimulus.clip_id).resolve()
            if any(Path(reference.audio_path).resolve() == target_source
                   for reference in refs):
                raise ValueError(
                    f"accent A/B reference overlaps target source for {trial.line_id}")
            sampling = Sampling(seed=seed, max_tokens=512)
            root = base / "accent_ab" / trial.speaker
            emit("accent_ab_baseline", stimulus,
                 root / f"{trial.line_id}_baseline.wav", refs=refs,
                  sampling=sampling, style=trial.baseline.split("]", 1)[0] + "]",
                  tags=trial.tags)
            emit("accent_ab_treatment", stimulus,
                 root / f"{trial.line_id}_treatment.wav", refs=refs,
                  sampling=sampling, style=trial.treatment.split("]", 1)[0] + "]",
                 tags=trial.tags)
    return requests, meta_rows
