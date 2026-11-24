# STATE (2026-11-24)

## Kész (commitolva, nincs push)
- 0.4 RVC env (`thirdparty/rvc`, `rvc_env`), 0.5 voice-isolator (Apache-2.0, súly deklarálva a bootstrapben), 0.6 venv + requirements.txt
- Commitok: 7b851b9, 9e3cae7 (main, még nem pusholt)

## Folyamatban
- I.3-I.5: impl-local (Qwen) -> `mapping/lines.py`, `mapping/nonspeech_rules.tsv`, `tests/test_lines.py`.
  Spec: agent/tasks/i3-lines.md, jelentés: agent/reports/i3-lines.md. Qwen lease: `tf2hu:i3a7` (heartbeat/release!).
- 0.3 audio.cpp forrásfordítás CUDA 13.5-tel: impl-free -> `thirdparty/audio.cpp-drama3/`, `audio.cpp-bin/runtime/`.
  Spec: agent/tasks/0.3-audiocpp-build.md, jelentés: agent/reports/0.3-audiocpp-build.md.
- 0.3 GGUF letöltés (25,6 GB): háttérfolyamat `run.bootstrap --download`, `.part` fájl a `thirdparty/drama3-gguf/` alatt (~21%, 3,8 MB/s).
  Ha a session kilép és a folyamat leáll: `python -m run.bootstrap --download` (Range-folytatás a .part-ból).

## Teendő a workerek után
1. Átvétel: lines.py acceptance újrafuttatása (venv python), README I.3-I.5 -> kész; `qwen-lease release tf2hu:i3a7`.
2. A build jelentés alapján `run/bootstrap.py` DECLARED_ARTIFACTS frissítése (cli/server/spec hash, libek .so.13), `bootstrap --check` rc=0 a GGUF után, README 0.3 -> kész.
3. Adapter/binding: `drama3_binding.env` és `drama3_adapter` lib-nevek (.so.12 -> a ténylegesek) ellenőrzése.
4. Push (harness push), Serena memória.
5. Következő: II.1 (RVC tanítóadat), III.2 referencialista, P.1 pilot sorok. A GPU-t a Qwen foglalja: Drama 3/RVC futtatáshoz owner-engedély kell a Qwen leállítására.
