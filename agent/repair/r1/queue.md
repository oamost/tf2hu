# R1 authoring queue (sequential: one Claude subagent at a time machine-wide)

Order (the sniper last: the owner marks the delivery style of the English originals first):
engineer.01-04, scout.00-04, soldier.00-04, merasmus.00-05, spy.00-03, demoman.00-03, administrator.00-02, medic.00-02,
heavy.00-02, pauling.00-01, wheatley.00-01, bombinomicon.00-01, blutarch.00, pyro.00, redmond.00, mann_brothers.00, sniper.00-07.

Done: engineer.00-04 (121 rows, 0 errors).
Status: `python -m run.repair_batches status`; check all: `python -m run.repair_check --all`.

Recheck (after the speakers' batches): the 27 rows already authored while the English was "[Textless]" must be re-read against the Whisper
transcript (`en_asr` column of the dossier, since 2026-12-14): agent/repair/r1/recheck_textless.txt. The batches from scout.02 on see `en_asr`.
Done: engineer.00-04, scout.00-01 (171 rows).

Two lanes (2026-12-14, the owner enabled DeepSeek): the Claude lane continues soldier, merasmus, spy, demoman, medic, heavy (then sniper);
the DeepSeek lane (impl-free, one at a time) takes administrator.00-02, pauling.00-01, wheatley.00-01, redmond.00, blutarch.00, mann_brothers.00,
bombinomicon.00-01, pyro.00 (formal / less wordplay-heavy speakers). A batch that DeepSeek cannot finish (quota) goes back to the Claude lane.
