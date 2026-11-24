# STATE (2026-11-24)

## Kész (commitolva, nincs push)
- 0.3 audio.cpp v0.9.6 (04a37f2) forrásból CUDA 13.5-tel építve, újraellenőrizve (cli --help rc=0, ldd 0 hiányzó lib);
  bootstrap és adapter pinelve (.so.13/.so.12 libek). `bootstrap --check`: már csak a GGUF hiányzik. README 0.3 = folyamatban.
- 0.4 RVC env, 0.5 voice-isolator (Apache-2.0, súly deklarálva a bootstrapben), 0.6 venv + requirements.txt
- I.3-I.5: `mapping/lines.py`, `mapping/nonspeech_rules.tsv`, `tests/test_lines.py` (e922d96).
  Újraellenőrizve: `python -m mapping.lines` rc=0 (12728 sor), `--check` rc=0, pytest 9 passed.
- Commitok: 7b851b9, 9e3cae7, 92a898f, e922d96 (main, még nem pusholt)

## Nyitott megállapítás (I.5)
- 677 `unknown` sor: a manifestben van, de nincs fordítási sora és szabály sem illik rá (demoman 114, heavy 89,
  engineer 75, pyro 70, soldier 68, medic 62, spy 47, scout 46, hhh 43, sniper 34, monoculus 20, merasmus 8).
  Példák: `demoman_gibberish08`, `eyeball_laugh02`, `*_painsharp03`, `scout_sf12_falling01`: valószínűleg nem-beszéd.
  Döntés kell: path_glob szabályok (pain/gibberish/laugh/falling -> rvc_only) vagy meghallgatás. A hhh/monoculus
  (43+20) nincs fordítási fájlban. Ez I.5 követő feladat, ne vedd késznek, amíg az `unknown` nem 0.

## Folyamatban
- 0.3 GGUF letöltés (25,6 GB): háttérfolyamat `run.bootstrap --download`, `.part` a `thirdparty/drama3-gguf/` alatt (~25%, ~4 MB/s).
  Ha leáll: `/data/project/tf2hu/thirdparty/venv/bin/python -m run.bootstrap --download` (Range-folytatás).
- Qwen-lease felszabadítva (nincs futó Qwen worker).

## Teendő
1. GGUF letöltés végén: `python -m run.bootstrap --check` rc=0 -> README 0.3 -> kész. (Hash/méret ellenőrzést a letöltő végzi.)
2. A Drama 3 tényleges futtatása (III.1) csak a GPU felszabadítása után.
3. I.5 `unknown` sorok szabályozása (fent). 4. Push (harness push), Serena memória.
5. Következő: II.1 (RVC tanítóadat), III.2 referencialista, P.1 pilot sorok. GPU-t a Qwen foglalja: GPU-s futtatáshoz owner-engedély kell.
