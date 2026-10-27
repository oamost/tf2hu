"""CPU-only take verifier calibrated on the owner's 60 non-dropped review cards.

Badness is a heuristic score, not a probability. The original AUC was measured
on the same voice path used to develop its weights. Historical benchmark scores
used an invalid MvM pitch penalty; its legacy computation remains available
only by explicit version selection for reproducing frozen evaluation reports.
Live take verification uses source-matched pitch diagnostics and requires human
review of MvM until recalibrated. Neither version proves production quality.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache
import math
from pathlib import Path
import re
import subprocess
import unicodedata


HIGH_PRECISION_BADNESS_THRESHOLD = -0.0300
BALANCED_BADNESS_THRESHOLD = -0.006093

# Ratio is similarity / disjoint-half real-source ceiling. The zero nearest-
# negative margin requires the candidate to be closer to its own speaker than
# any competing speaker. The administrator's unusually low source ceiling uses
# the conservative .55 ratio floor; others use .65. These are hard safety gates
# in verify_take, separate from the score-only benchmark ROC calculation.
SPEAKER_IDENTITY_FLOORS = {
    speaker: {"identity_ratio": .55 if speaker == "administrator" else .65,
              "negative_control_margin": 0.0}
    for speaker in (
        "administrator", "blutarch", "bombinomicon", "bot_worker",
        "demoman", "engineer", "heavy", "mann_brothers", "medic",
        "merasmus", "pauling", "pyro", "redmond", "scout", "sniper",
        "soldier", "spy", "wheatley",
    )
}


def _normalize(text: str) -> str:
    """Compare Hungarian words with accents intact and presentation noise removed."""
    text = re.sub(r"<[^>]*>|\[[^\]]*\]", " ", text).casefold()
    # NFC keeps a combining accent equivalent to a precomposed Hungarian letter;
    # unlike the old NFKD + mark removal, 'kész' and 'kesz' stay distinct.
    text = unicodedata.normalize("NFC", text)
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def _unaccented(text: str) -> str:
    """Used ONLY to identify accent-only ASR disagreements, not for scoring."""
    return "".join(c for c in unicodedata.normalize("NFD", text)
                   if not unicodedata.combining(c))


def text_features(expected: str, heard: str) -> dict:
    """ASR hypotheses: separate accent, omitted-word and lost-ending evidence.

    Character agreement can hide a final consonant and should never be treated
    as a phonetic approval. These diagnostic lists are not new calibrated gates:
    an ASR error can look like a spoken error, so the take still needs listening.
    """
    lhs, rhs = _normalize(expected).split(), _normalize(heard).split()
    character = SequenceMatcher(None, " ".join(lhs), " ".join(rhs)).ratio()
    token_sequence = SequenceMatcher(None, lhs, rhs).ratio()
    similarity = max(token_sequence, character)
    split = (any(a + b in rhs for a, b in zip(lhs, lhs[1:]))
             or any(a + b in lhs for a, b in zip(rhs, rhs[1:])))
    substituted = False
    omitted_words = []
    missing_endings = []
    diacritic_mismatches = []
    for op, start, end, other_start, other_end in SequenceMatcher(None, lhs, rhs).get_opcodes():
        if op == "delete":
            # Only definite token-level deletions; replacements are not proof
            # that a word was omitted from the audio.
            omitted_words.extend(lhs[start:end])
        if op != "replace":
            continue
        for a, b in zip(lhs[start:end], rhs[other_start:other_end]):
            if a != b and _unaccented(a) == _unaccented(b):
                diacritic_mismatches.append({"expected": a, "heard": b})
            if len(b) >= 2 and a.startswith(b) and len(a) > len(b):
                missing_endings.append({"expected": a, "heard": b, "suffix": a[len(b):]})
            if not (split and similarity >= .85):
                ca = re.findall(r"[bcdfghjklmnpqrstvwxyz]", a)
                cb = re.findall(r"[bcdfghjklmnpqrstvwxyz]", b)
                if len(a) >= 2 and len(b) >= 2 and ca and cb and ca[0] != cb[0]:
                    substituted = True
    return {"token_similarity": similarity, "token_sequence_similarity": token_sequence,
            "character_similarity": character, "word_substitution": substituted,
            "omitted_words": omitted_words, "missing_endings": missing_endings,
            "diacritic_mismatches": diacritic_mismatches}


def compute_composite_badness(card_or_metrics: dict, *,
                              score_version: str = "source_matched_v2") -> tuple[float, list[str]]:
    """Compute the current score, or explicitly reproduce frozen legacy scoring.

    ``legacy_mvm_v1`` reproduces the invalid historical +0.12 MvM penalty ONLY
    to verify archived benchmark scores. It must never be used to judge a new
    production take. The default ``source_matched_v2`` removes that false
    penalty, but MvM takes remain review-only until owner recalibration.

    Missing optional diagnostics contribute no penalty. Required measurements
    must not be silently replaced with clean values. Inputs are not mutated.
    """
    if score_version not in ("source_matched_v2", "legacy_mvm_v1"):
        raise ValueError(f"unknown verifier score version: {score_version}")
    f = card_or_metrics
    # NaN defeats both ordinary comparisons (including the final threshold
    # check); infinities can likewise turn a bad signal into negative badness.
    # Keep optional/missing diagnostics optional, but reject any present
    # numeric verifier feature that cannot participate in finite arithmetic.
    numeric_features = (
        "negative_control_margin", "duration_ratio", "identity_ratio",
        "paired_en_hu_cosine", "en_self_speaker_margin", "token_similarity",
        "f0_ratio", "mask_high_frequency_delta_log10",
        "paired_bombinomicon_en_margin", "trailing_silence_s",
        "compression_ratio",
    )
    for name in numeric_features:
        value = f.get(name)
        if value is not None and not math.isfinite(value):
            raise ValueError(f"non-finite verifier feature: {name}")
    nested_hungarian = f.get("hungarian")
    if isinstance(nested_hungarian, dict):
        nested_silence = nested_hungarian.get("trailing_silence_s")
        if nested_silence is not None and not math.isfinite(nested_silence):
            raise ValueError("non-finite verifier feature: hungarian.trailing_silence_s")
    margin = f["negative_control_margin"]
    ratio = f["duration_ratio"]
    identity = f["identity_ratio"]
    score = -margin
    if identity is not None:
        score += .035 * (1 - identity)
    score += .045 * (.5 - f["paired_en_hu_cosine"])
    reasons = []
    floors = SPEAKER_IDENTITY_FLOORS.get(f.get("speaker"),
                                         {"identity_ratio": .65, "negative_control_margin": 0.})
    if identity is not None and identity < floors["identity_ratio"]:
        reasons.append(f"identity ratio {identity:.2f} below {floors['identity_ratio']:.2f} speaker floor")
    if margin < floors["negative_control_margin"]:
        reasons.append(f"identity closer to {f.get('negative_control_speaker', 'another speaker')} than target")
    if ratio >= 2 or ratio < .35:
        score += .13
        reasons.append(f"duration ratio {ratio:.2f} outside [0.35, 2.00)")
    if f.get("is_mvm"):
        if score_version == "legacy_mvm_v1":
            # Reproduce the *incorrect*, frozen benchmark formula exactly.
            # The published 60-card scores, AUC and thresholds used this term.
            # Do not reuse it for live scoring or newly generated audio.
            if f.get("f0_ratio") is not None and f["f0_ratio"] > .85:
                score += .12
                reasons.append("MvM robot pitch shift missing")
        else:
            # Both waveforms are ALREADY robot-processed. Ratio ~1 is an
            # appropriate source match, not a missing human-to-robot shift.
            # No current MvM pitch mismatch cutoff is owner-calibrated.
            if f.get("f0_ratio") is None:
                reasons.append("MvM robot pitch unmeasurable against original; owner review required")
            elif f["f0_ratio"] <= 0:
                reasons.append("MvM robot pitch ratio invalid; owner review required")
            else:
                reasons.append("MvM source-matched robot pitch requires owner review pending calibration")
    if (f.get("speaker") == "pyro" and f.get("mask_high_frequency_delta_log10") is not None
            and f["mask_high_frequency_delta_log10"] > .15):
        score += .06
        reasons.append("Pyro mask high-frequency excess")
    if f.get("whisper_tag_mismatch"):
        score += .08
        reasons.append("whisper tag conflicts with strong English source")
    if f["en_self_speaker_margin"] < 0:
        score += .08
        reasons.append("English source voice closer to another speaker than target")
    if f.get("paired_bombinomicon_en_margin") is not None and f["paired_bombinomicon_en_margin"] < 0:
        score += .08
        reasons.append("English source closer to Bombinomicon than assigned speaker")
    trailing = f.get("hungarian", {}).get("trailing_silence_s", f.get("trailing_silence_s", 0.))
    if trailing > .6:
        score += .04
        reasons.append("excess trailing silence")
    if f.get("compression_ratio") is not None and f["compression_ratio"] > 2.4:
        score += .08
        reasons.append("ASR compression ratio high")
    if f.get("word_substitution", f.get("initial_consonant_mismatch", False)):
        score += .06
        reasons.append("ASR initial-consonant word substitution")
    return float(score), reasons


def _decode_audio(path):
    """Decode arbitrary game audio as mono 16 kHz floating point PCM."""
    import numpy as np

    pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path),
                                   "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"])
    result = np.frombuffer(pcm, dtype="<f4")
    if not result.size:
        raise ValueError(f"empty audio: {path}")
    return result


@lru_cache(maxsize=1)
def _speaker_session():
    import onnxruntime as ort
    from qa.identity_check import MODEL_PATH

    if not MODEL_PATH.is_file():
        raise FileNotFoundError(f"offline ECAPA model is missing: {MODEL_PATH}")
    return ort.InferenceSession(str(MODEL_PATH), providers=["CPUExecutionProvider"])


def _default_embedder(path):
    """Reuse one CPU ECAPA session; pad the documented sub-0.5s bot clips."""
    import numpy as np
    from qa.identity_check import _unit

    samples = _decode_audio(path)
    if len(samples) < 8000:
        samples = np.pad(samples, (0, 8000 - len(samples)))
    inputs = _speaker_session().get_inputs()
    feeds = {inputs[0].name: samples[None, :].astype(np.float32)}
    if len(inputs) > 1:
        feeds[inputs[1].name] = np.array([1.], dtype=np.float32)
    return _unit(_speaker_session().run(None, feeds)[0].reshape(-1))


def _pitch_analysis(samples) -> dict:
    """Estimate voiced F0 with a conservative, explainable reliability status.

    A single plausible autocorrelation peak must not certify a robot take. These
    minima are measurement-sufficiency heuristics, NOT perceptual pitch gates;
    unsuccessful or unstable measurements explicitly require human review.
    """
    import numpy as np

    frame = 640
    values = []
    frames = 0
    for start in range(0, len(samples) - frame + 1, max(1, len(samples) // 48)):
        frames += 1
        window = np.asarray(samples[start:start + frame], dtype=np.float64)
        if np.sqrt(np.mean(window * window)) < .015:
            continue
        window = (window - window.mean()) * np.hanning(frame)
        autocorr = np.fft.irfft(abs(np.fft.rfft(window, n=frame * 2)) ** 2)[:frame]
        lower, upper = int(16000 / 500), int(16000 / 75)
        peak = lower + int(np.argmax(autocorr[lower:upper + 1]))
        if autocorr[peak] / max(autocorr[0], 1e-12) >= .45:
            values.append(16000 / peak)
    f0 = None
    if len(samples) < 3200:
        # Overlapping windows do not provide independent evidence on a bark
        # shorter than 200 ms, even when several autocorrelation peaks exist.
        status = "insufficient_voicing"
    elif not values:
        status = "unvoiced"
    elif len(values) < 3:
        status = "insufficient_voicing"
    else:
        low, high = np.percentile(values, [25, 75])
        # Broad or rare voiced windows suggest an unstable estimate. Treat such
        # audio as unmeasurable, not as evidence of a correct or incorrect shift.
        if len(values) / max(frames, 1) < .1 or high / low > 1.5:
            status = "unreliable"
        else:
            f0 = float(np.median(values))
            status = "measured"
    return {"f0_hz": f0, "f0_status": status,
            "f0_voiced_frames": len(values), "f0_total_frames": frames}


def _pitch(samples):
    return _pitch_analysis(samples)["f0_hz"]


def _high_frequency_ratio(samples):
    import numpy as np

    frame = 2048
    if len(samples) < frame:
        return None
    chunks = np.stack([samples[i:i + frame] for i in range(0, len(samples) - frame + 1, 1024)])
    power = abs(np.fft.rfft(chunks * np.hanning(frame), axis=1)) ** 2
    freq = np.fft.rfftfreq(frame, 1 / 16000)
    low = power[:, (freq >= 250) & (freq < 1800)].sum()
    high = power[:, (freq >= 3000) & (freq < 7000)].sum()
    return float(np.log10((high + 1e-8) / (low + 1e-8)))


def _acoustic(samples):
    import numpy as np

    samples = np.asarray(samples, dtype=np.float32)
    hop = 160
    if samples.size < hop:
        raise ValueError("audio shorter than one 10ms analysis window")
    windows = samples[:len(samples) // hop * hop].reshape(-1, hop)
    power = np.sqrt(np.mean(windows.astype(np.float64) ** 2, axis=1))
    active = np.flatnonzero(power > 10 ** (-45 / 20))
    leading = float(active[0] * .01) if len(active) else len(samples) / 16000
    trailing = (float((len(samples) - (active[-1] + 1) * hop) / 16000)
                if len(active) else len(samples) / 16000)
    rms = max(float(np.sqrt(np.mean(samples.astype(np.float64) ** 2))), 1e-8)
    return {"duration_s": len(samples) / 16000, "leading_silence_s": leading,
            "trailing_silence_s": trailing, "rms_dbfs": 20 * math.log10(rms),
            **_pitch_analysis(samples), "high_frequency_log_ratio": _high_frequency_ratio(samples)}


@lru_cache(maxsize=1)
def _whisper_model():
    """Only use an existing offline Whisper snapshot; never download a model."""
    from faster_whisper import WhisperModel

    root = Path(__file__).resolve().parents[1]
    snapshots = sorted((root / "thirdparty/asr/small-multilingual/models--Systran--faster-whisper-small/snapshots").glob("*"))
    snapshots = [path for path in snapshots if (path / "model.bin").is_file()]
    if len(snapshots) != 1:
        raise FileNotFoundError("expected one preinstalled offline Whisper small snapshot")
    return WhisperModel(str(snapshots[0]), device="cpu", compute_type="int8")


def _default_transcriber(audio_path):
    return _whisper_model().transcribe(str(audio_path), language="hu", beam_size=5,
                                       vad_filter=False, condition_on_previous_text=False)


def _asr_features(audio_path, expected, transcriber):
    result = transcriber(audio_path)
    if isinstance(result, str):
        transcript = result
        diagnostics = {"avg_logprob": None, "no_speech_prob": None,
                       "compression_ratio": None, "segment_count": None}
    else:
        segments, _info = result
        parts = list(segments)
        transcript = " ".join(part.text.strip() for part in parts if part.text.strip())
        weights = [max(part.end - part.start, .01) for part in parts]
        def weighted(attr):
            return (sum(getattr(part, attr) * weight for part, weight in zip(parts, weights))
                    / sum(weights)) if weights else None
        diagnostics = {"avg_logprob": weighted("avg_logprob"),
                       "no_speech_prob": weighted("no_speech_prob"),
                       "compression_ratio": weighted("compression_ratio"),
                       "segment_count": len(parts)}
    return {"transcript": transcript, **diagnostics, **text_features(expected, transcript)}


def verify_take(english_audio, hungarian_audio, english_text: str, hungarian_text: str,
                speaker: str, *, speaker_references, negative_references,
                is_mvm: bool = False, kind: str = "", mode: str = "balanced",
                embedder=None, transcriber=None) -> dict:
    """Measure one paired take using independent real-source speaker references.

    References are speaker->sequence of paths for each negative speaker and a
    sequence of >=2 disjoint calibration paths for the target. Inject callable
    embedder(path) / transcriber(path) to run fully offline in tests. Production
    defaults use CPU ECAPA and a locally preinstalled CPU Whisper snapshot.
    Historical score cutoffs were calibrated using legacy MvM scoring. Live
    source-matched MvM recordings require explicit owner review until the
    corrected score is recalibrated; thresholds alone cannot approve them.
    """
    from qa import identity_check
    import numpy as np

    thresholds = {"balanced": BALANCED_BADNESS_THRESHOLD,
                  "high_precision": HIGH_PRECISION_BADNESS_THRESHOLD}
    if mode not in thresholds:
        raise ValueError(f"unknown verifier mode: {mode}")
    if speaker not in SPEAKER_IDENTITY_FLOORS:
        raise ValueError(f"unknown speaker: {speaker}")
    if len(speaker_references) < 2 or not negative_references:
        raise ValueError("calibration needs at least two own and one negative speaker reference")
    embed = embedder or _default_embedder
    own = identity_check.centroid(speaker_references, embedder=embed)
    ceiling = identity_check.calibrate(speaker_references, embedder=embed)
    if ceiling <= 0:
        raise ValueError("speaker reference ceiling must be positive")
    others = {name: identity_check.centroid(paths, embedder=embed)
              for name, paths in sorted(negative_references.items()) if name != speaker}
    if not others:
        raise ValueError("at least one other-speaker centroid is required")
    en_embedding = identity_check._unit(embed(english_audio))
    hu_embedding = identity_check._unit(embed(hungarian_audio))
    identity_score = float(np.dot(own, hu_embedding))
    negative_scores = {name: float(np.dot(center, hu_embedding)) for name, center in others.items()}
    nearest = max(negative_scores, key=negative_scores.get)
    en_self = float(np.dot(own, en_embedding))
    en_negative = max(float(np.dot(center, en_embedding)) for center in others.values())
    en = _acoustic(_decode_audio(english_audio))
    hu = _acoustic(_decode_audio(hungarian_audio))
    f0_en, f0_hu = en["f0_hz"], hu["f0_hz"]
    high_en, high_hu = en["high_frequency_log_ratio"], hu["high_frequency_log_ratio"]
    asr = _asr_features(hungarian_audio, hungarian_text, transcriber or _default_transcriber)
    tagged_whisper = (bool(re.search(r"\bwhisper(?:ed|ing)?\b", kind, re.I))
                      or "[whisper" in hungarian_text.lower())
    metrics = {"speaker": speaker, "english": en, "hungarian": hu,
               "identity_score": identity_score, "speaker_ceiling": ceiling,
               "identity_ratio": identity_score / ceiling,
               "negative_control_speaker": nearest,
               "negative_control_margin": identity_score - negative_scores[nearest],
               "paired_en_hu_cosine": float(np.dot(en_embedding, hu_embedding)),
               "en_self_speaker_margin": en_self - en_negative,
               "paired_bombinomicon_en_margin": (en_self - float(np.dot(others["bombinomicon"], en_embedding))
                                                    if speaker == "merasmus" and "bombinomicon" in others else None),
               "duration_ratio": hu["duration_s"] / en["duration_s"],
               # This is a *source-matched* final-robot / original-robot F0
               # comparison, never the DSP pitch multiplier (human -> robot).
               "is_mvm": is_mvm, "f0_ratio": f0_hu / f0_en if f0_hu and f0_en else None,
               "pitch_comparison": ("measured" if f0_hu and f0_en else "unmeasurable"),
               "pitch_reference": "final_hu_vs_original_en",
               "mask_high_frequency_delta_log10": (high_hu - high_en if high_hu is not None
                                                      and high_en is not None else None),
               "whisper_tag_mismatch": bool(tagged_whisper and hu["rms_dbfs"] - en["rms_dbfs"] < -4
                                             and en["rms_dbfs"] > -25),
               **asr}
    score, reasons = compute_composite_badness(metrics)
    if score > thresholds[mode] and not reasons:
        reasons = [f"calibrated badness {score:+.3f} > {thresholds[mode]:+.3f} cutoff"]
    if not asr["transcript"].strip():
        reasons.append("no Hungarian speech recognized by ASR")
    elif asr["token_similarity"] < .35:
        reasons.append("Hungarian ASR text differs substantially from expected line")
    return {"passed": score <= thresholds[mode] and not reasons,
            "composite_badness": score, "threshold": thresholds[mode], "mode": mode,
            "reasons": reasons, "metrics": metrics}


def evaluate_benchmark_cards(cards: list[dict], *, threshold: float = BALANCED_BADNESS_THRESHOLD,
                             score_version: str = "source_matched_v2") -> dict:
    """Score owner labels; bad=positive, strictly above threshold=rejected.

    Frozen pre-T6.62 reports MUST request ``legacy_mvm_v1`` explicitly; the
    default always uses current scoring. This prevents old benchmark AUC from
    being silently presented as validation of the new MvM pitch comparison.
    Returns AUC=None when either class is absent; ties count for half credit.
    """
    if score_version not in ("source_matched_v2", "legacy_mvm_v1"):
        raise ValueError(f"unknown verifier score version: {score_version}")
    rows = [card for card in cards if not card.get("dropped", False)]
    if any(row["verdict"] not in ("bad", "ok") for row in rows):
        raise ValueError("benchmark cards require bad/ok verdicts")
    scored = [(row["verdict"], compute_composite_badness(row, score_version=score_version)[0]
               if "negative_control_margin" in row else float(row["composite_badness"]))
              for row in rows]
    bad = [score for label, score in scored if label == "bad"]
    ok = [score for label, score in scored if label == "ok"]
    auc = (sum((x > y) + .5 * (x == y) for x in bad for y in ok) / (len(bad) * len(ok))
           if bad and ok else None)
    tp = sum(label == "bad" and score > threshold for label, score in scored)
    fp = sum(label == "ok" and score > threshold for label, score in scored)
    tn = sum(label == "ok" and score <= threshold for label, score in scored)
    fn = sum(label == "bad" and score <= threshold for label, score in scored)
    return {"auc": auc, "threshold": threshold,
            "confusion": {"TP": tp, "FP": fp, "TN": tn, "FN": fn},
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "false_positive_rate": fp / (fp + tn) if fp + tn else None}
