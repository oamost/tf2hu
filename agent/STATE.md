# STATE (2026-12-17 ~10:50 CET)

## RELEASE v0.95 folyamatban (owner, 2026-12-17)
- **Baseline VÉGLEGES: gain 1.80, bass +9.4 dB @ 110 Hz, limiter 0.97, echo az 5 beszélőn** (`mapping/gen2_baseline.json`). Minden véglegesített klipre, a derived MvM-re is. A játékban lévő preview-csomag még az 1.75/9.2 (hash ccb497eb8cb1ab16).
- **Derive fut:** `./v3.sh derive` (pid 2787233, 2 434 klip / 81 köteg; 10:47: 68/81 köteg, 2 055 klip; ~46 s/köteg). Automatikus jóváhagyás (`automatikus` címke).
- **Háttérlánc** (`scratchpad/derive_then_release2.sh`, pid 2927414): derive vége -> ellenőrzés -> `finalize_v3 --all` (+`--check`) -> `preview_finals --build --boost --echo --jobs 3 --out $DATA/pack` -> 7z `$DATA/release/tf2hu-magyar-szinkron-v0.95.7z` (jelszó nélkül, `.sha256`, `TELEPITES.txt`, `VERZIO.txt`) -> `docs/render_status.py`. `mapping/release.json`: 0.95, készítő Teket Dávid.
- **Extra köteg lánc** (pid 2964050): a fenti után a csomag + 26 RVC-modell -> `tf2hu-teljes-v0.95.7z.001…` (1,9 GB-os kötetek) + `MODELLEK.txt` + `.sha256`.
- A release NINCS telepítve a játékba (csak build); 2. fázis (602 klip, `kész` a README-ben) és U1 szünetel. Ellenőrzés a végén: `scratchpad/verify_all.sh`.

## 2026-12-17 - README átdolgozás (külső olvasóknak), folyamatábra + review diagram
- **Kész és pusholva (`5c9b0e1`):** `docs/pipeline.mmd` 13 csomópontos, keskeny (878x5876 px, volt 1624x6958) folyamatábra, `docs/render_pipeline.py` (nodeSpacing 18, rankSpacing 34, font 16px, line-height 1.45); új `docs/review.mmd` + `docs/img/review.png` (1130x2094) az emberi review folyamatáról; `docs/CODE-MAP.md`, `docs/ENVIRONMENT.md` frissítve (gpu.sh, teljes path, audeering + wav2vec2 XLSR-53 hu).
- **Worker fut (DeepSeek, coverage-sections, `ses_d7c9aaeafffeis7dy70nJyncqB`):** `docs/render_status.py` új generált blokkok `:modes` (játékmód-lefedettség tábla) + `:english` (miért maradt angolul tábla); `README.md` TOC 2-3. pont + új szakaszok a diagramok után; a review kép a pipeline kép alatt; `docs/STATUS.md` ugyanazok; generált `docs/english-clips.tsv`. **Amíg fut: README.md, docs/STATUS.md, docs/render_status.py, status.svg nem szerkeszthető.**
- Meglévő (uncommitted, a workeré): README linkek (GitHub Releases, NexusMods, modellek HF URL-ek), mvm „kész" státusz, docs-fixes.
- Kész `agent/reports/{docs-fixes,readme-links,mvm-done,pipeline-layout}.md`.
- GitHub About beállítva (`gh repo edit oamost/tf2hu`: leírás, homepage releases, 14 topic; a repó PRIVATE).

## 2026-12-17 - review lezárva: finals 9 358, R2 kész, 2. gen preview = baseline
- 6. owner-hullám lezárva; finals 9 358 (7 598 magyar + 1 760 angolul marad); `reject_v3 --all`: üres. R1 61/61, R2 24/24 (118 klip); U1 szünetel (36/43); v3 2. fázis szünetel.
- Preview 2. gen telepítve 08:50 (7 598 klip, hash ccb497eb8cb1ab16, generation 2), az 1.75/9.2 baseline-nal; utána baseline 1.80/9.4.
- `docs/REVIEW.md`, `docs/STATUS.md`, `docs/DECISIONS.md` friss; tesztek 872 passed.

## 2026-12-14..15 - dashboard, javító körök (részletek: `git log -p agent/STATE.md`)
- Review v2 dashboard: „Elutasitott (open)" nézet, páros lejátszó, kördiagramok, sticky fejléc, javítási kérés űrlap (`fix_requests`), `reject_v3.py` + `--all --check`.
- R1 (`v3r1`, 61 köteg, 1 194 klip, 29 szóváltozat + tagek) és R2 (`v3r2`, 24 köteg, 118 klip) kész; U1 (`v3u1`, 36/43 köteg) szünetel; 2. fázis saját szövegű MvM 35 köteg (944 klip) szünetel.
- Owner szabályok: 3. fázis (`./v3.sh derive`) csak 0 nyitott elutasításnál; enyhe visszhang a végső anyagon (5 beszélő); RVC kapu OFF (`RVC_GATE=1`).

## Szabályok (owner)
- GPU: egyszerre egy pipeline lépés; a játékban lévő preview kicserélése/telepítés csak owner jóváhagyással; `./gpu.sh pause|resume`, `./review.sh start|stop` csak owner szavára.
- A 2. fázis (saját szövegű MvM) kész; a derived MvM (3. fázis) fut.
- Release: 7z jelszó nélkül + `TELEPITES.txt` + `.sha256`; licence CC BY-NC-SA 4.0; credits a README végén; GitHub Releases + NexusMods link a letöltéseknél.
- Workerek: Qwen down; DeepSeek elérhető; Claude budget RED. Egy subagent osztályonként (Qwen/DeepSeek/Claude) machine-wide.
