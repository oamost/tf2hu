"""Frozen, deterministic conditioning references and T3.9 spike requests."""

from __future__ import annotations

import csv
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
MAX_REFS_PER_SPEAKER = 5
DEFAULT_REF_COUNT = 3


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


def select_reference_clips(speaker: str, count: int = MAX_REFS_PER_SPEAKER,
                           *, input_root: str | Path = ROOT / "input"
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
        if row["speaker"] != speaker or row["verdict"] != "translate":
            continue
        source = row.get("source", row.get("text_source", ""))
        if source in {"asr", "unresolved", "ambiguous", "phoneme", "phoneme_via_twin"}:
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
    return tuple(ReferenceClip(
        speaker=speaker, clip_id=clip_id,
        audio_path=str(Path(input_root) / "sound" / "vo" / clip_id),
        text=text, seconds=seconds, source=source)
        for clip_id, text, seconds, source in chosen[:count])


def references_for(speaker: str, count: int = DEFAULT_REF_COUNT,
                   *, input_root: str | Path = ROOT / "input") -> tuple[Reference, ...]:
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
    from qa.accent_directions import experiment_manifest, prefix_for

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
            sampling = Sampling(seed=seed, max_tokens=512)
            root = base / "accent_ab" / trial.speaker
            emit("accent_ab_baseline", stimulus,
                 root / f"{trial.line_id}_baseline.wav", refs=refs,
                 sampling=sampling, tags=trial.tags)
            emit("accent_ab_treatment", stimulus,
                 root / f"{trial.line_id}_treatment.wav", refs=refs,
                 sampling=sampling, style=prefix_for(trial.speaker, trial.line_id) or "",
                 tags=trial.tags)
    return requests, meta_rows
