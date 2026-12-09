# dashboard-player-review-2 — review.html second round (read-only)

a fixed | :315,335,425-431,440 | per-clip lastByClip drives markLast and Space (resolved by data-v); markLast(root) keeps the glow after every renderCard/select — no English fallback after a re-render.
b fixed | :318-322 | pause logs first, then `setTimeout(!a.ended && a.paused -> currentTime=0)`; natural end (ended already true at pause) is not rewound, take switch / replay / ■-during-seek are (one tick later, so a fast re-play cancels it via a.paused).
c fixed | :110,415-418 | auto-accept only when `(c.takes||[]).length < 2`; single-take and old-style clips still mark played + accept, multi-take needs "Ez a jó" or ✓; played is still set by pick/✓/accept. Keys line is text-only, parses with no unclosed/mismatched tags.
d fixed | :243 | the filter keeps every UI-writable tag (the 3 CHIPS + `változat:` picks, incl. "angol maradjon" = keep_original) and only drops legacy tags such as "kiejtés / rossz szó", which run/apply_review.py TAG_ACTIONS ignores, so no wrong fix action; bodyOf() sees the same fault set the UI shows.
low | :243 | A legacy reject whose only reason was the dropped "kiejtés / rossz szó" loses its fault state: play a single-take clip to the end and it silently auto-accepts (multi-take clips unaffected, reason still in the history table). Acceptable migration or keep the tag until re-decided.
low | :70,421-422 | not in a-d, cosmetic: `.chip.c2` CSS is now unused; `spaceAction(auds, last)` still takes an unused `last` (fed `lastAudio`).
verify | `node -e "const h=...new Function(...)"` EXIT=0; grep `\b(lastPlayed|playAll|playNext|seq)\b` = 0 matches; keys line HTML clean (PY_EXIT=0).
