# STATE (2026-11-28 ~05:30 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 05:25: 3 GPU-hullám LEFUTT (unattended, rc=0, ~13 perc), Qwen újjaindulva
- **BOMBI r2 (3/3 telepítve)**: 0052 → d3_a65 (WER 0), 0058 → f5_s45 (WER 0.33), **0051 → f5_s45 WER 1.15 = UGYANAZ a duplikátum** (a 6 D3-atlét is mindegyik hurcol: a61-63 + a64-66). Ha ismét elutasítják: r3 (f5 s49-52 + d3 a67-69) + szövegváltozat (a sor mindkét motorra nyúlós).
- **BLUTA r1 (32/33 telepítve)**: **0063 NEM telepítve** (mind a 3 D3 hurcol, legjobb 1.91x) → az elutasított take maradt. Gyanús telepítések (owner figyelmébe): **0081 WER 2.14**, **0038 WER 1.00**, **0056 low=0.000** (vékony), 0084/0085 határ (WER 0.38/0.31). 0081 határeset: 1.52x + low 0.060 -> nem kapott F5-t; ha kell: r2-ben `also_f5`-ba.
- **WHEAT r4 (3/3 telepítve)**: 0215 → d3_a71 (WER 0), 0218 → d3_a70 (WER 0), **0216 → f5_s56 WER 1.00** (rossz verdicttel is telepítve: a 3 D3 a70-72 rosszabb).
- Minden fix sárga a dashboardon = újrahallgatás. Újra elutasítottak -> következő kör: **bombi r3** (s49-52 + a67-69), **bluta r2** (s45-48 + a64-66), **wheat r5** (s57-60 + a73-75). Runner: `/tmp/run_waves.sh` (lefutott, `/tmp/waves.done` + `/tmp/waves.log`), újabbakhoz újrakészíteni a /tmp fájlokat (reboot törli).

## 2026-11-28 05:00: 4 beszélő VÉGLEGES, 3 GPU-hullám készen (unattended runner)
- **Véglegesítve (zárolva)**: bombinomicon **59**, blutarch **99**, mann_brothers **28**, wheatley **228**.
- BOMBI r1 hullám 03:59:54-kor TELJESSEN lefutott; owner újrahallgatta → 4 elfogadva, 3 újra elutasítva -> r2 (lefutott, fent).

## MEDIC (owner épp review-zza)
- 05:25: **259 elfogad / 127 elutasít / 1 nyitott** (387 verdict). Ha kész: finalize + **r1 hullám** (f5 s41-44 a hurlókra + d3 a61-63), ugyanaz a minta, mint a többi.

## Kész eddig
- RVC-lánc: `state/to_rvc/FINISHED` (17 beszélő). Heavy review lezárva (763 végleges).
- Dashboard él (`./review.sh`, :8765, pid 11468); a `review.db`-t élőben olvassa.

## Owner döntések (érvényesek)
- RVC-kapu KI; a sweep MARAD. `RVC_LANES=1`. Egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering / kódolás / telepítés CSAK owner jóváhagyással; a végső QA a legvégén, dashboardon.
- Véglegesítést csak a LLM csinálja; elfogadott klipet soha nem érünk; az owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz az owner állítja le (más terminálból); a runner újjaindítja.

## Gotcha-k
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő.
- `APPLY_ONLY_IDS` = plan-félkorlát (plan ∩ ids): közben elfogadott klipet a hullám automatikusan kihagy.
- Kör-szintaxis: r1 = f5 s41-44 + d3 a61-63; r2 = s45-48 + a64-66; r3 = s49-52 + a67-69; r4 = s53-56 + a70-72; r5 = s57-60 + a73-75. A `select` csak a saját kör jelöltjeit pontozza.
- A `select` WER>1 take-t is telepíthet, ha minden másik hurl (bom 0051: F5 duplikátum WER 1.15, D3 hurkol) -> owner „2x" megjegyzés rövid take-nél = hurok.
- `install_blocked`: ha minden jelölt hurcol (0063), nem telepít; az elutasított take marad.
- WHEAT-0231: ismétlődő Drama 3 OOM (r1, r3) -> ha újra elutasítják, F5-only fedés.
- `_takes/review/<stem>.rejected[_rN].wav` = az adott kör előtti telepített take.

## Következő lépések
1. Owner: újrahallgatja a sárgákat (bom 3, bluta 32, wheat 3; 0063 nem változott). LLM: `finalize` az elfogadottakhoz; újra elutasítottak -> következő kör (friss seedek).
2. Medic review kész -> finalize + r1 hullám (GPU).
3. Minden beszélő után: mastering → kódolás → telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; Whisper/RVC: `rvc_env`; F5: `alt_tts_env`.
- Hullám kézzel (folytatható): `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ ; RVC-állás: `python -m run.to_rvc_status`.
