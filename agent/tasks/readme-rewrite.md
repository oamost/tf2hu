# readme-rewrite — README.md frissítése (2026-12-17)

Goal: a /project/tf2hu/README.md frissítése úgy, hogy pontosan tükrözze a 2026-12-17-es állapotot és emberi olvasónak világos legyen.
Csak a README.md-t módosítsd (a repo többi fájljához ne nyúlj). Tartsd meg a 13 szakaszt és a tartalomjegyzéket (anchorok változatlanok).

## Ellenőrzött tények (2026-12-17)
- lines.tsv 12 728 sor: rule tts 11 172, copy 1 526, rvc_only 30; category speech 11 645, nonspeech 1 083.
- Terv (state/v3/plan.json): 286 köteg, 8 680 köteg-sor, 8 580 egyedi klip = 251 1. fázisú köteg (7 636 egyedi; a 4 régi
  fix-* köteg 100 dupla id-t tartalmaz a MERAS/MB körből) + 35 MvM köteg (944 klip).
- 1. fázis: 251/251 köteg kész (7 736 sor). 2. fázis: 14/35 köteg / 342/944 klip kész, 15 köteg indult (scout-mvm-001 félig), SZÜNETEL.
- R1: 61/61 köteg, 1 194/1 194 klip, stage done. R2: 24/24 köteg, 118/118 klip, stage done (08:39). U1: 36/43 köteg, 633/710 klip, SZÜNETEL (00:42).
- Review: finals 9 358 = accepted 7 598 + keep_original 1 760; rejects 0; verdiktek 7 598 accept + 380 reject (mind keep_original,
  „angol maradjon”); candidates.json 7 978 klip. A 20 egykori nyitott elutasítás javítva és elfogadva.
- Preview (2. generáció): build.json generation 2, filter volume=1.75,bass=g=9.2:f=110:w=0.7,alimiter=limit=0.97:level=disabled,
  echo 5 beszélő (administrator, blutarch, bombinomicon, mann_brothers, redmond), 7 598 klip, build 08:49:49, telepítve 08:50:01,
  hash ccb497eb8cb1ab16; boosted 7 598 WAV.
- BASELINE-VÁLTÁS (owner, 2026-12-17): a legutóbbi preview-ben alkalmazott paraméterek az ÚJ 2. generációs baseline, mert jobb lett:
  gain 1.75, bass 9.2 dB @ 110 Hz, limiter 0.97, echo 5 beszélőn (aecho=0.85:0.9:75|150:0.28|0.14). A régi baseline (1.40 / 8.0 dB,
  2026-12-15) felülírva; mapping/gen2_baseline.json frissítve (1.75 / 9.2), mapping/gen2_next_build.json TÖRLÖVE (beolvadt a baseline-ba);
  gen2_effects.json (echo) változatlan. Ne írd, hogy „nem baseline-váltás”.
- Tesztek: 872 passed (pytest -q tests, 2026-12-17). Lemez: df -h /data = 142 GB szabad (75% használt).
- Ábra: docs/pipeline.mmd + docs/img/pipeline.png már friss (benne a 2. generáció paraméterei); render: docs/render_pipeline.py.

## Teendők a README.md-ben
1. Dióhéjban (6–15. sor): rövid, nem ismétlődő felsorolás: 0 nyitott elutasítás; 9 358 végleges (7 598 + 1 760); a játékban a 2. generációs
   preview (7 598 klip, hash, paraméterek); kész: 1. fázis, R1, R2, U1 szöveg, szerzői szöveg, kiejtési szótár, dashboard;
   szünetel / owner szavára: U1 render (36/43), 2. fázis (14/35), 3. fázis ./v3.sh derive (2 592 sor; a 0 nyitott elutasítás feltétele
   teljesül, de csak explicit utasításra indul), végleges kódolás + telepítés (owner jóváhagyás).
2. §1 folyamatábra alatti táblázat: státuszok frissítése + preview sor (2. generáció: gain 1.75, bass 9.2 dB @110 Hz, echo 5 beszélőn,
   limiter 0.97); R2 kész; U1 szünetel (36/43); 2. fázis 14/35 szünetel; 3. fázis: feltétel teljesül, owner szavára indul.
3. §2 Státusz mátrix: cseréld ki az Összkép és a Beszélőnként táblát az agent/reports/readme-matrix.md tábláival (2026-12-17, read-only
   újraszámolva); frissítsd a forrás/frissesség bekezdést és a lemez sort (142 GB).
4. §3: a frissesség-dátum maradjon 2026-12-14 (nem mértünk újra); a pw_env sor említse a docs/render_pipeline.py-t.
5. §4.1: 3. fázis: a feltétel teljesül (0 nyitott), de indítás csak az owner szavára.
6. §4.7: pontosítsd a jelenlegi telepített csomagot (2. generáció, 7 598/7 598, 0 kihagyott, hash, időpont), a build parancsot
   (--build --boost --echo --gain 1.75 --bass-db 9.2 --jobs 3) és hogy ezek a paraméterek 2026-12-17 óta az ÚJ baseline (owner).
7. §6: az U1 sor (36/43 köteg, 633/710 klip, szünetel 00:42) és az R2 szöveg kész (100/100) friss; a TTS 15 take / R1 22 take marad.
8. §7.5: rövidítsd és aktualizáld: R1 kész, R2 KÉSZ (24/24, 118/118, utolsóként ENGIN-0275 változat:E, SPY-0480 változat:A), U1 szünetel;
   a 6. hullám részletei rövidebben (a hosszú take-felsorolások elhagyhatók). Számok egyezzenek a §2 táblával.
9. §8 Parancsok: pontosítsd (preview --build --boost --echo [--gain] [--bass-db] [--jobs], --install|--status|--remove;
   ./repair.sh status --round r1|r2|u1; ./v3.sh derive; ./v3.sh pause; ábra render a docs/render_pipeline.py-val; 872 teszt).
   A gyökérfájlok listája legyen teljes: README.md, AGENTS.md, rebuild.sh, review.sh, review.html, v3.sh, repair.sh, gpu.sh (legacy queue).
10. §9 Adatelrendezés: preview/ sor (finals + build.json, boosted), state/repair/{r1,r2,u1} elemei (allowed_words.txt, max_rate.txt,
    PARTIAL/PAUSE), state/v3/autopilot.json, lemez-sor frissítése.
11. §10 Kód-térkép: egészítsd ki a tényleges modulokkal (ls run pipeline mapping common docs; csak létező fájlokat írj): pl. run/v3_derive*.py,
    run/repair_check.py, run/repair_u_select.py, run/pron_refresh.py, run/repair_two_voice.py, run/boost_finals.py, docs/render_pipeline.py.
12. §11 Feladatok: frissítsd a státuszokat a fenti tényekre; add hozzá a 2. generációs preview build+install sort (kész, 2026-12-17).
13. §13 Dokumentáció: add hozzá: docs/REPAIR-R1-AUTHORING.md, docs/AUDIT-2026-12-08.md, docs/pron_v3/, docs/superpowers/, docs/render_pipeline.py.
14. Nyelvhelyesség: rövid, egyértelmű magyar mondatok; a számok formázása egységes (9 358, 7 598). Ne maradjon ellentmondás.

## Commit + jelentés
- git add README.md && git commit -m "docs: rewrite README for 2026-12-17 state (finals 9358, preview gen 2, 0 open rejects)" —
  CSAK a README.md-t stage-eld (a módosított docs/pipeline.mmd, docs/img/pipeline.png, docs/render_pipeline.py és az untracked agent/ fájlok
  nem a tiéd, ne nyúlj hozzájuk). Ne push-olj.
- Jelentés: agent/reports/readme-rewrite.md (<= 20 sor). Notes: agent/notes/readme-rewrite.md. Kövesd az 5c szabályt.
