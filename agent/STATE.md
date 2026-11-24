# STATE (2026-11-24)

## Kész (commitolva)
- 0.1-0.6 mind kész. 0.3: audio.cpp v0.9.6 (CUDA 13.5) + Drama 3 GGUF (25,6 GB) letöltve;
  `python -m run.bootstrap --check` rc=0, minden artefaktum hash-ellenőrzött (újraellenőrizve).
- I.1-I.4 kész. I.3-I.5: `mapping/lines.py`, `mapping/nonspeech_rules.tsv`, `tests/test_lines.py` (10 teszt zöld).
- I.5 szabályok: új `path_glob_untranslated` típus (csak fordítás NÉLKÜLI fájlokra, a fordított sort sosem írja felül).
  Nem-beszéd: pain/laugh/falling/scared/snore/negativevocalization -> rvc_only; taunt foley (nuke, coffee, xray, lounge,
  buyalife, ambulance, clap, motorcycle) -> copy. Eredmény: speech 11669 (változatlan), nonspeech 893, unknown 166.

## Nyitott (I.5, README: folyamatban)
- 166 `unknown` sor, valószínűleg valódi beszéd fordítás nélkül: hhh 39 (sword_idle/hit, knight_*), pyro 36 (taunt_*),
  demoman 16, monoculus 16 (eyeball_mad), heavy 12 (domination09, specialcompleted11), sniper 11, scout 9, merasmus 8,
  medic 6, spy 6, soldier 5, administrator 1, engineer 1. Kell: meghallgatás vagy fordítás (translation/*.tsv bővítése),
  a hhh/monoculus nincs fordítási fájlban. Addig I.5 nem kész.

## Teendő
1. I.5 `unknown` 166 sor (fent), döntés az owner-rel: fordítás pótlása vs. rvc_only/copy besorolás.
2. III.1 Drama 3 tényleges futtatása: GPU kell, de a helyi Qwen foglalja (~23,9/24,5 GB VRAM). Owner-engedély kell a Qwen leállításához.
3. Következő GPU nélküli: II.1 (RVC tanítóadat), III.2 (referencialista), P.1 (pilot sorok).
