# handoff: pron-v3-words (chunks 075, 074, 073, 072)

## Done (acceptance re-run by me)
- out/chunk_075.tsv  101 lines (80 OK / 16 RISK / 4 SWAP) - first 50 rows came from the killed worker, I did 07550-07599.
- out/chunk_074.tsv  101 lines (81 OK / 17 RISK / 2 SWAP) - all mine.
- out/chunk_073.tsv  101 lines (90 OK / 10 RISK / 0 SWAP) - all mine.
- For each: ids/words diff against in/chunk_NNN.tsv = identical, every row 7 fields, `.part` renamed only at 101 lines.

## Remaining
- chunk 072 only (in/chunk_072.tsv, 100 rows, no out file yet). No .part exists, start from row 1 and write the header line first
  (`id<TAB>word<TAB>predicted_sound<TAB>verdict<TAB>reason<TAB>swaps<TAB>note`) - the .part file needs it, `printf` block writes do not add it.
- Then run the acceptance: `wc -l` = 101 for out/chunk_072.tsv and id set == input id set.

## Method that worked
- Blocks of 25 rows: read 25 input rows, decide, one `printf '%b\n' "...\t..." ... >> out/chunk_NNN.tsv.part`, then the next block.
- Flag only with measured evidence (neighbour P < 0.70, ideally the same stem/suffix) or a concrete mechanism; ~1-4 flags per 25 rows.
  Hard cases seen in these chunks: -olj-/-ljon (0.43-0.58), -nc final (harminc 0.31), -zted (0.33-0.54), -ása/-ással geminate (0.16-0.56),
  s->sz at word start (siker/sumér/segitseg 0.36-0.44), -ság after s/sz (szabadság 0.31, kapzsiság 0.43), ly monosyllables (mily 0.13).
- Names/items (wheatley, lancaster, csirkésvödrös, roboteleport): flag RISK if warranted but swaps left empty.

## Open problems
- None blocking. `agent/notes/pron-v3-words-ds4.md` holds the 3-line progress note (not committed).
- Nothing committed (task spec: do not commit).
