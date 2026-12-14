# Dashboard: "Elutasitott (open)" view, pair player, pies (2026-12-14)

`run/reject_v3.py` classifies the owner's rejected clips into a `rejects` table in state/review/review.db: same
semantics as `run/finalize_v3` (`--speaker`, `--all`, `--dry-run`, `--check` verifies the recorded SHA-256),
idempotent, `--all` prunes rows whose verdict is no longer `reject`. It never runs by itself: the owner signals
(`python -m run.reject_v3 --all`). `finalize_v3` deletes the rejects row of a clip it finalizes; the C#
`ReviewStore.Save` deletes it when the new verdict is not `reject` (finals still throw 409 first). Both sides
create the table themselves (`run.finalize_v3.REJECTS_DDL`, the same DDL in ReviewStore's constructor).

review.html: the speaker dropdown has two read-only entries, `__locked__` (Végleges) and `__rejects__`
(Elutasitott (open), right under it); classified rejects are filtered out of the normal list. Both views prepend
`.charts` (SVG donut via `pie`/`chartCard`/`speakerSlices`: finals = magyar take vs angol marad + per speaker,
rejects = per speaker) and `.pair`, a random English->Hungarian pair player (hidden `#pairAudio`, `pairShow`/
`pairPlay`, "Automatikus folytatás" persisted as localStorage `tf2hu_pair_auto`, keep_original clips skipped).
`roView()` is the single read-only predicate; `pairReset()` runs on every filter change.

Gotcha: a `const` helper used by the initial `load()` must be declared before it in the file - a missing
`roView` const showed up as "Betöltési hiba: roView is not defined" and an empty page.

Verification recipe: build a temp data root with symlinks to the real dirs + a copy of review.db, classify it with
`run.reject_v3 --all --db ...`, start a second instance (`TF2HU_DATA=... TF2HU_DASHBOARD_URL=http://127.0.0.1:8799`;
the URL comes from TF2HU_DASHBOARD_URL, not ASPNETCORE_URLS), drive it with Playwright
(`thirdparty/pw_env`, `PLAYWRIGHT_BROWSERS_PATH=thirdparty/pw_browsers`, `--autoplay-policy=no-user-gesture-required`).
Never `pkill -f` with the pattern in the same command line (it killed my own shell, rc 143) - kill by PID.
