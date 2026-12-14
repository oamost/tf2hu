# Rejected/locked view v2 (2026-12-14, owner screenshots)

- Rejected view: the request card (`reqForm(c)`, class `.reqform.stick`) is position:sticky top:0 inside `main` and carries the clip
  header (id, n/total, durations, listens, red/yellow state pill) - there is NO `.topbar` in this view. ONE textarea: the whole text goes to
  `fix_requests.reason`, `variants` stays '' (a legacy row with both is joined in the box). Under the card: folded overview <details>,
  texts, EN + rejected-take players, then `variantsBlock()`/`fillVariants()` = the A-J takes (Drama 3 input, machine hearing, gate tick,
  a play button each via one shared #varAudio; the rejected take is outlined red), then gauges and measurements.
- Backend: `CatalogService.TakeDetails(id)` (uses the `_cands` dictionary kept from Load()), `/api/clip` returns `takeDetails`
  (TakeDetail: Label, Text, Hyp, Pass, HasAudio), only A..J.
- Per-speaker filter `#fViewSp` for BOTH read-only views (locked + rejected): options built by `fillViewSpeakers(kind)` with counts,
  state in `viewSp` (localStorage `tf2hu_view_sp`), `vsOk(c, kind)` is used by the list, the counters and the pair-player pool.
  Gotcha: scout etc. also own `NS-...` non-speech ids, so do not test the filter by id prefix.
- DeepSeek free tier answered "usage limit reached" on every spawn today: do small edits yourself after one failed spawn.
