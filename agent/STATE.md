# STATE (2026-11-28 ~07:10 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 06:35: hullám LEFUTOTT (medic r1 + blutarch r3), rc=0
- Log `/tmp/wave_medic_r1.log`, marker `/tmp/wave_medic_r1.done` (06:35:22); a runner a Qwen-t újra elindította.
- **medic r1:** 76 D3-fix telepítve (a61–63, a 21 hurokosból F5 s41–44 segédel: 6 F5-nyertes take),
  4 retext alkalmazva (0065 „doktor”, 0156 „Doki!”, 0157 „Dokiiiiii!”, 0173 „doki” → `translation/medic.tsv` commit).
- **BLUTA-0104:** minden D3 hurcolt → **F5 s49 nyert** (wer 0.71, low 0.206→0.084 RVC után). 1 fix.
- **MEDIC-0288:** MIND a 7 jelölt hurcolt (best ratio 2.70) → `install_blocked`, a régi (elutasított) take maradt,
  **fix-sor NINCS** → a dashboardon PIROS, nem sárga: az owner újrahallgató-listájában NEM jelenik meg, külön kell neki jelenti.
- 17 telepített take `verdict=bad` (WER≥0.33); WER≥1: 0020, 0036, 0077 (1.5), 0234, 0310, 0542 — ezeknél különösen figyelmesen hallgatni.
- Hullám után rebuild: `python -m mapping.lines` → 0 sor diff, `--check: OK` (stale-talan).

## 2026-11-28 06:25: hullám ELKÉSZÜLT az indításhoz
- **medic r1:** 77 regen → D3 a61–63, a 21 hurokos/vékony közülük +F5 s41–44 (`fix_work/medic.r1.also_f5.txt`);
  4 retext. Id-lista: `/tmp/medic_r1_ids.txt`.
- **87 keep_original LEZÁRVA a hullám előtt** (owner: az angol eredeti a végleges): `keep` + `finalize` lefutott a hullám indulása előtt,
  EN-tag + rule=copy a lines.tsv-ben, `mapping/keep_original.tsv` +87 (commit `ad8f127`).
- **blutarch r3:** BLUTA-0104: D3 a67–69 + F5 s49–52. Id: `/tmp/blutarch_r3_ids.txt`.

## 2026-11-28 06:10: medic + blutarch re-review feldolgozva
- **medic 364/528 VÉGLEGES** (0158: elütött reject → elfogadni). **blutarch 131/132 VÉGLEGES** (r2: 8 fix + 0116 r1-es take).
- `classify()`: „tartsuk meg” is keep_original most (`run/apply_review.py`) — MEDIC-0572 miatt.

## [EN] tag a keep_original klippeken (2026-11-28)
- A tiszta angol maradandó klipek `[EN]` taggal jelölve a dashboardon. A tag a `keep_original.tsv` tagadója:
  `mapping/lines.py build()` hozzáadja; `run/apply_review.py step_keep` azonnal is (lines.tsv).
- 201 sor jelölt: 114 retroaktív (107 heavy + 7 wheatley) + 87 medic. Teszt: `tests/test_lines.py`.

## Kész eddig
- Finals: blutarch 131, bombinomicon 62, heavy 763, mann_brothers 28, **medic 451** (364 accept + 87 keep_original), wheatley 231.
- Dashboard: **77 sárga** (76 medic + BLUTA-0104) + 1 piros (MEDIC-0288). Owner újrahallgat → LLM finalize.
- Dashboard él (:8765). Tesztek: 319 passed.

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.

## Gotcha-k
- `install_blocked` (minden jelölt hurl): fix-sor NINCS → a klip PIROS marad, a sárga listából kiesik → KÜLÖN jelezni az ownernek!
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő (medic r2: `/tmp/medic_r1_ids.txt` mintája szerint, s45-48+a64-66).
- `APPLY_ONLY_IDS` a d3/f5 lépésekre szűkít; a keep lépés MIND a keep_original-t feldolgozza.
- Kör-szintaxis: r2=s45-48+a64-66; r3=s49-52+a67-69 (foglalva); r4=s53-56+a70-72; r5=s57-60+a73-75.
- A `select` WER>1 take-t is telepíthet, ha minden más hurl; „2x” megjegyzés = hurok.
- `_takes/review/<stem>.rejected[_rN].wav` = adott kör előtti take.

## Következő lépések
1. Owner: 77 sárga újrahallgatása + MEDIC-0288 döntése (régi take újra vagy r2 = s45-48+a64-66).
2. Owner riportja után: LLM `finalize --speaker medic` / `blutarch` + `finals-check`; a maradt rejectek → r2 hullám.
3. Minden beszélő után: mastering -> kódolás -> telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; UI-teszt: `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers thirdparty/pw_env/bin/python`.
- Hullám kézzel: `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ ; RVC-állás: `python -m run.to_rvc_status`.
