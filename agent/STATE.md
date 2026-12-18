# STATE (2026-12-18 ~08:30 CET)

## RELEASE v0.95 KÉSZ (owner, 2026-12-17) – semmi sem fut
- **Baseline VÉGLEGES: gain 1.80, bass +9.4 dB @ 110 Hz, limiter 0.97, echo az 5 beszélőn** (`mapping/gen2_baseline.json`). A játékban lévő csomag (v0.95) már ezzel készült.
- **Finals 11 768:** 10 008 elfogadott magyar (7 321 normál + 2 687 MvM) + 1 760 angolul marad; 0 nyitott elutasítás.
- **Derive kész:** 2 410 származtatott sor, skipped 158, missing 24, failed 0, 81/81 köteg (`state/v3/derive_report.json`).
- **Release build kész:** `$DATA/pack` 10 008 fájl, hash `ad2af73c5e1f55d6`, generation 2. `$DATA/release/`: `tf2hu-magyar-szinkron-v0.95.7z` + `.sha256` + `TELEPITES.txt`; `tf2hu-teljes-v0.95.7z.001–.003` + `.sha256` + `MODELLEK.txt` (26 RVC-modell). 7z teszt + sha256 OK.
- **Telepítve a játékba:** csak `tf2hu_hungarian_vo` (10 008 fájl); a preview overlay törölve. Másolat `~/Downloads` alatt (8 fájl, sha256 OK).
- **Közzététel:** GitHub release tag `release` (név `tf2hu_mod`, 2026-12-17 14:17Z) mind a 8 asset feltöltve; NexusMods feltöltés és YouTube videó az owner részéről kész. GitHub About beállítva.
- **U1 jövőbeli frissítés jelölt** (36/43 köteg); a feladatlista 8–9. pontja todo. Más nincs folyamatban.

## Dokumentáció (2026-12-17..18)
- README/STATUS végleges: Állapot + Feladatok minden release-sor kész; nincs „folyamatban"/próba-csomag szöveg.
- `docs/render_status.py`: lefedettség csak a magyarul megszólaló (`speech` + `rule=tts`) sorokat számolja; minden mód 100,0 % (10 008/10 008). Az angolul maradók: 2 720 (nonspeech 1 083, owner_reject 380, owner_keep 357, machine_keep 116, no_pair 182, no_audio 602 – utóbbiak a magyar felvétel nélküli MvM sorok). `docs/english-clips.tsv` 2 720 sor + fejléc.
- `docs/img/status.svg`: legenda `Magyar szinkron` / `MvM magyar szinkron` / `Angolul marad (sfx)`, középen `Σ 11 768`.
- README „Készítők és licenc" szakasz small-grey (`<sub><span style="color: gray">`).
- `docs/pipeline.mmd` + `docs/img/pipeline.png` (532×1570, tömör, minden node KÉSZ; `56970c8`); `docs/review.mmd` + `review.png` (565×1047).
- Tesztek: 872 passed (`python -m pytest -q tests`).

## Korábbi mérföldkövek (rövid)
- 2026-12-17: review 6. hullám zárva, R1/R2 kész, 2. generációs preview -> baseline 1.80/9.4; release lánc és derive lefutott.
- 2026-12-14..15: R1 61 köteg (1 194 klip), R2 24 köteg (118 klip); dashboard review v2; U1 jövőbeli frissítés jelölt.
- Szabályok: egy GPU-s lépés; `./gpu.sh pause|resume`, `./review.sh start` csak owner szavára; worker-ek: Qwen down, DeepSeek elérhető, Claude budget RED; class-onként max 1 subagent.
