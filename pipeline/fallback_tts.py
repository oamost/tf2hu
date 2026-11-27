"""Hungarian F5-TTS fallback synthesis for the Drama 3 mispronunciations (III.9).

Drama 3 mispronounces many short or shouted Hungarian lines (47 % ``bad`` in the
Whisper gate) and the owner decided that this is a model limit, not a retake
problem: the failing clips are re-synthesised with a Hungarian TTS instead.
Emotion and timbre do not matter, because the RVC conversion replaces the timbre
afterwards; only the pronunciation is measured (by ``run.tts_verify``).

Engine: F5-TTS Hungarian (``Maxdorger/f5-tts-hungarian``), an F5-TTS v1 Base
fine-tune with a 67-token Hungarian character vocabulary, 24 kHz, zero-shot
voice cloning from a 5-15 s reference clip plus its exact transcript.

LICENCE: the F5-TTS v1 Base model and this Hungarian fine-tune are CC-BY-NC-4.0,
and the vocoder is ``charactr/vocos-mel-24khz``; the whole fallback path is for
PERSONAL, NON-COMMERCIAL use only.

Every output is a 48 kHz mono 16-bit WAV (the model's 24 kHz audio is
resampled), written with a fixed seed, so a rerun produces the same take.

    python -m pipeline.fallback_tts --engine f5 --text "Szép volt, bajtársak!" \\
        --reference-from heavy --out /tmp/x.wav

The F5 stack (torch, f5-tts, vocos) lives in ``thirdparty/alt_tts_env``
(``run/alt_tts_env.py``); this module imports it lazily so the rest of the repo
(and the tests) keep working in the plain project venv.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple

from common import paths

ENGINE = "f5"
OUT_RATE = 48000
MODEL_RATE = 24000
HOP_LENGTH = 256
DEFAULT_SEED = 20_261_126
NFE_STEP = 32
# The model estimates a natural duration; the requested length is clamped to
# this band around it so the take neither rushes nor drags.
NATURAL_LOW = 0.8
NATURAL_HIGH = 1.25

MODEL_DIR = paths.THIRDPARTY / "f5-tts-hungarian"
CHECKPOINT = MODEL_DIR / "model_last_final.safetensors"
VOCAB = MODEL_DIR / "vocab.txt"
MODEL_CONFIG = MODEL_DIR / "config.json"      # architecture record, not read by the API
VOCODER_DIR = paths.THIRDPARTY / "vocos-mel-24khz"
MODEL_NAME = "F5TTS_v1_Base"

TAG_GROUP = re.compile(r"\[[^\]]*\]")          # [sad], [language: hu], ...
ANGLE_TAG = re.compile(r"<[^>]*>")             # <|speaker:1|>, <tag>
SPACES = re.compile(r"\s+")
SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?…»])")
CONTROL = ("Cc", "Cf", "Co", "Cs")


class Reference(NamedTuple):
    """A clone reference: the wav, its exact transcript and its duration."""

    id: str
    path: Path
    text: str
    seconds: float


def clean_text(tts_text) -> str:
    """The speakable Hungarian text of a ``tts_text`` value.

    ``[tag]`` groups and ``<...>`` markers (``<|speaker:1|>`` included) are
    dropped, control characters become spaces, whitespace is collapsed and the
    punctuation that a tag left stranded is pulled back onto its word.  Hungarian
    letters (``á é í ó ö ő ú ü ű``) and punctuation are kept: F5's vocabulary is
    character based and the Whisper gate compares the words.
    """
    text = unicodedata.normalize("NFC", str(tts_text or ""))
    text = TAG_GROUP.sub(" ", text)
    text = ANGLE_TAG.sub(" ", text)
    text = "".join(" " if unicodedata.category(char) in CONTROL else char
                   for char in text)
    text = SPACES.sub(" ", text).strip()
    return SPACE_BEFORE_PUNCT.sub(r"\1", text)


def model_text(text: str) -> str:
    """Lower-case the text for the model: its vocabulary has no capitals.

    F5 maps every character outside ``vocab.txt`` to index 0 (a space), so an
    upper-case letter would silently vanish; lower-casing keeps the words whole.
    """
    return str(text).lower()


def natural_seconds(ref_seconds: float, ref_chars: int, gen_chars: int) -> float:
    """F5's own duration estimate for the generated part (``speed=1``)."""
    if ref_chars <= 0:
        return 0.0
    return ref_seconds * gen_chars / ref_chars


def plan_fix_duration(ref_seconds: float, ref_chars: int, gen_chars: int,
                      target_seconds: float | None) -> dict:
    """``fix_duration`` for one clip: total length, reference included.

    The F5 API's ``fix_duration`` is the *total* audio length, so the reference
    duration is added to the wanted generated length.  The wanted length is the
    original clip duration (so the fallback take fits the original timing),
    clamped to 0.8x-1.25x of the natural F5 length so the delivery stays natural.
    """
    natural = natural_seconds(ref_seconds, ref_chars, gen_chars)
    if target_seconds is None or natural <= 0:
        return {"fix_duration": None, "natural_seconds": natural,
                "target_seconds": None, "wanted_seconds": None}
    wanted = min(max(float(target_seconds), NATURAL_LOW * natural),
                 NATURAL_HIGH * natural)
    return {"fix_duration": ref_seconds + wanted, "natural_seconds": natural,
            "target_seconds": float(target_seconds), "wanted_seconds": wanted}


def _frames(seconds: float) -> float:
    """The reference length as F5 measures it (whole hop frames at 24 kHz)."""
    frames = int(seconds * MODEL_RATE) // HOP_LENGTH
    return frames * HOP_LENGTH / MODEL_RATE


def _patch_torchaudio_load() -> None:
    """Make ``torchaudio.load`` use soundfile.

    torchaudio 2.9 decodes through torchcodec, whose native library does not load
    against our pinned torch build (``undefined symbol: torch_list_size``) and
    would also need system ffmpeg.  F5 only reads plain WAV references, so
    soundfile is enough and has no extra dependencies.
    """
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio

    if getattr(torchaudio.load, "_soundfile_patch", False):
        return

    def load(uri, frame_offset=0, num_frames=-1, normalize=True, channels_first=True,
             format=None, buffer_size=4096, backend=None):
        data, rate = sf.read(str(uri), start=frame_offset,
                             frames=num_frames if num_frames >= 0 else -1,
                             dtype="float32", always_2d=True)
        tensor = torch.from_numpy(np.ascontiguousarray(data))
        return (tensor.t().contiguous() if channels_first else tensor), rate

    load._soundfile_patch = True
    torchaudio.load = load


class F5Engine:
    """One loaded F5-TTS Hungarian model; ``synthesize`` per clip.

    Loading is deferred to the first call, so importing this module stays cheap
    and torch-free.  Must be constructed in ``thirdparty/alt_tts_env``.
    """

    def __init__(self, device: str | None = None, *, nfe_step: int = NFE_STEP):
        self.device = device
        self.nfe_step = nfe_step
        self._model = None
        self._reference_cache: dict[Path, tuple[Path, float]] = {}

    def _load(self):
        if self._model is not None:
            return self._model
        try:
            from f5_tts.api import F5TTS
        except ImportError as exc:                      # pragma: no cover - env guard
            raise RuntimeError(
                "F5-TTS is not installed in this interpreter; run "
                "thirdparty/alt_tts_env/bin/python (see run/alt_tts_env.py)") from exc
        for path in (CHECKPOINT, VOCAB):
            if not path.is_file():
                raise RuntimeError(f"missing F5-TTS weight {path}; run run/bootstrap.py --download")
        if not (VOCODER_DIR / "config.yaml").is_file():
            raise RuntimeError(f"missing vocoder {VOCODER_DIR}; run run/bootstrap.py --download")
        import torch

        _patch_torchaudio_load()
        device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        self._model = F5TTS(model=MODEL_NAME, ckpt_file=str(CHECKPOINT),
                            vocab_file=str(VOCAB), device=device, use_ema=True,
                            vocoder_local_path=str(VOCODER_DIR))
        self.device = device
        return self._model

    def reference_length(self, reference: Path, reference_text: str) -> tuple[Path, float]:
        """The trimmed reference F5 will use, and its exact length in seconds.

        F5 trims the reference to at most 12 s of speech and caches the result by
        content hash, so asking here costs nothing extra and the length is the
        one the inference itself will see.
        """
        reference = Path(reference)
        if reference in self._reference_cache:
            return self._reference_cache[reference]
        import soundfile as sf
        from f5_tts.infer.utils_infer import preprocess_ref_audio_text

        trimmed, _ = preprocess_ref_audio_text(str(reference), reference_text,
                                               show_info=lambda *args, **kwargs: None)
        info = sf.info(str(trimmed))
        seconds = _frames(info.frames / info.samplerate)
        self._reference_cache[reference] = (Path(trimmed), seconds)
        return self._reference_cache[reference]

    def synthesize(self, text: str, out_wav: Path, *, reference: Path,
                   reference_text: str, seed: int = DEFAULT_SEED,
                   target_seconds: float | None = None) -> dict:
        """Synthesise one clip into ``out_wav`` (48 kHz mono s16); returns evidence."""
        import numpy as np
        import soundfile as sf
        import torch
        import torchaudio

        model = self._load()
        gen_text = model_text(clean_text(text))
        ref_text = clean_text(reference_text)
        if not gen_text:
            raise ValueError("nothing to say after clean_text")
        if not ref_text:
            raise ValueError("empty reference transcript")
        _, ref_seconds = self.reference_length(Path(reference), ref_text)
        plan = plan_fix_duration(ref_seconds, len(ref_text.encode("utf-8")),
                                 len(gen_text.encode("utf-8")), target_seconds)

        wav, rate, _ = model.infer(
            ref_file=str(reference), ref_text=ref_text, gen_text=gen_text,
            seed=seed, nfe_step=self.nfe_step, fix_duration=plan["fix_duration"],
            show_info=lambda *args, **kwargs: None)
        audio = np.asarray(wav, dtype=np.float32).reshape(-1)
        if rate != OUT_RATE:
            audio = torchaudio.functional.resample(
                torch.from_numpy(audio), rate, OUT_RATE).numpy()
        out_wav = Path(out_wav)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(out_wav), audio, OUT_RATE, subtype="PCM_16")
        peak = (torch.cuda.max_memory_allocated() / 2 ** 20
                if self.device != "cpu" and torch.cuda.is_available() else 0.0)
        return {"engine": ENGINE, "out_wav": str(out_wav), "seed": seed,
                "reference": str(reference), "reference_seconds": ref_seconds,
                "seconds": len(audio) / OUT_RATE, "sample_rate": OUT_RATE,
                "fix_duration": plan["fix_duration"],
                "natural_seconds": plan["natural_seconds"],
                "wanted_seconds": plan["wanted_seconds"],
                "peak_vram_mib": peak}


def synthesize(engine: str, text: str, out_wav, *, reference=None,
               reference_text: str = "", seed: int = DEFAULT_SEED,
               target_seconds: float | None = None, device: str | None = None) -> dict:
    """Synthesise one clip with ``engine`` (only ``f5`` is supported)."""
    if engine != ENGINE:
        raise ValueError(f"unsupported engine {engine!r}; only {ENGINE!r} is implemented")
    if reference is None:
        raise ValueError("the f5 engine needs a reference clip")
    return F5Engine(device=device).synthesize(
        text, Path(out_wav), reference=Path(reference), reference_text=reference_text,
        seed=seed, target_seconds=target_seconds)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--engine", default=ENGINE, choices=(ENGINE,))
    parser.add_argument("--text", required=True, help="tts_text (tags are cleaned)")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reference", type=Path, default=None, help="reference wav")
    parser.add_argument("--reference-text", default="", help="exact transcript of the reference")
    parser.add_argument("--reference-from", default=None, metavar="SPEAKER",
                        help="use the speaker's deterministic ok Drama 3 reference")
    parser.add_argument("--target-seconds", type=float, default=None,
                        help="wanted total length of the take (original clip duration)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--device", default=None)
    args = parser.parse_args(argv)

    reference, reference_text = args.reference, args.reference_text
    if args.reference_from:
        from run import fallback_run

        picked = fallback_run.reference_for_speaker(args.reference_from)
        if picked is None:
            parser.error(f"no usable ok reference clip for speaker {args.reference_from}")
        reference, reference_text = picked.path, picked.text
        print(f"reference={picked.id} seconds={picked.seconds:.2f} path={picked.path}")
    if reference is None:
        parser.error("give --reference or --reference-from")

    result = synthesize(args.engine, args.text, args.out, reference=reference,
                        reference_text=reference_text, seed=args.seed,
                        target_seconds=args.target_seconds, device=args.device)
    print(f"engine={result['engine']} out={result['out_wav']} "
          f"seconds={result['seconds']:.2f} seed={result['seed']} "
          f"fix_duration={result['fix_duration']} peak_vram_mib={result['peak_vram_mib']:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
