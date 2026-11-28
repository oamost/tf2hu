tf2hu speech_overrides (2026-11-28, mapping/speech_overrides.tsv + mapping/lines.py)
- Miért: a nonspeech_rules.tsv nevetés-regex hamisan rvc_only-t adott valódi beszédsoroknak (SPY-0354/0551) -> soha nem szintetizalodtak.
- Mechanizmus: owner-fail-safe override-fajl (format: keep_original.tsv: path\tspeaker\tid\tnote) kerosa rule=tts-re (cat=speech).
- Elobresord: keep_original ver a speech_override-on (ha egy path mindketten szerepel, az angol eredeti marad).
- Stale-detekcio: input_hashes a ket override-fajlt is hash-ezi; build bejelenti typo-s path-et (unknown speech override paths).
- D3 angol sor nelkul (missing_english -> use_reference=False) is szintetizal: a hangot az RVC adja vissza.
- Ellenorzes: python -m mapping.lines --check; pytest tests/ (324). Python: /data/project/tf2hu/thirdparty/venv/bin/python.