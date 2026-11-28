# STATE (2026-11-28 ~05:00 CET)

**HANDOFF: `agent/HANDOFF.md` (read first): the review-wave loop, dashboard semantics, gotchas, next steps.**

## 2026-11-28 05:00: 4 beszélő VÉGLEGES, 3 GPU-hullám készen (unattended runner)
- **Véglegesítve (zárolva)**: bombinomicon **59** (4 új a újrahallgatás után), blutarch **99**, mann_brothers **28** (mind), wheatley **228** (16 új re-approved).
- **BOMBI r1 hullám 03:59:54-kor TELJESSEN lefutott** (plan→f5→d3→select→rvc→record, mind a 7 klip): owner 04:17-kor újrahallgatta az ÚJ take-eket → 4 elfogadva (0009/0010/0018/0048), 3 újra elutasítva (0051 „2x", 0052, 0058 „2x") -> **r2** friss seedekkel (f5 s45-48 + d3 a64-66, mindkét motor mind a 3-ra).
- **BLUTA r1**: 33 elutasít (első review, mind drama3). `also_f5` = 14 hurló/vékony (ratio≥1.6 vagy low<0.02; 0035 explicit „2x", 0104 4.28x).
- **WHEAT r4**: 3 elutasít (0215/0216/0218, generikus „újra kell generálni") -> drama3; `also_f5` mind a 3-ra (0215/0218 hurló, 0216 eredeti „f5 fallback" kérés).
- **Runner (unattended) KÉSZ**: `/tmp/run_waves.sh` — GPU szabadulását várja (≤15 perc), majd sorban: bombinomicon r2 → blutarch r1 → wheatley r4 (`APPLY_ONLY_IDS` fájlok a /tmp-ben, `also_f5` a `state/review/fix_work/`-ban), log `/tmp/waves.log`, jelző `/tmp/waves.done`, `trap EXIT` → `llm-control start`. Egy hullám hiba nem állítja meg a többit.
- **Owner, más terminálból**: `llm-control stop`, majd `setsid nohup bash /tmp/run_waves.sh >/tmp/waves.nohup 2>&1 &` (GPU ~40-80 perc).
- **MEDIC**: az owner épp review-zza (04:47-kor 91 verdict). Ha kész: finalize + r1 hullám, ugyanaz a minta.
- Hullámok után: sárga = újrahallgatás -> a LLM finalizál újra (csak a LLM finalizál).

## Kész eddig
- RVC-lánc: `state/to_rvc/FINISHED` (17 beszélő, hiba nincs). Heavy review lezárva (763 végleges).
- wheatley: 228 végleges (194 w1 + 7 keep_original + 11 + 16 r3 re-listen); r3 hullám 03:56:30-kor kész (19 fix).
- bombinomicon: 59 végleges; 1. kör hullám teljesen kész (fenti r2-re 3 maradt).
- Dashboard él (`./review.sh`, :8765); a `review.db`-t élőben olvassa, a finalize után újratöltéskor mutatja a lockokat (újraindítás nem kell).

## Owner döntések (érvényesek)
- RVC-kapu KI; a sweep MARAD. `RVC_LANES=1` (2 sáv = CUDA OOM). Egy GPU-lépés egyszerre; `nice -n 15`.
- Mastering / kódolás / telepítés CSAK owner jóváhagyással; a végső QA a legvégén, dashboardon.
- Véglegesítést csak a LLM csinálja (`run.apply_review finalize --speaker X`); elfogadott klipet soha nem érünk; az owner elutasítása ver a Whisper-kapunál.
- Qwen-szerver: a GPU-hullámhoz az owner állítja le (más terminálból); a runner újjaindítja.

## Gotcha-k
- `/tmp` rebooton törlődik: id-listák + runner újrakészítendő (a 3 hullámé most kész van).
- `APPLY_ONLY_IDS` = plan-félkorlát (plan ∩ ids): közben elfogadott klipet a hullám automatikusan kihagy.
- Kör-szintaxis: r1 = f5 s41-44 + d3 a61-63; r2 = s45-48 + a64-66; r3 = s49-52 + a67-69; r4 = s53-56 + a70-72. A `select` csak a saját kör jelöltjeit pontozza.
- A `select` WER>1 take-t is telepíthet, ha minden más hurl (bom 0051 r1: F5 duplikátum, WER 1.15) -> owner „2x" megjegyzés rövid take-nél = hurok; a javítás a friss seed.
- WHEAT-0231: ismétlődő Drama 3 OOM (r1, r3) -> ha újra elutasítják, F5-only fedés.
- `_takes/review/<stem>.rejected[_rN].wav` = az adott kör előtti telepített take; a `tts_verify`/`fallback_run` sorokat a `select` appolja.

## Következő lépések
1. Owner: `llm-control stop` → `/tmp/run_waves.sh` indítása. Utána: `/tmp/waves.log` tail + `finals-check` beszélőnként.
2. Owner újrahallgatja a sárgákat (bom 3, bluta 33, wheat 3) -> LLM: `finalize` az elfogadottakhoz; az újra elutasítottak -> következő kör (friss seedek).
3. Medic review kész -> finalize + r1 hullám (GPU, ugyanaz a minta).
4. Minden beszélő után: mastering → kódolás → telepítés (owner jóváhagyás), végső QA.

## Parancsok
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python`; Whisper/RVC: `rvc_env`; F5: `alt_tts_env`.
- Hullám kézzel (folytatható): `APPLY_ONLY_IDS=<ids> bash run/apply_review.sh <speaker> <round>`.
- Dashboard: http://127.0.0.1:8765/ ; RVC-állás: `python -m run.to_rvc_status`.
