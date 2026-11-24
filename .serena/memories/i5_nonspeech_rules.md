tf2hu I.5 nem-beszéd szabályok (2026-11-24)
- mapping/nonspeech_rules.tsv pattern_type: speaker > path_glob > hungarian_regex; ÚJ: path_glob_untranslated (csak fordítás nélküli fájlokra).
- Gotcha: sima path_glob felülírja a fordított sort is (a *laugh* glob 255 valódi beszédsort nem-beszéddé tett); ezért kell az untranslated típus.
- Ellenőrzés mindig: speech szám változatlan (11669), pytest tests/ (10), python -m mapping.lines --check.
- Maradt 166 unknown (valószínűleg beszéd fordítás nélkül, főleg hhh/pyro taunt/demoman/monoculus): fordítás vagy meghallgatás kell, I.5 addig folyamatban.
- Python: /data/project/tf2hu/thirdparty/venv/bin/python. GPU-t a helyi Qwen foglalja (VRAM ~23,9/24,5 GB).