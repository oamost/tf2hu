# HANDOFF: emotion-tags-02 (tagreview-sniper-2-4)

Task: full-line review (tags + Drama3-safe wording + length fit) for chunks sniper_02, sniper_03, sniper_04.
Spec: agent/tasks/emotion-tags-02.md. Notes: agent/notes/tagreview-sniper-2-4.md (2 lines of extra findings below).
No git commit was made (spec forbids), only proposal files written.

## DONE (verified)
- `state/review/emotion/proposals/manual_full_sniper_02.tsv` — 72 changed lines (sniper_02, SNIPE-0254..0517).
- `state/review/emotion/proposals/manual_full_sniper_03.tsv` — 39 changed lines (sniper_03, SNIPE-0518..0768).
- Command run, exit 0, no SKIP for our names:
  `cd /project/tf2hu && /data/project/tf2hu/thirdparty/venv/bin/python -m run.emotion_tags apply --dry-run`
  tail: `proposals 4947 (invalid 0); translation rows 3218, lines rows 3218, changed ids 3218 (new wording 1571) (dry run)`

## REMAINS
- sniper_04 (SNIPE-0769..0902, 251 rows) NOT started: no proposal file yet.
- Then re-run the dry-run (must print no `SKIP manual_full_sniper_04`), then reply per spec:
  `<name>: <lines changed> (tags N, reworded N, shortened N)` + oddities, <=12 lines.

## Decisions / policy used (keep identical in sniper_04)
- Official class names stay: Mesterlövész, Gépágyús, Piró, Robbantós; "Kém" in "X egy Kém!" callouts. Medic stays "Doki"
  (Szanitéc measured p_correct 0.010, Doki 0.54 -> keep Doki). Only non-class words are reworded.
- Fixes applied: kapd->megvagy, mulya->tökfej, korcs->féreg, korcsok->patkányok (0.833), lealázva->"Ez dominálás" (dominálás 0.977),
  fene->ördögbe, szevasz->szia, piskóta->szia, gyanítom->sejtem, ints búcsút->búcsúzz, kémleld->nézd, pszt->pff,
  nyisszantás->vágás, sarlatán->kontár, okostojás->tudós, balra->bal felé, jobbra->jobb felé, gyerünk->nyomás/menjünk,
  engedjétek->hagyjátok át, lófráljatok->lógjatok, nyakad->fejed, mozdulj->maradj ott, tölts->töltést, nyamvadt dropped,
  bivalydögben->keményebb dögben, ifj 13%-words etc.
- Left alone on purpose (mishearing harmless / no natural synonym / already minimal): segítség+segíts (szegítség is intelligible),
  állsz (ászott; no short safe alternative), harc, perc, puhány, nyálas, menyét, sisakodból, járjon, fogd, kocsihoz, szólj, tolja, hátrál.
- Tempo: shortened only RÖVIDÍTENI (>=1.5x) lines where a natural shorter wording existed; one-word interjections untouched.
- Tags: added [shouting] on EN all-caps, [laughing]/[chuckling] on laughs, [frustrated] on "Gah!", unified duplicate
  high/low variants of the same line to one tag set.

## Next step (exact)
Read /data/project/tf2hu/state/review/emotion/chunks/sniper_04.tsv, review it with the same policy, write
state/review/emotion/proposals/manual_full_sniper_04.tsv (header `id\tnew_tts_text\tnew_hungarian\treason`), run the dry-run
above, then report.
