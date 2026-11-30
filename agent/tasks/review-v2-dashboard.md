# review-v2-dashboard: fast human-QA review dashboard (CPU only)

Notes file: agent/notes/review-v2-dashboard.md (your memory; max 40 lines). Read AGENTS.md and agent/tasks/review-v2-plan.md.
Repo /project/tf2hu, .NET 10 backend `dashboard/`, single-file front end `review.html` (textContent only, no innerHTML).
Never touch the owner's real `state/review/review.db` in tests (temp TF2HU_DATA, own port, Playwright in thirdparty/pw_env).
Never restart the owner's running server; `./review.sh build` is fine. Commit small; never push. Supersedes the dashboard
part of word-lexicon-01 (do sections 1-2 of that spec too: lexicon + word_flags, then show them here).

## What the owner wants
Review every clip again (state was reset), fast: flag only the faulty ones; a clip played to the end and not flagged passes.

## Layout
- Speaker tabs/select. Header per speaker: total EN seconds, total HU seconds, listened seconds (sum of played audio),
  counts passed / flagged / unheard / fixed-relisten, readiness badge from `state/review/ready.json`
  ({speaker: {ready: bool, reason: str}}; missing file or speaker = "készül", list still viewable but greyed).
- Compact rows (one line each: id, HU text, short EN text, status dot, ⚠ szó badge). One FOCUSED row; the list scrolls
  to keep it visible. Space = play EN original, then the HU clip, of the focused row; ArrowDown/ArrowUp = next/prev;
  after HU ends, focus stays (owner flags or moves on). Buttons on the focused row: "Hibás" (opens reason chips:
  kiejtés, levágott szóvég, duplázott mondat, angolul/angolos, torz/zajos, vékony hang, rossz szöveg, egyéb + optional
  comment), "Érzelemszegény" (separate toggle), "Visszavon". No other shortcuts.
- Details collapsed per row ("Részletek"): engine, ASR transcripts, WER, lexicon words + what the ASR heard, fix history.
- Hidden: rule=copy rows. Exception: rows whose note in mapping/keep_original.tsv starts with "machine suggestion" go to a
  collapsed "Gépi: angol marad (N)" block at the bottom of the speaker: plays EN only, button "Legyen magyar".
- Rows of clips whose current take is F5 (engine f5) are hidden with a counter "N klip cserére vár (F5 → Drama 3)".

## Audio
- HU = the newest preview pack file `$TF2HU_DATA/out/preview/tf2hu_hungarian_vo/<path>` (1:1 with the game);
  EN = `$TF2HU_DATA/out/preview/review_en/<path minus ext>.wav` when present (levelled reference), else input/<path>.
  Add both as variants in CatalogService; the UI uses only these two.

## Data (ReviewStore, existing tables; add one)
- Pass: POST verdict accept with tags [] when HU played to the end and the row has no flag (auto, no click).
- Flag: verdict reject, tags = reason chips (+ "érzelemszegény"), comment free text. Emotion-only flag: verdict reject,
  tags ["érzelemszegény"]. "Visszavon" = verdict open.
- New table listens2(clip_id, speaker, which TEXT CHECK(which IN ('en','hu')), seconds REAL, at TEXT): the UI posts the
  played seconds when playback ends/stops; header sums it. Endpoint POST /api/listen.
- "Legyen magyar" = verdict reject with tags ["magyar legyen"].

## apply_review mapping (run/apply_review.py)
- classify from tags first: "érzelemszegény" -> drama3_tags; "magyar legyen" -> revert_keep; any other reason -> drama3;
  F5 is abolished: remove the f5 step from run/apply_review.sh and never return "f5" from classify.
- suggested_keeps(): read the machine suggestions from mapping/keep_original.tsv notes ("machine suggestion") instead of
  the fixes table (fixes was emptied by the reset). Update tests.

## Acceptance
pytest (all pass), `./review.sh build` rc=0, a Playwright test on a temp copy: Space plays EN then HU, playing to the end
auto-passes, flag + reasons saved, header seconds update, copy rows hidden, suggestion block visible.
Report <= 25 lines: agent/reports/review-v2-dashboard.md (commands, exit codes, output tails).
