"""How Drama 3 spells a synthesis request — the only engine-specific place.

Everything here is transcription, not invention: every option name is taken
from the model spec that ships with the engine
(`model_specs/fish_drama3.json`), and a test in `qa/` fails if a name we emit is
not in that spec.  The point of the separation is that the spike can change the
numbers — expert offload, reference count, chunk size, sampling — without
touching the corpus side, and the corpus side can change without touching the
engine.

Three details are easy to get wrong and are therefore pinned by tests:

* `multi_reference_cond` is a **string** in the spec, not a nested array.  The
  spec says: "Ordered references as JSON: [{text, audio_path or vq_codes}]".
* The spec calls the cloning task `clone`; the CLI's `--task` enum spells it
  `clon`.  Both spellings are recorded rather than one being silently used.
* The bundled CUDA runtime is not on the loader path, so a naive invocation
  dies with `libcudart.so.12: cannot open shared object file`.  `env()` exists
  so no caller has to rediscover that.

What this module deliberately does not do: run anything.  Assembling argv is
pure and testable offline; spawning the process, retrying, and verifying the
produced audio belong to the adapter, which needs the spike's numbers first.
"""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.synthesis_request import PerformanceCue, Request

#: From the model spec.
FAMILY = "fish_drama3"

#: The spec's task names.
TASK_TTS = "tts"
TASK_CLONE = "clone"

#: The CLI's spelling of each task, from `--help`'s `--task` enum.
CLI_TASK = {TASK_TTS: "tts", TASK_CLONE: "clon"}

#: The model spec's advice for this card: "use 4 for a 24 GB profile".
CPU_EXPERT_LAYERS_24GB = 4

# Text-channel syntax from arXiv:2610.18010v1 Appendix C/Table 10.
# The pinned port documents point tags in its text channel (fish_drama3.md
# 321-322); no extra request option or SSML parser is implied. This is syntax
# support, NOT measured acoustic compliance. New scoped singing/IPA/SSML forms
# stay unsupported until separately source-verified and audibly evaluated.
CUE_SYNTAX_VERSION = "drama3-report-v1-positioned-cues-1"
POINT_CUES = frozenset({"laughs", "sighs", "pause", "gasps", "clears throat", "hesitates"})
SPAN_CUES = frozenset({"whisper", "slow", "emphasis"})


def task_for(request: Request) -> str:
    """Cloning when the line has a voice reference, plain synthesis when not."""
    return TASK_CLONE if request.references else TASK_TTS


def request_options(request: Request,
                    extra: dict | None = None) -> dict:
    """Only the per-request options the model spec declares."""
    sampling = request.sampling
    options: dict = {
        "temperature": sampling.temperature,
        "top_p": sampling.top_p,
        "top_k": sampling.top_k,
    }
    if request.references:
        options["multi_reference_cond"] = json.dumps(
            [{"text": r.text, "audio_path": r.audio_path}
             for r in request.references],
            ensure_ascii=False)
    if sampling.seed is not None:
        options["seed"] = sampling.seed
    if sampling.max_tokens is not None:
        options["max_tokens"] = sampling.max_tokens
    if extra:
        options.update(extra)
    return options


def session_options(cpu_expert_layers: int = CPU_EXPERT_LAYERS_24GB,
                    context_length: int = 2048,
                    disk_experts: bool = False,
                    expert_cache_size: int = 32,
                    extra: dict | None = None) -> dict:
    """Session options, defaulted to the documented 24 GB profile."""
    options: dict = {
        "context_length": context_length,
        "cpu_expert_layers": cpu_expert_layers,
        "disk_experts": disk_experts,
        "expert_cache_size": expert_cache_size,
    }
    if extra:
        options.update(extra)
    return options


def to_engine_request(request: Request, extra: dict | None = None) -> dict:
    """One request object, in the engine's own field names."""
    problems = request.problems()
    for cue in request.cues:
        if not isinstance(cue, PerformanceCue):
            continue  # Structural validation already describes this failure.
        supported = POINT_CUES if cue.kind == "point" else SPAN_CUES
        if not isinstance(cue.tag, str) or cue.tag not in supported:
            problems.append(f"cue {cue.cue_id}: unsupported {cue.kind} tag {cue.tag!r}")
    if problems:
        raise ValueError(f"{request.line_id}: {'; '.join(problems)}")
    payload: dict = {
        "task": CLI_TASK[task_for(request)],
        "text": request.prompt,
        "output_path": request.output_path,
    }
    payload.update(request_options(request, extra=extra))
    return payload


def _part_path(path: str, part: int) -> str:
    """`a/b.wav` -> `a/b.part2.wav`, so chunks sort in speaking order."""
    target = Path(path)
    return str(target.with_name(f"{target.stem}.part{part}{target.suffix}"))


def to_sequence(requests: list[Request],
                extra: dict | None = None) -> list[dict]:
    """The requests to hand the engine in one session, in speaking order.

    A line that is chunked becomes several requests; every chunk but the first
    gets a `.partN` output path so the assembler can put them back in order
    without relying on the engine's own naming.
    """
    sequence: list[dict] = []
    for request in requests:
        for index, chunk in enumerate(request.chunks(), start=1):
            payload = to_engine_request(request, extra=extra)
            payload["text"] = chunk
            if index > 1:
                payload["output_path"] = _part_path(request.output_path, index)
            sequence.append(payload)
    return sequence


def sequence_json(requests: list[Request], extra: dict | None = None) -> str:
    """The sequence as byte-stable JSON, for `--request-sequence`."""
    return json.dumps(to_sequence(requests, extra=extra), ensure_ascii=False,
                      sort_keys=True, indent=1)


def argv(cli: str, model_path: str, sequence_path: str, *,
         backend: str = "cuda", device: int = 0, task: str | None = None,
         out_dir: str | None = None) -> list[str]:
    """The command, as a list so no shell ever sees it.

    `task` is passed only when every request in the sequence shares one; each
    request otherwise carries its own.
    """
    command = [
        cli,
        "--family", FAMILY,
        "--model", str(model_path),
        "--backend", backend,
        "--device", str(device),
        "--request-sequence", str(sequence_path),
    ]
    if task is not None:
        command += ["--task", CLI_TASK.get(task, task)]
    if out_dir is not None:
        command += ["--out-dir", str(out_dir)]
    return command


def env(runtime_dir: str | Path,
        base_env: dict | None = None) -> dict:
    """The environment that makes the bundled CUDA runtime loadable.

    Prepended, not replaced: anything already on the path still resolves.
    """
    loader = str(runtime_dir)
    existing = (base_env or {}).get("LD_LIBRARY_PATH")
    if existing:
        loader = f"{loader}:{existing}"
    return {"LD_LIBRARY_PATH": loader}
