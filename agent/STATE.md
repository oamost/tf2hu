# STATE (2026-11-28 ~05:55 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 05:55: blutarch re-review lezárva: 122/132 VÉGLEGES, r2 kész (10, D3-only)
- Owner újrahallgatta az r1 32 fixét: **23 elfogadva** (közöttük a 0063 eredeti take!) → finalizálva (blutarch **122**, finals-check 0). **10 elutasítva → r2**, mind D3-only (a64–66), F5 NEM: 8 explicit „drama3-al kell újragenerálni” (r1-ben F5-take nyert, azt elutasították), 2 generikus (0080 1.55x, 0081 1.30x — hurok-küszöb alatti).
- **Runner KÉSZ**: `/tmp/run_wave_bluta_r2.sh` (GPU-várakozás ≤15 p, blutarch ROUND=2, `APPLY_ONLY_IDS=/tmp/blutarch_r2_ids.txt`, log `/tmp/wave_bluta_r2.log`, marker `/tmp/wave_bluta_r2.done`, `trap EXIT` → `llm-control start`). Plan ellenőrizve: drama3 10.
- Owner: `llm-control stop` → `setsid nohup bash /tmp/run_wave_bluta_r2.sh >/tmp/wave_bluta_r2.nohup 2>&1 &`. Utána: 10 sárga -> újrahallgatás.
- **Dashboard-hiba javítva**: az `fStatus` szűrő alapértelmezése „Még nem értékelt” volt -> újraterheléskor az értékelt klipek (sárga/piros/kék) rejtve maradtak (ezért volt üres a blutarch lista). Most **alapból „Mind”** (Playwright-vel ellenőrizve: 10 piros látszik). Régi tabban: elavult adat (Újratöltés) + a localStorage-ba mentett szűrő felülírhatja az új alapértelmezést.

## 2026-11-28 05:25: 3 GPU-hullám lefutott (bom r2, bluta r1, wheat r4), azóta mind VÉGLEGES
- **bombinomicon 62/62** (a 3 r2-t 05:29-kor elfogadta, köztük a 0051 F5-duplikátum — owner füle ver a WER-nél), **wheatley 231/231** (a 3 r4-t elfogadta).
- bluta r1: 32/33 telepítve (0063-nél minden jelölt hurcolt -> nem változott, az owner aztán elfogadta az eredetit).

## MEDIC (owner épp review-zza)
- 05:47-kor **306 elfogadott** (még nincs finalizálva). Ha kész: finalize + **r1 hullám** (f5 s41-44 a hurlókra + d3 a61-63), hurok-mérés a 127+ elutasítotttake-en előbb.

## Kész eddig
- RVC-lánc: `state/to_rvc/FINISHED` (17 beszélő). Heavy: 763 végleges. mann_brothers: 28 végleges.
- Dashboard él (:8765); Playwright chromium telepítve (`thirdparty/pw_browsers`) -> UI tényleges böngészőben ellenőrizhető.

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén.
- Véglegesítést csak a LLM; elfogadott klipet soha nem érünk; owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: GPU-hullámhoz owner állítja le (más terminálból); a runner újjaindítja.

## Gotcha-k
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő (most a bluta r2-é van).
- `APPLY_ONLY_IDS` = plan-félkorlát; közben elfogadott klipet a hullám kihagy.
- Kör-szintaxis: r1=f5 s41-44+d3 a61-63; r2=s45-48+a64-66; r3=s49-52+a67-69; r4=s53-56+a70-72; r5=s57-60+a73-75.
- A `select` WER>1 take-t is telepíthet, ha minden más hurl; „2x” megjegyzés rövid take-nél = hurok.
- `install_blocked`: minden jelölt hurcol -> nem telepít (0063 r1).
- WHEAT-0231: ismétlődő D3 OOM -> F5-only fedés, ha újra kell.
- `_takes/review/<stem>.rejected[_rN].wav` = adott kör előtti take.

## Következő lépések
1. Owner: `llm-control stop` -> blutarch r2 runner. Hullám után: 10 sárga -> LLM finalize az elfogadottakhoz; újra elutasítottak -> r3 (s49-52 + a67-69).
2. Medic review kész -> finalize + r1 hullám (GPU).
3. Minden beszélő után: mastering -> kódolás -> telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; UI-teszt: `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers thirdparty/pw_env/bin/python`.
- Hullám kézzel: `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ ; RVC-állás: `python -m run.to_rvc_status`.
