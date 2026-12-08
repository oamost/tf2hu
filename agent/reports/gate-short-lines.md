# gate-short-lines — tolerant ASR gate for <=3-word lines (analysis)
Strict gate reproduced from ref/hyp: 46,096 takes / 11,670 ids, 0 verdict mismatches vs stored tsv. Bucket = normalised ref words.
Current unsolved ids (no strict-ok take): 2470 = 1w 592, 2w 845, 3w 307, 4-8w 625, 9+ 101 (task cites 2083 V1; these files mix V1+round2, so 2470 is local; 22 are category=nonspeech).
Strict 'ok' take share: 1w 36.9% | 2w 22.4% | 3w 64.9% | 4-8w 64.5% | 9+ 61.5%.
Rules (<=3 ref words only; script /tmp/gate_short_lines.py; "new ids" = currently-unsolved lines flipped):
  A accent-fold + strict gate: +214 ids / 911 takes / proxy-FA 2.2%
  B2 abbrev(dr,doki->doktor)+1-char prefix/suffix+one extra <=4-char token: +372 / 1736 / 2.9%
  C interjection-only both sides: +115 / 427 / 2.1%
  D CER<=0.34 if hyp contains longest ref word (ed<=1): +713 / 4750 / 14.9% -> REJECT (too loose)
  E1 folded char edit<=2: +1173 / 7288 / 22.8% -> REJECT
  E2 folded char CER<=0.25 AND word WER<=0.5: +564 / 3852 / 2.6%
REC = A|B2|C|E2: +811 ids (2470->1659), 4949 takes, proxy-FA 7.4% (471/6359); ok share 1w 48.3, 2w 60.2, 3w 68.9. Conservative ALT A|E2: +634 ids (->1836), 3.9%.
proxy-FA = rule accepts a strict-bad <=3w take with stored metric >=0.8; NOT audio-verified (on 1-2w this often means ASR mishearing of a correct take, so 7.4% overestimates). 15 of 60 random REC flips (ref | heard):
  MEDIC-0518 hahaha oktoberfest | haaaaaaa októberfest ; SPY-0675 undorít engem | pandórit engem ; SPY-0486 védjünk együtt | védszük együtt
  HEAVY-1081 védjetek engem | végyetek engem ; SCOUT-0621 aheh | a ; WHEAT-0216 na szevasz | na sővasz
  SOLDI-0953 mérnök kilőve | mernök kilöve ; SPY-0756 micsoda ostobaság | amicsoda ostobaság ; ENGIN-0627 hááá | ja
  ADMIN-0052 harcoljanak most | harkolyanok most ; SOLDI-0299 öngh | öng ; MERAS-0378 babmo bibrundó | babmo bibrandó
  SPY-0401 felderítő kém | felderítő kim ; MEDIC-0353 cseréljünk schnell | cseréljünk snell ; HEAVY-0856 golyóálló vagyok | goyoló vagyok
RECOMMENDED rule (only when 1<=ref_words<=3; fold = NFD, drop combining marks):
  ok if A or B2 or C or E2, where
  A  = strict_gate(fold(ref), fold(hyp))
  B2 = normalise dr/doki->doktor then token sequences equal, OR differ by one extra <=4-char leading/trailing token, OR one pair where shorter(len>=2) is a prefix/suffix of longer with 1-char diff
  C  = every token on both sides is an interjection (jaj, ah, hehe, mm, ...)
  E2 = char_edit(concat(fold_tokens))/len(ref_chars) <= 0.25 AND word_wer <= 0.5
Unverified: no audio listen; proxy-FA not human-judged; V1 2083 not reproduced (2470 here); rules not applied to run/tts_verify.py.
