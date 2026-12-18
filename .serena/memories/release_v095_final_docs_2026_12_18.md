# Release v0.95 final state and docs (2026-12-18)

- Release v0.95 is finished and published: GitHub release tag `release` (name `tf2hu_mod`, 8 assets), NexusMods + YouTube by owner, final package installed in game as `tf2hu_hungarian_vo` (10 008 files); nothing is running, only U1 paused and tasks 8-9 todo.
- Finals 11 768 = 10 008 accepted (7 321 normal + 2 687 MvM) + 1 760 English stays; derive 2 410 derived / 158 skipped / 24 missing / 0 failed.
- Coverage rule in docs/render_status.py: only speech + rule=tts rows count; all modes 100.0% (10 008/10 008). The 602 unproduced MvM tts rows are classified as English stays reason `no_audio` ("Nincs magyar felvétele (MvM sor)"); 182 derived rows without a pair are `no_pair`. English stays total 2 720 (nonspeech 1083, owner_reject 380, owner_keep 357, machine_keep 116, no_pair 182, no_audio 602); english-clips.tsv has 2720 data rows.
- status.svg legend: Magyar szinkron / MvM magyar szinkron / Angolul marad (sfx); center shows Σ 11 768. Credits section in README is small grey (<sub><span style="color: gray">).
- Pipeline diagram compacted to 532x1570 (removed italic reasons from nodes; statuses all KÉSZ), review diagram 565x1047; render_pipeline.py default scale 1.0. Tests: 872 passed.
