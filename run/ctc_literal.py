"""A literal listener: a character-CTC Hungarian wav2vec2 without any language model (pipeline v3 swap clinic).

Whisper-style ASR repairs a mispronounced word from the sentence context ("nier" is heard as "nyer"), so it overstates how well Drama 3
says a word.  A CTC model has no language model: it writes what it hears.  Model: jonatasgrosman/wav2vec2-large-xlsr-53-hungarian
(thirdparty/wav2vec2-hu-ctc).  torch/transformers live only in the RVC environment, so they are imported inside the factory.

``ctc_transcriber()`` -> a function: list of WAV paths -> list of lowercase transcripts (same shape as whisper_transcriber).
"""
from __future__ import annotations

from pathlib import Path

from common import paths

MODEL_DIR = paths.THIRDPARTY / "wav2vec2-hu-ctc"
RATE = 16000
MAX_SECONDS = 30


def ctc_transcriber(model_dir: Path | None = None, *, device: str | None = None):
    import librosa
    import torch
    from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor

    folder = Path(model_dir) if model_dir is not None else MODEL_DIR
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    processor = Wav2Vec2Processor.from_pretrained(folder)
    model = Wav2Vec2ForCTC.from_pretrained(folder).to(device).eval()

    def transcribe(clips) -> list[str]:
        out: list[str] = []
        for clip in clips:
            audio, _ = librosa.load(str(clip), sr=RATE, mono=True)
            audio = audio[: MAX_SECONDS * RATE]
            feats = processor(audio, sampling_rate=RATE, return_tensors="pt", padding=True)
            with torch.inference_mode():
                logits = model(feats.input_values.to(device)).logits
            out.append(" ".join(processor.batch_decode(logits.argmax(dim=-1).cpu())[0].lower().split()))
        return out

    return transcribe
