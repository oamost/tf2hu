# STATE (2026-11-28 ~06:25 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 06:25: hullám ELKÉSZÜLT az indításhoz (medic r1 + blutarch r3)
- **Indítás — más terminálból:** `llm-control stop` → `setsid nohup bash /tmp/run_wave_medic_r1.sh >/tmp/wave_medic_r1.nohup 2>&1 &`
  (log `/tmp/wave_medic_r1.log`, marker `/tmp/wave_medic_r1.done`, végén `llm-control start`. Becsült ~40–50 p.)
- **medic r1:** 77 regen → D3 a61–63, a 21 hurokos/vékony közülük +F5 s41–44 (`fix_work/medic.r1.also_f5.txt`);
  4 retext (`fix_work/medic.r1.text_overrides.tsv`: 0065 „doktor”, 0156 „Doki!”, 0157 „Dokiiiiii!”, 0173 „doki”). Id-lista: `/tmp/medic_r1_ids.txt`.
- **87 keep_original már LEZÁRVA a hullám előtt** (owner: az angol eredeti a végleges): `keep` + `finalize` lefutott (06:35),
  EN-tag + rule=copy a lines.tsv-ben, `mapping/keep_original.tsv` +87 (commit `ad8f127`). A hullám keep lépése no-op.
- **blutarch r3:** 1 klip (BLUTA-0104, „2x hangzik el”): D3 a67–69 + F5 s49–52 (D3 mindkét korban hurcolt). Id: `/tmp/blutarch_r3_ids.txt`, also_f5: `fix_work/blutarch.r3.also_f5.txt`.
- Hullám után: 77+1 sárga + 87 EN-tágú zöld (keep) → owner újrahallgat → LLM finalize. Commitelni a hullám után: `translation/medic.tsv` (retext), `mapping/keep_original.tsv` (+87 sor), majd `python -m mapping.lines --check`-t rebuildtel tisztázni (stale a meta, l. gotcha).

## 2026-11-28 06:10: medic + blutarch re-review feldolgozva
- **medic 364/528 VÉGLEGES** (363 + 0158: az owner elütötte a rejectet, elfogadni → visszaállítva, finalizálva). finals-check 0.
- **blutarch 131/132 VÉGLEGES** (r2: 8 fix elfogadva + 0116 az r1-es take-jével). 0104 elutasítva („2x hangzik el”) → r3.
- `classify()`: „tartsuk meg” is keep_original most (`run/apply_review.py`, teszt: `tests/test_apply_review.py`) — MEDIC-0572 miatt.

## [EN] tag a keep_original klippeken (2026-11-28)
- A tiszta angol maradandó klipek `[EN]` taggal jelölve a dashboardon. A tag a `keep_original.tsv` tagadója:
  `mapping/lines.py build()` hozzáadja a tags oszlophoz; `run/apply_review.py step_keep` azonnal is (lines.tsv), a hullám futásakor.
- Retroaktívan: 114 meglévő sor (107 heavy + 7 wheatley) jelölve; a 87 medic-et a hullám jelöli. Teszt: `tests/test_lines.py`.

## Kész eddig
- Finals: blutarch 131, bombinomicon 62, heavy 763, mann_brothers 28, **medic 451** (364 accept + 87 keep_original), wheatley 231.
- 528 medic klipből 77 marad javításra (a hullámban), 451 végleges.
- Dashboard él (:8765); Playwright chromium telepítve (`thirdparty/pw_browsers`) -> UI tényleges böngészőben ellenőrizhető.
- Tesztek: 319 passed.

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.

## Gotcha-k
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő (most a medic r1 + bluta r3-é van).
- `APPLY_ONLY_IDS` a d3/f5 lépésekre szűkít; a keep lépés MIND a keep_original-t feldolgozza.
- Kör-szintaxis: r1=f5 s41-44+d3 a61-63; r2=s45-48+a64-66; r3=s49-52+a67-69; r4=s53-56+a70-72; r5=s57-60+a73-75.
- `install_blocked`: minden jelölt hurcol -> nem telepít (bluta 0104 r2: 2.24x, r1: 1.91x).
- `state/lines.tsv` a meta szerint STALE (wheatley/heavy retextek után nem rebuildelve) — a hullám után rebuild: `python -m mapping.lines` (az [EN] tag és a rule=copy is azóta a build része).
- A `select` WER>1 take-t is telepíthet, ha minden más hurl; „2x” megjegyzés = hurok.
- `_takes/review/<stem>.rejected[_rN].wav` = adott kör előtti take.

## Következő lépések
1. Owner: `llm-control stop` -> `/tmp/run_wave_medic_r1.sh`. Hullám után: 78 sárga -> owner újrahallgat -> LLM finalize.
2. Ha bluta 0104 ismét elutasítva: r4 (s53-56 + a70-72) — az már csak 1 F5-take-es esély.
3. Minden beszélő után: mastering -> kódolás -> telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; UI-teszt: `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers thirdparty/pw_env/bin/python`.
- Hullám kézzel: `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ ; RVC-állás: `python -m run.to_rvc_status`.
