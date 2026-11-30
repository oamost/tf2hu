# STATE (2026-11-29 ~04:40 CET)

**HANDOFF: `agent/HANDOFF.md` (read first). A REVIEW-SZÜNETEL, amíg az owner a preview modot teszteli.**

## 2026-11-30 ~06:10: GPU AZ ENYÉM (owner: a végén jön review-zni; minden lépést én csinálok)
- v7 TELEPÍTVE (klipenként EN +3 dB cél, median +2,4 dB; régi → `out/preview/installed_backup_v5`).
- Hangmagasság: a sweep pyin-je oktávot tévedett (heavy EN 238 Hz pyin vs reális). `run/pitch_plan.py` (RMVPE) → új pitch beírva `state/rvc_params/*.json` (.prev megmaradt): heavy 4→0, medic 4→−2, pyro 4→−2, demoman 4→1, engineer 4→6, soldier −4→−2, scout 4→2 … Pilot rendben.
- **FUT: `run/gpu_chain.sh`** (`/tmp/gpu_chain.log`, jelzők `state/gpu_chain/`): converted→`converted_v1` (hardlink), RVC minden beszélőre új pitch-csel → izolátor mindre → preview_master final/-ból (src_v8, FROM_FINAL) → pakk v8 + telepítés → mérések + review_ready. FUTÓ SZKRIPTET NE SZERKESZD.
- Utána `run/after_chain.sh` (vár, majd `run/asr_prescan.py`: duplázás + angol beszéd + friss 2 ASR átirat → word_flags).
- Majd (a sor-felülvizsgálat beírása után): `run/bulk_regen.sh` = changed_ids + F5-klipek + prescan-találatok → apply_review.sh (3 változat, mind pipeline-on) → pakk v9 + telepítés + mérések.
- Kiejtési szótár: `run/d3_lexicon.py` → `state/review/d3_pronunciation.tsv` (8024 szó, P(helyes)); a sor-átnézés `risk` oszlopa ebből jön.
## 2026-11-30 ~05:50: SOR-FELÜLVIZSGÁLAT (érzelem-tagek + Drama 3-barát szavak, egy menetben) (owner: a preview ~65 %-ban hozza az eredeti érzelmét)
- 12 006 sorból csak 8 tag nélküli → a gond a gyenge/egyetlen tag. `run/emotion_cues.py` (fut) méri az EN eredeti csúcs-hangerejét és dallamát a HU-hoz képest → `state/review/emotion_cues.tsv`.
- `run/emotion_tags.py prep|apply` (chunkok → LLM-javaslatok `state/review/emotion/proposals/` → tts_text tagek + `changed_ids.txt`). Spec: `agent/tasks/emotion-tags-01.md` (glosszárium a magyar TF2 wikiből, mondatközi tagek, kockázatos szavak átírása: szanitéc→doki, harminc másodperc→fél perc); impl-free indítás automatizálva 06:35-re. Owner: preview build egy darabig nem kell (v7 az utolsó). A változott sorok új Drama 3 take-et kérnek (GPU, 3 változat/klip).
## 2026-11-30 ~07:30: DASHBOARD működés + 3 változat (owner)
- Kijelöléskor auto-lejátszás (EN → HU vagy EN → A → B → C); Space = következő klip; végigszólt + nincs jelölés = rendben (módosítható). Hibagombok a v1 leggyakoribb hibái szerint (maradjon angol, újragenerálás, kiejtés, vékony, duplázott, torz, érthetetlen, angolos, érzelemszegény, levágott szóvég, lassú). Kör lezárása (finalize) csak az owner „xy kész” jelzésére.
- Javításkor mindhárom Drama 3 változat végigmegy a pipeline-on: apply_review `candidates` (RVC → izolátor → preview mastering, `review_candidates/`, `out/preview/candidates/`, `state/review/candidates.json`, GPU) → dashboard A/B/C + „Ez a jó” (`változat:X` tag) → `choose` lépés telepíti. Második hiba → `reword` kapu (LLM 3 szóváltozat).
- Mérők: hangerő (eredeti = baseline, cél +3 dB), vékonyság (`voice_metrics.tsv`, 1223 jelzés, két jel együtt), „⚠ szó” (628: kockázatos szó, levágott szóvég, angolos betű s→sz/gy→g/c→cs).
## 2026-11-30 ~06:30: DASHBOARD = v1 kinézet + v2 kérések (owner: az új v2 felület nem kellett)
- review.html: a régi felület; csak EN (eredeti, baseline) + HU (pakk) lejátszó; Space = EN→HU, ↑/↓; csak hibát jelöl (okok + Érzelemszegény), végigszólt = rendben; „⚠ szó”, „vékony?” jelvény; hangerő-mérő (eredeti vs magyar, cél +3 dB); hangszín (félhang, mélyhang-arány); beszélő-idők; készültség; F5 rejtve; gépi angol-javaslatok: státusz-szűrő „EN · Gépi javaslat”.
- Owner: hangerő baseline = az eredeti sor → preview v7 = klipenként EN LUFS +3 dB (`out/preview/run_v7.sh`, a végén atomikus csere + `src_current` → src_v7). Telepítés a játék bezárása után.
- `run/voice_metrics.py` (rvc_env) → `state/review/voice_metrics.tsv` (fut). Hibás klip javítása már most 3 seeddel (apply_review attempts 61+3(N-1)..).
## 2026-11-30 ~05:40: REVIEW v2 DASHBOARD KÉSZ (magam csináltam; Qwen tilos itt, DeepSeek limit)
- `review.html` v2: kompakt sorok, Space = EN→HU, ↑/↓, végigszólt + nincs jelölés = rendben (auto accept), „Hibás” + okok, „Érzelemszegény”, Részletek összecsukva, beszélő-fejléc (EN/HU/meghallgatott idő), F5-klipek rejtve, gépi angol-javaslatok összecsukott blokkban. HU = preview pakk (v6), EN = `out/preview/review_en` (szintezett; háttérben épül), HU-hossz `out/preview/src_current` (→ src_v6).
- Backend: `listens2` tábla, `/api/listen`, `/api/listen-sums`, `/api/ready` (`run/review_ready.py` → `state/review/ready.json`, `pitch_offsets.json`). Python: `common/tts_lexicon.py` + `mapping/tts_lexicon.tsv` (30 jelölt), `run/word_flags.py` (545 klip), apply_review tag-alapú, F5 kivezetve.
- Minden beszélő „készül” (izolátor, pitch, F5-csere = GPU). Utána: preview_master `--src final` → `src_current` + `FROM_FINAL` jelző → review_ready.
## 2026-11-30 ~02:40: REVIEW v2 INDUL (owner)
- **Review-állapot RESETELVE** (mentés: `state/backup_review_reset_20261130_0226/review.db`); a keep-angol szabályok (lines.tsv rule=copy) maradtak.
- Terv + checklist (20 pont): `agent/tasks/review-v2-plan.md`; dashboard spec: `review-v2-dashboard.md` → MÉG NINCS ELINDÍTVA (DeepSeek limit, owner: ebben a sessionben Qwen tilos); két részre bontandó (A: Python, B: dashboard). F5 megszűnik; D3-hibák alternatív szavakkal.
- Izolátor CPU-n 27,5 s/klip (~90 óra) → GPU-sor. Preview v6 kész (median −9,7 LUFS, check 0 hiba), TELEPÍTÉS a játék bezárása után.
## 2026-11-30 ~01:30: KIEJTÉS-SZÓTÁR TERV + PREVIEW v6
- Owner: kicsit hangosabb kell → v6 (TARGET −9 LUFS) épül háttérben (`out/preview/run_v6.sh`, régi pakk → `_v5`); TELEPÍTÉS CSAK HA A JÁTÉK NEM FUT (owner játszik).
- Szóvégi „c” csak 27 %-ban jó (k/cs/g), őrtorony 21 %, francba 35 %, férgek 36 %. Terv: `mapping/tts_lexicon.tsv` + dashboard „⚠ szó” jelzés = `agent/tasks/word-lexicon-01.md` (impl-free, DeepSeek-cooldown miatt automatizálva 02:45-re), GPU A/B: `gpu-next.md` 2b.
## 2026-11-30: REVIEW-ELEMZÉS + ELŐKÉSZÍTÉS (CPU; GPU másik sessioné)
- Gépi „maradjon angol” javaslat: `apply_review suggest-keep --speaker X --apply` (nonspeech vagy tiszta indulatszó, ja/hé/hahó/na/puff kivéve; pontosság a 5580 döntésen 93 %). Alkalmazva 9 zsoldos még nem ítélt klipjeire: **621 klip**, `fixes.status='suggested'`, dashboardon SÁRGA, angol szól; nem véglegesül magától; elutasítva → `revert-keep` lépés (apply_review.sh) visszaállítja magyarra. Mentés: `state/backup_suggest_keep_*`.
- Vékony hang: a sweep 13/17 beszélőnél +4 félhangot (clamp) választott; heavy +10 st magasabb az EN-nél. A/B minták: `out/preview/thin_ab/`. GPU-sor: `agent/tasks/gpu-next.md`.
## 2026-11-30 ~00:50: PREVIEW v5 TELEPÍTVE (owner kérésére)
- Owner: v3 halk + egyenetlen, robbanás mellett hallható legyen, kis basszus. Mérés: robbanás I −7,5 / Mmax −2,4 LUFS; EN hang I −12,6 / Mmax −10,4.
- `run/preview_master.py` v5: MINDEN klip (keep-angol is) PRE −18 → azonos 2 fokozatú kompresszor → fix −10 LUFS (iterált gain+limiter, −1 dBTP); +3 dB basszuspolc (200 Hz), +2 dB presence (3,2 kHz), 60 Hz HP; tempó+beszélő-EQ mint v3.
- Eredmény: LUFS median −10,4 (p5 −11,1 / p95 −10,1), 103 klip < −11,5; pakk 12727 fájl, `--check` 0 hiba (copy-sorok `out/preview/lines_v4.tsv`-ben tts-re címkézve, hogy a szintezett változat kerüljön be).
- Telepítve: `/game/.../tf/custom/tf2hu_hungarian_vo` (diff -rq azonos); a régi telepített v3 → `out/preview/installed_backup_v3`. Visszaállítás: mappacsere.
## 2026-11-29: PREVIEW v3 (CPU, owner: hangerő+tempó = angol, nem halk/lassú)
- Ok: v2 (csak LUFS-gain) a limiternél megakadt (10 473 klip limitelt, 3813 > 1 dB-lel halkabb), mert az angol brickwall-limitált, a HU crest-faktora nagyobb.
- `run/preview_master.py` (GPU nélkül): acompressor + iterált gain/limiter → EN LUFS +1 dB; tempó min 1,05×, cél az EN mmag 95 %-a, max 1,35× (rubberband R3); beszélőnkénti EQ-görbe (EN/HU hosszú spektrum, −3..+6 dB) a vékony hangokra. Kimenet `out/preview/src_v3`, tábla `out/preview/v3_table.tsv`.
- Pakk: `out/preview/tf2hu_hungarian_vo` (v3; régi: `_v2_loud`, `_v1`), `--check` 12727 fájl, 0 hiba. 100-as minta: LUFS-eltérés median +0,3 dB, hossz-arány median 0,95. 2303 klip a 1,35× plafonon (még hosszabb az angolnál), 258 klip > 1 dB-lel halkabb (csúcsos, limiter-kötött).
- Nyitott (GPU-s ablak): a vékony hangok valódi javítása RVC-újrakonverzióval; ENGIN-0483 hiányzik; 5 csendes take.
## 2026-11-29 06:1x: PREVIEW HANGERŐ (owner kérésére)
- Owner: a preview klipek halkak → **klipenkénti LUFS-match az angol eredetihez** (a copy-sorok byte-azonosan maradnak, ők a referencia). Szabvány = a mastering (VI.1) gain-szakasza: ebur128, ±24 dB clamp, `alimiter`, −1 dBTP true-peak plafon (`pipeline/mastering.py` `master_clip` 325–337 tükre).
- **Kész:** `out/preview/src_matched/` (11 867 take → 11 860 fájl; a 7 különbség = scout mp3+wav duplikátpárok, ugyanazon take). Gain: median **+2,40 dB** (p10 −0,1 / p90 +5,2; min −16,9 / max +24 clamp), limiter 10 473-on. Match után |HU−EN LUFS| median 0,6 dB; 100-klipes minta: 0,5 dB, minden peak ≤ −1,0 dBTP. Szkript: `out/preview/match_loudness.py`, tábla: `out/preview/matched_gains.tsv`.
- **Új pakk:** `out/preview/tf2hu_hungarian_vo` (hangosított; régi v1 → `tf2hu_hungarian_vo_v1`). Build: `encode_final --src-root out/preview/src_matched --pack-root out/preview/tf2hu_hungarian_vo_loud --state out/preview/state_loud` → rows 12728, produced 12727, missing 1; `--check` → 0 problems (`build_loud.log`, `check_loud.log`).
- **Owner:** az eredeti `cp -a` paranccsal újra kell másolni a pakkot.
- **ÚJ hibajegyzék (6 sor: csendes/angol a játékban):** 5 gyakorlatilag csendes take (sikertelen TTS: SCOUT-0676, SCOUT-1081 [azonos mondat MVM+stock], SCOUT-0534, MEDIC-0416, MERAS-0128) + ENGIN-0483 (hiányzik). GPU-s ablakban: D3 retry vagy F5 → utána `src_matched` újratervezése + pakk újrakódolása.
- README: „Hangereő”-tanulság bejegyezve (a végső build ne hagyja ki a loudness-matchet); + 2 faktikus állapotjavítás (RVC kész 17/17).

## 2026-11-29 04:4x: PREVIEW MOD BUILD (owner kérésére)
- **Cél:** telepíthető modpakk, ami MINDEN sor jelenlegi legjobb take-jét tartalmazza (végleges + nem-végleges + keep-angol). Forrás: `converted/` (= amit a dashboard lejátszik = amit a review-ozott).
- **Korlát:** írás CSAK `/data/project/tf2hu/out/preview/` alá (másolással); /game-ba az owner másol.
- **Build:** `python -m pipeline.encode_final --all --src-root converted --input-root input --pack-root out/preview/tf2hu_hungarian_vo --lines state/lines.tsv --state out/preview/state --jobs 12` → log `out/preview/build.log`.
- **Egyetlen hiányzó take: ENGIN-0483** (mvm autobuildingteleporter02, „Teleport épül.” 1.25s): D3 5× failed („ended before producing an audio frame”), TTS és konvert sincs, review.db-ben se verdict. A preview-ban hiányzik → az 1 MVM-klip angolul szól (stock fallback). GPU-s szabad ablakban javítandó (D3 retry vagy F5).
- **Telepítés (owner):** `cp -a out/preview/tf2hu_hungarian_vo "/game/Steam/steamapps/common/Team Fortress 2/tf/custom/"` → loose-file override, stock fájlok épek, eltávolítás = mappa törlése.

## 2026-11-29 03:27–04:12: WAVE 8 LEFUTOTT (rc=0, 45 perc)
- **Recorded fixes:** eng r5 14, spy r7 9, sold r4 60, pauling r3 18, demoman r1 100, admin r1 87 (288 össz).
- **Új install_blocked 5 (PIROS, régi take):** SOLDI-0035 (2.02), SOLDI-0100 (2.66), SOLDI-1021 (1.69), SOLDI-1058 (2.44), DEMOM-0912 (1.94).
- A 3 wave-7 blocked soldier (SOLDI-0903/1114/1227) MEGJAVULT → újra review-ban (f5 commenttel).
- **Wave-8 review (owner):** stability watch ALL STABLE. Pending rejects: eng 10 (9 f5 + ENGIN-0736 „Magyar RVC-zett”), spy 8 f5, sold 44 (26 d3 + 15 f5 + 3 keep), pauling 3 f5, demoman 133 (112 keep + 21 d3), admin 72 (57 d3 + 15 f5). Medic/pyro/redmond 0.

## OWNER ÚJ SZABÁLYA (2026-11-29, végső)
- **Explicit „f5” comment → CSAK F5, soha Drama 3** („amikor explicit odairom hogy f5 akkor ténylegesen f5-el kell”). A régi „f5 fallback = D3 fő + F5 fallback” értelmezés és az `APPLY_ALSO_D3` mechanizmus ELHÁGYANDÓ.
- **Root cause (bizonyított):** `run/apply_review.py`: `also_d3_ids()` (243–251) + `drama3_items()` (254–261) a f5-os id-ket D3-ben is futtatta; rossz docstring. Wave-8-ban 41 id-en használtam (APPLY_ALSO_D3) — de a wave-8 41 f5-os klipjának MIND a take-je F5 lett (fixes.detail: „motor: F5-TTS fallback”); a D3-take-s panasz a korábbi körökre visszavezethető.
- **Kijavítás (tennivaló, review folytatásakor):** docstring átírása; `fix_work/{engineer.r5,spy.r7,pauling.r3}.also_d3.txt` törlése; wave-9 runner NÉLKÜL APPLY_ALSO_D3; e sor + HANDOFF + Serena memory `review_wave_workflow` javítása (most hiba van bennük).

## WAVE 9 DRAFT (felfüggesztve, a preview után)
- 6 section ~155 synth + 115 keep: eng r6 (10: 9 f5 + 1 d3), spy r8 (8 f5), sold r5 (41: 26 d3 + 15 f5 + also_f5: 0035/0100/1021/1058), pauling r4 (3 f5), demoman r2 (21 d3 + also_f5: 0912), admin r2 (72: 57 d3 + 15 f5). **Sehol APPLY_ALSO_D3.**
- Élő kérdések: ADMIN-0161 („2x hallani, holott 1x kellene” → regen), ENGIN-0736 („Magyar RVC-zett”), DEMOM-0094 („gyerünk” helyett „rajta”), DEMOM-0847 / ADMIN-0201 („angolt hallok” → retext vagy regen?), DEMOM-0842 (reject + „Magyar RVC-zett elfogadva” → szándék?).
- Keeps (112 demoman + 3 sold) már telepítve; owner accept-je után finalize.

## Következő
1. Owner: a HANGOSÍTOTT pakkot újrakopialja (`cp -a out/preview/tf2hu_hungarian_vo ".../tf/custom/"`) → hangerő-teszt.
2. Owner preview-teszt → jelez, ha kész a review folytatása.
3. Review folytatás: f5-szabály kijavítása (fent) → wave 9 indítása (owner) → LLM finalize (a 3 wave-7 blocked soldier f5-ös commentjeivel: F5-only).
4. GPU-s szabad ablak: a 6 csendes/hiányzó sor javítása (ENGIN-0483 + 5 csendes take, fent) → `src_matched` + pakk újrakódolása.

## Owner döntések (érvényesek)
- RVC-kapu KI; sweep MARAD; `RVC_LANES=1`; egy GPU-lépés egyszerre; `nice -n 15`; GPU-t nem osztunk meg Qwen-nel jóváhagyás nélkül.
- Mastering/kódolás/telepítés CSAK owner jóváhagyással; végső QA a legvégén; véglegesítést csak a LLM.
- Qwen-szerver: GPU-hullámhoz owner állítja le; a runner újraindítja.
- Terminológia: partedli→szalvéta, pocket→zsebes, roamer→járőr, szanitéc→doki, Doktor→Doki, „le”→„lent”, lealáz*→szégyenít*, pauling: Szanitéc→Doktor, soldier: férgek→kukacok (agyféreg→agykukac), égethetsz→perzselhetsz, őrtorony→gépőrtorony, demoman: francba→rossebbe, őrtorony→őrgépágyú.
- f5 comment → F5-only (↑); „drama3-al/ban” = D3-only; install_blocked → következő hullám D3+F5 (also_f5).

## Gotcha-k
- `install_blocked` (minden jelölt loop): ÚJ fix-sor NINCS, régi marad → a klip PIROS, külön jelezni.
- `select` log: „installed N” work-id skip-eket is számol; a tényleges = „recorded M fixes”.
- Owner közben review-zik → finalize/keep ELŐTT újra számolni a verdicteket (stabilitási watch).
- `/tmp` reboot után törlődik: id-listák + runner review.db + `fix_work/*.plan.json`-ból újra építendők.
- keep_original.tsv: 714 DATA-sor + 187 NS-üres id; a `keep` step idempotens.
- Zsh: `set -- "$var"` NEM szórja a stringet — explicit paraméterek.
- `encode_final --state` a pack.tsv-t ODAPÍRJA (preview: out/preview/state); `--lines`-et mindig explicit adni.
