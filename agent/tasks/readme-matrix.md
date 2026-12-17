# readme-matrix: recompute the README status matrix

Goal: recompute the README "Státusz mátrix" numbers (overall + per speaker) from the live data,
read-only, and write the result as markdown tables to `agent/reports/readme-matrix.md`.

Context:
- Repo: /project/tf2hu. Data root: `/data/project/tf2hu` (see `common/paths.py`, `STATE` = `/data/project/tf2hu/state`).
- Python: `/data/project/tf2hu/thirdparty/venv/bin/python` (run from repo root, nice -n 19, no GPU).
- Old tables are README.md lines 61-112 (stale 2026-12-15 numbers). README column definitions:
  - Beszélő / Sor: from `state/lines.tsv`.
  - Angolul marad: `rule=copy` rows.
  - Gyártott klip: mastered clip present in `state/review/candidates.json` OR in a repair round candidate file
    (`state/repair/r1/candidates.json`? check; `state/repair/u1/candidates.json`; R2 candidates; also read
    `$STATE/repair/active.json`). A clip replaced by a repair round counts once (latest state).
  - Zárolt: `finals` row with source `accepted` in `state/review/review.db` (9 358 finals = 7 598 accepted + 1 760 keep_original).
  - Elutasítva: open rejects in `rejects` table of review.db (currently 0).
  - Nem hallgatott: produced clip with no verdict in review.db `verdicts` (not final, not rejected).
  - Hátralévő TTS: clips in `state/v3/plan.json` with no produced clip yet (2nd phase MvM 14/35 done).
  - Származtatott: the 2 592 derived MvM rows (`<speaker>-mvmdup-*`) not in the plan.
- Inspect the actual JSON/TSV/SQLite shapes first; do NOT modify any data file. Read-only SQLite (`mode=ro`).

Deliverable `agent/reports/readme-matrix.md` (<= 45 lines):
1. Overall table (Mutató | Érték) with the current numbers: lines total, copy rows, plan batches/clips,
   produced, locked accepted, open rejects, unheard, plan left, derived, finals total, keep_original finals.
2. Per-speaker table with the same columns as README lines 79-102, plus TOTAL row, sorted like README
   (administrator, blutarch, bombinomicon, bot_worker, demoman, engineer, heavy, hhh, mann_brothers, medic,
   merasmus, monoculus, pauling, pyro, redmond, scout, sfx, sniper, soldier, spy, wheatley).
3. One "Források" line: exact files/tables used and the command you ran, plus invariant checks
   (lines total 12 728; copy 1 526; finals 9 358 / 7 598 accepted / 1 760 keep_original; rejects 0).
4. Note any column whose definition was ambiguous and how you resolved it.

Acceptance: `test -s agent/reports/readme-matrix.md` and the invariants above hold. Do not edit README.md.
Work in English; notes file: `agent/notes/readme-matrix.md`. Follow rule 5c.
