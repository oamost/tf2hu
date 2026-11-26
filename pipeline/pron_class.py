"""Decide WHY a clip failed the Whisper gate (owner policy, 2026-11-26).

Only a genuine PRONUNCIATION error may go to the fallback TTS (F5).  Everything else that fails
goes back to ordinary Drama 3 retakes with a fresh seed (up to 5 rounds):

* ``noise_ok``  - the Hungarian fine-tuned Whisper accepts the clip: the generic Whisper's complaint
  was spelling/segmentation noise; the clip is accepted as it is (decided by the caller);
* ``pronunciation`` - both ASRs fail the clip, they agree with each other on what they heard, the
  number of words is about right and every wrong word came back as a DISTORTED near-miss of the
  wanted word, i.e. a Hungarian word said with an English-like approximation in one or two sounds
  (``siker`` -> ``sziker``, ``celtabla`` -> ``szeltabla``, ``gepagyus`` -> ``gepa jus``);
* ``retake_other`` - hallucination / repetition loop, swallowed or extra words, empty output, or two
  ASRs that disagree (unintelligible audio).  The reason is the second return value.

Pure functions (no torch) so they are unit-tested; ``run/pron_check.py`` feeds them real transcripts.
"""

from __future__ import annotations

import collections
import difflib

NEAR_MISS = 0.65        # char similarity of a replaced word that is "the same word, said wrongly" (siker -> sziker 0.91, celtabla -> szeltabla 0.82)
ASR_AGREE = 0.60        # char similarity of the two ASR transcripts
MIN_WORD_RATIO = 0.60   # fewer words than this share of the text -> swallowed words
MAX_WORD_RATIO = 1.60   # more words than this -> extra words / hallucination


def char_similarity(left: str, right: str) -> float:
    return difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()


def has_loop(words: list[str]) -> bool:
    """A Whisper repetition loop: the same word pair three or more times."""
    if len(words) < 6:
        return False
    pairs = collections.Counter(zip(words, words[1:]))
    return max(pairs.values()) >= 3


def classify_failure(reference: str, hyp_generic: str, hyp_hu: str) -> tuple[str, str]:
    """Classify a clip that BOTH ASRs failed.

    ``reference`` and both hypotheses are already normalised (see run.tts_verify.normalise).
    Returns (class, reason); class is ``pronunciation`` or ``retake_other``.
    """
    ref, hyp = reference.split(), hyp_hu.split()
    if not hyp:
        return "retake_other", "empty"
    if has_loop(hyp) or has_loop(hyp_generic.split()):
        return "retake_other", "loop"
    ratio = len(hyp) / max(len(ref), 1)
    if ratio > MAX_WORD_RATIO or len(hyp) >= 2 * len(ref) + 2:
        return "retake_other", "extra_words"
    if len(ref) >= 3 and ratio < MIN_WORD_RATIO:
        return "retake_other", "swallowed_words"
    if char_similarity(hyp_generic, hyp_hu) < ASR_AGREE:
        return "retake_other", "asr_disagree"
    matcher = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    near = far = dels = ins = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            wanted, heard = ref[i1:i2], hyp[j1:j2]
            paired = min(len(wanted), len(heard))
            for word, said in zip(wanted, heard):
                if char_similarity(word, said) >= NEAR_MISS:
                    near += 1
                else:
                    far += 1
            dels += max(len(wanted) - paired, 0)
            ins += max(len(heard) - paired, 0)
        elif tag == "delete":
            dels += i2 - i1
        else:
            ins += j2 - j1
    if near == 0:
        return "retake_other", "no_distorted_word" if far == 0 else "different_words"
    if far > 0:
        return "retake_other", "different_words"  # a clearly different word next to the distorted one
    if dels + ins > max(1, len(ref) // 3):
        return "retake_other", "mixed_errors"
    return "pronunciation", f"distorted={near}"
