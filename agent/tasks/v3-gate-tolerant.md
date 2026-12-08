# v3-gate-tolerant: tolerant ASR gate for lines of at most 3 words (TDD, no GPU)

Context: run/tts_verify.py judges a take by comparing the Whisper transcript with the reference (functions normalise, edit_distance, error_rate, limit_for, evaluate).
On 1-3 word lines it rejects audibly fine takes ("most doki" -> heard "amost doki"). Analysis and the exact rule: agent/reports/gate-short-lines.md (rule `A or B2 or C or E2`,
reference script /tmp/gate_short_lines.py, read it for the helper logic). Follow rule 5c; test-driven. Notes file: agent/notes/v3-gate-tolerant.md.

## Deliverable
1. tests/test_tts_verify_tolerant.py (new) with these tests, written FIRST and seen failing:
   - test_accent_fold_accepts_ekezet: ref "döntetlen szar" vs hyp "dontetlen szar" -> tolerant_ok True
   - test_doktor_abbreviation_and_one_char_prefix: ("doktor csináld","dr csináld") True; ("most doki","amost doki") True
   - test_interjection_only_equivalent: ("hehehe","haha") True; ("hehehe","kutya") False
   - test_char_cer_025_and_wer_05: a 2-word pair with char CER 0.2 and one wrong word True; CER 0.4 False
   - test_rejects_wer_08_takes: pairs with word error >= 0.8 (completely different words) False
   - test_long_lines_unchanged: a 4-word ref goes through the strict path only (tolerant_ok returns False for 4+ words)
2. In run/tts_verify.py: `def tolerant_ok(ref: str, hyp: str) -> bool` (pure; applies only when 1 <= ref words <= 3 after `normalise`;
   rule: A = strict gate on accent-folded strings (NFD, drop combining marks) OR B2 (dr/doki->doktor, equal token sequences, or one extra <=4-char leading/trailing token,
   or one token pair where the shorter (len >= 2) is a prefix/suffix of the longer with a 1-char difference) OR C (every token on both sides is an interjection from a small list: jaj, ah, hehe, haha, mm, hm, uff, ugh, argh, oh, uh...)
   OR E2 (char edit distance of the concatenated folded tokens / ref char count <= 0.25 AND word WER <= 0.5)).
3. Wire it into `evaluate`: when the strict verdict is not ok and tolerant_ok(ref, hyp) is true, the verdict becomes ok and a new TSV column value
   `tolerant=1` is recorded (add the column `tolerant` to COLUMNS with default 0; keep reading old tables without it: see ensure_columns). Strict behaviour for >3 words stays identical.
Do NOT change thresholds. Keep every existing test green.

## Acceptance (paste the tails)
`/data/project/tf2hu/thirdparty/venv/bin/python -m pytest -q tests/test_tts_verify_tolerant.py tests/test_tts_verify.py` all passed, then `... -m pytest -q tests` no failures.
Commit run/tts_verify.py + the new test only ("tts_verify: tolerant gate for 1-3 word lines"); do not push. Reply with one line: DONE and the pytest tails.
