"""Hash-bound dialogue turn map: schema, hashes, spans, intervals, status."""

import hashlib
import unittest

from mapping import dialogue_turns as dt

SCENE_ID = "SCENE_DEMO_01"
#: 12 code points, 14 UTF-8 bytes: multi-byte letters make byte offsets wrong.
HU_TEXT = "Öt, hat, hét"
SRC = b"english original scene recording (synthetic bytes)"
ALLOWED = frozenset({"redmond", "blutarch"})
DURATION = 5.0
EVIDENCE = {
    "MB0027": "owner ear evidence 2026-10-29: first line is Redmond",
    "MB0028": "owner ear evidence 2026-10-29: second line is Blutarch",
}
EXPECTED_TSV = (
    "turn_id\torder\tactor_id\thu_start\thu_end\ten_start_s\ten_end_s\toverlap_with\tpause_before_ms\n"
    "MB0027\t0\tredmond\t0\t6\t0.0\t2.0\t\t-1\n"
    "MB0028\t1\tblutarch\t6\t12\t2.0\t4.5\t\t-1\n"
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def turn(turn_id, order, actor, h0, h1, s0, s1, overlap="", pause=-1):
    return dt.TurnSpec(turn_id, order, actor, h0, h1, s0, s1, overlap, pause)


def base_turns():
    return [
        turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
        turn("MB0028", 1, "blutarch", 6, 12, 2.0, 4.5),
    ]


def ctx_kwargs(**overrides):
    args = dict(
        hu_text=HU_TEXT,
        expected_hu_sha256=sha(HU_TEXT.encode("utf-8")),
        source_bytes=SRC,
        expected_source_sha256=sha(SRC),
        allowed_actors=ALLOWED,
        source_duration_s=DURATION,
        turns=base_turns(),
        evidence=EVIDENCE,
    )
    args.update(overrides)
    return args


def load(**overrides):
    return dt.load_scene(SCENE_ID, **ctx_kwargs(**overrides))


class HashAndTextBindingTests(unittest.TestCase):
    def test_bound_hashes_match_current_bytes_and_text(self):
        m = load()
        self.assertEqual(m.source_sha256, sha(SRC))
        self.assertEqual(m.hu_text_sha256, sha(HU_TEXT.encode("utf-8")))
        self.assertEqual(m.hu_text, HU_TEXT)

    def test_stale_source_bytes_rejected(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            load(expected_source_sha256=sha(b"stale bytes"))

    def test_stale_hungarian_text_rejected(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            load(expected_hu_sha256=sha("stale text".encode("utf-8")))

    def test_malformed_expected_digests_rejected(self):
        for digest in ("G" * 64, "abc", ""):
            with self.subTest(digest=digest):
                with self.assertRaises(ValueError):
                    load(expected_source_sha256=digest)
                with self.assertRaises(ValueError):
                    load(expected_hu_sha256=digest)

    def test_empty_source_bytes_rejected(self):
        with self.assertRaises(ValueError):
            load(source_bytes=b"")

    def test_allowed_actors_must_be_explicit_frozenset(self):
        with self.assertRaises(ValueError):
            load(allowed_actors=set(ALLOWED))


class CodePointSpanTests(unittest.TestCase):
    def test_span_offsets_are_code_points(self):
        m = load()
        self.assertEqual((m.turns[1].hu_start, m.turns[1].hu_end), (6, 12))
        self.assertEqual(len(HU_TEXT.encode("utf-8")), 14)

    def test_span_at_utf8_byte_length_rejected(self):
        with self.assertRaises(ValueError):
            load(turns=[turn("MB0027", 0, "redmond", 0, 14, 0.0, 4.5)])

    def test_span_beyond_text_end_rejected(self):
        with self.assertRaises(ValueError):
            load(turns=[turn("MB0027", 0, "redmond", 0, 13, 0.0, 4.5)])


class IdentityAndOrderTests(unittest.TestCase):
    def test_duplicate_turn_ids_rejected(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0027", 1, "blutarch", 6, 12, 2.0, 4.5),
        ]
        with self.assertRaises(ValueError):
            load(turns=turns)

    def test_duplicate_order_values_rejected(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 0, "blutarch", 6, 12, 2.0, 4.5),
        ]
        with self.assertRaises(ValueError):
            load(turns=turns)

    def test_missing_order_value_rejected(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 2, "blutarch", 6, 12, 2.0, 4.5),
        ]
        with self.assertRaises(ValueError):
            load(turns=turns)

    def test_swapped_order_rejected(self):
        turns = [
            turn("MB0028", 1, "blutarch", 6, 12, 2.0, 4.5),
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
        ]
        with self.assertRaises(ValueError):
            load(turns=turns)

    def test_zero_turns_rejected(self):
        with self.assertRaises(ValueError):
            load(turns=[])

    def test_blank_or_padded_ids_rejected(self):
        for bad in ("  ", "A B", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    load(turns=[turn(bad, 0, "redmond", 0, 6, 0.0, 4.5)])

    def test_turn_id_requires_stable_identifier_even_with_evidence(self):
        for bad in ("!!!", "MB--0027", "MB-0027!", "mb0027", "2MB0027"):
            with self.subTest(bad=bad):
                turns = base_turns()
                turns[0] = turn(bad, 0, "redmond", 0, 6, 0.0, 2.0)
                with self.assertRaisesRegex(ValueError, "stable"):
                    load(turns=turns, evidence={bad: "attribution evidence", "MB0028": EVIDENCE["MB0028"]})

    def test_uppercase_turn_id_with_underscore_is_valid(self):
        turns = base_turns()
        turns[0] = turn("MB_0027", 0, "redmond", 0, 6, 0.0, 2.0)
        self.assertTrue(load(turns=turns, evidence={"MB_0027": "attribution evidence",
                                                   "MB0028": EVIDENCE["MB0028"]}).render_ready)

    def test_real_catalogue_scene_id_with_derived_turn_id(self):
        scene = dt.load_scene("MB-0027", **ctx_kwargs(
            turns=[turn("MB-0027-T01", 0, "", 0, len(HU_TEXT), 0.0, 4.5)],
            evidence=None,
        ))
        self.assertEqual(scene.scene_id, "MB-0027")
        self.assertEqual(scene.pending_turn_ids, ("MB-0027-T01",))

    def test_scene_id_must_be_stable(self):
        for bad in ("BAD SCENE", "!!!", "MB--0027", "MB-0027!"):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "stable"):
                    dt.load_scene(bad, **ctx_kwargs())


class ActorAttributionTests(unittest.TestCase):
    def test_actor_must_come_from_allowed_set(self):
        for invented in ("silas", "mann_brothers"):
            with self.subTest(invented=invented):
                turns = [
                    turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
                    turn("MB0028", 1, invented, 6, 12, 2.0, 4.5),
                ]
                with self.assertRaisesRegex(ValueError, "allowed"):
                    load(turns=turns)

    def test_unresolved_actor_is_retained_pending(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "", 6, 12, 2.0, 4.5),
        ]
        m = load(turns=turns)
        self.assertFalse(m.turns[1].resolved)
        self.assertEqual(m.pending_turn_ids, ("MB0028",))

    def test_resolved_turn_requires_explicit_evidence(self):
        m = load(evidence=None)
        self.assertFalse(m.turns[0].resolved)
        self.assertEqual(m.turns[0].evidence, "")


class CoverageTests(unittest.TestCase):
    def test_half_resolved_span_rejected(self):
        for h0, h1 in ((0, None), (None, 6)):
            with self.subTest(h0=h0, h1=h1):
                with self.assertRaises(ValueError):
                    load(turns=[turn("MB0027", 0, "redmond", h0, h1, 0.0, 4.5)])

    def test_negative_span_offsets_rejected(self):
        with self.assertRaises(ValueError):
            load(turns=[turn("MB0027", 0, "redmond", -1, 6, 0.0, 4.5)])

    def test_zero_or_inverted_span_rejected(self):
        for h0, h1 in ((6, 6), (12, 6)):
            with self.subTest(h0=h0, h1=h1):
                with self.assertRaises(ValueError):
                    load(turns=[turn("MB0027", 0, "redmond", h0, h1, 0.0, 4.5)])

    def test_coverage_gap_rejected(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 5, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 7, 12, 2.0, 4.5),
        ]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            load(turns=turns)

    def test_coverage_overlap_rejected(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 7, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 12, 2.0, 4.5),
        ]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            load(turns=turns)

    def test_coverage_must_start_at_zero(self):
        turns = [
            turn("MB0027", 0, "redmond", 1, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 12, 2.0, 4.5),
        ]
        with self.assertRaisesRegex(ValueError, "offset 0"):
            load(turns=turns)

    def test_coverage_must_end_at_text_length(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 11, 2.0, 4.5),
        ]
        with self.assertRaisesRegex(ValueError, "text length"):
            load(turns=turns)

    def test_reversed_span_assignment_rejected(self):
        turns = [
            turn("MB0027", 0, "redmond", 6, 12, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 0, 6, 2.0, 4.5),
        ]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            load(turns=turns)

    def test_unresolved_span_retained_not_ready(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", None, None, 2.0, 4.5),
        ]
        m = load(turns=turns)
        self.assertIsNone(m.turns[1].hu_start)
        self.assertFalse(m.render_ready)


class IntervalTests(unittest.TestCase):
    def test_non_finite_times_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    load(turns=[turn("MB0027", 0, "redmond", 0, 6, bad, 4.5)])

    def test_boolean_time_rejected(self):
        with self.assertRaises(ValueError):
            load(turns=[turn("MB0027", 0, "redmond", 0, 6, True, 4.5)])

    def test_negative_time_rejected(self):
        with self.assertRaises(ValueError):
            load(turns=[turn("MB0027", 0, "redmond", 0, 6, -1.0, 4.5)])

    def test_zero_length_interval_rejected(self):
        with self.assertRaises(ValueError):
            load(turns=[turn("MB0027", 0, "redmond", 0, 6, 2.0, 2.0)])

    def test_interval_beyond_duration_rejected(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 12, 4.5, 6.0),
        ]
        with self.assertRaisesRegex(ValueError, "duration"):
            load(turns=turns)

    def test_interval_ending_at_duration_allowed(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 12, 2.0, 5.0),
        ]
        m = load(turns=turns)
        self.assertTrue(m.render_ready)

    def test_nonfinite_or_nonpositive_duration_rejected(self):
        for bad in (float("nan"), 0.0, -1.0):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    load(source_duration_s=bad)


class PauseAndOverlapTests(unittest.TestCase):
    def test_declared_overlap_must_intersect(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0, overlap="MB0028", pause=500),
            turn("MB0028", 1, "blutarch", 6, 12, 2.5, 4.5, overlap="MB0027"),
        ]
        with self.assertRaisesRegex(ValueError, "overlap"):
            load(turns=turns)

    def test_overlap_declaration_must_be_mutual(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.5, overlap="MB0028"),
            turn("MB0028", 1, "blutarch", 6, 12, 2.0, 4.5),
        ]
        with self.assertRaisesRegex(ValueError, "overlap"):
            load(turns=turns)

    def test_overlap_with_unknown_id_rejected(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.5, overlap="NOPE"),
            turn("MB0028", 1, "blutarch", 6, 12, 2.0, 4.5),
        ]
        with self.assertRaisesRegex(ValueError, "overlap"):
            load(turns=turns)

    def test_declared_pause_must_match_measured_gap(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 12, 3.0, 4.5, pause=2000),
        ]
        with self.assertRaisesRegex(ValueError, "pause"):
            load(turns=turns)

    def test_declared_pause_within_tolerance_ok(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 12, 4.03, 4.9, pause=2000),
        ]
        m = load(turns=turns)
        self.assertTrue(m.render_ready)

    def test_pause_impossible_with_overlapping_predecessor(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.5, overlap="MB0028"),
            turn("MB0028", 1, "blutarch", 6, 12, 2.0, 4.5, overlap="MB0027", pause=0),
        ]
        with self.assertRaisesRegex(ValueError, "impossible"):
            load(turns=turns)

    def test_undeclared_gap_rejected_when_coverage_claimed(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 12, 3.0, 4.5),
        ]
        with self.assertRaisesRegex(ValueError, "gap"):
            load(turns=turns)

    def test_undeclared_gap_allowed_when_coverage_unclaimed(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", None, None, 3.0, 4.5),
        ]
        m = load(turns=turns)
        self.assertFalse(m.render_ready)

    def test_declared_pause_ok(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", 6, 12, 3.0, 4.5, pause=1000),
        ]
        m = load(turns=turns)
        self.assertTrue(m.render_ready)

    def test_invalid_pause_values_rejected(self):
        for bad in (-5, 10.5):
            with self.subTest(bad=bad):
                turns = [
                    turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
                    turn("MB0028", 1, "blutarch", 6, 12, 3.0, 4.5, pause=bad),
                ]
                with self.assertRaises(ValueError):
                    load(turns=turns)

    def test_first_turn_pause_measured_from_recording_start(self):
        with self.subTest(pause=1000):
            turns = [turn("MB0027", 0, "redmond", 0, 12, 1.0, 4.5, pause=1000)]
            m = load(turns=turns)
            self.assertTrue(m.render_ready)
        with self.subTest(pause=500):
            turns = [turn("MB0027", 0, "redmond", 0, 12, 1.0, 4.5, pause=500)]
            with self.assertRaisesRegex(ValueError, "pause"):
                load(turns=turns)


class RenderStatusTests(unittest.TestCase):
    def test_complete_map_is_render_ready_with_recorded_evidence(self):
        m = load()
        self.assertTrue(m.render_ready)
        self.assertTrue(m.turns[1].resolved)
        self.assertEqual(m.turns[0].evidence, EVIDENCE["MB0027"])
        self.assertEqual(m.turns[1].evidence, EVIDENCE["MB0028"])

    def test_each_unresolved_variant_blocks_render(self):
        pending_actor = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "", 6, 12, 2.0, 4.5),
        ]
        pending_span = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", None, None, 2.0, 4.5),
        ]
        with self.subTest(case="pending_actor"):
            self.assertFalse(load(turns=pending_actor).render_ready)
        with self.subTest(case="pending_span"):
            self.assertFalse(load(turns=pending_span).render_ready)
        with self.subTest(case="no_evidence"):
            self.assertFalse(load(evidence=None).render_ready)

    def test_pending_turn_ids(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "", None, None, 2.0, 4.5),
        ]
        m = load(turns=turns, evidence={"MB0027": EVIDENCE["MB0027"]})
        self.assertEqual(m.pending_turn_ids, ("MB0028",))


class TsvTests(unittest.TestCase):
    HEADER = (
        "turn_id\torder\tactor_id\thu_start\thu_end"
        "\ten_start_s\ten_end_s\toverlap_with\tpause_before_ms"
    )
    ROW = "MB0027\t0\tredmond\t0\t6\t0.0\t2.0\t\t-1"

    def header_case(self, line):
        return line + "\n" + self.ROW + "\n"

    def test_header_must_be_exact(self):
        swapped = self.HEADER.split("\t")[1] + "\t" + self.HEADER.split("\t")[0]
        swapped = swapped + "\t" + "\t".join(self.HEADER.split("\t")[2:])
        for bad in (
            "turn_id\torder\n" + self.ROW + "\n",
            swapped + "\n" + self.ROW + "\n",
            self.HEADER + "\textra\n" + self.ROW + "\n",
            self.HEADER.replace("turn_id", "line_id", 1) + "\n" + self.ROW + "\n",
            "\n" + self.ROW + "\n",
        ):
            with self.assertRaises(ValueError):
                dt.read_turns_tsv(bad)

    def test_row_field_count(self):
        for row in ("MB0027\t0\tredmond\t0\t6\t0.0\t2.0\t",
                    "MB0027\t0\tredmond\t0\t6\t0.0\t2.0\t\t-1\textra"):
            with self.subTest(row=row):
                with self.assertRaises(ValueError):
                    dt.read_turns_tsv(self.HEADER + "\n" + row + "\n")

    def test_non_numeric_cells_rejected(self):
        for row in (
            "MB0027\t0\tredmond\tx\t6\t0.0\t2.0\t\t-1",
            "MB0027\t0\tredmond\t0\t6\tabc\t2.0\t\t-1",
            "MB0027\t0\tredmond\t0\t6\tnan\t2.0\t\t-1",
        ):
            with self.subTest(row=row):
                with self.assertRaises(ValueError):
                    dt.read_turns_tsv(self.HEADER + "\n" + row + "\n")

    def test_invalid_turn_ids_rejected_through_tsv(self):
        for bad in ("!!!", "MB--0027", "MB-0027!", "mb0027", "2MB0027"):
            with self.subTest(bad=bad):
                tsv = EXPECTED_TSV.replace("MB0027\t", bad + "\t", 1)
                with self.assertRaisesRegex(ValueError, "stable"):
                    dt.load_scene_tsv(tsv, SCENE_ID, **ctx_kwargs(
                        evidence={bad: "attribution evidence", "MB0028": EVIDENCE["MB0028"]}))

    def test_real_catalogue_scene_and_derived_turn_id_through_tsv(self):
        row = "MB-0027-T01\t0\t\t0\t12\t0.0\t4.5\t\t-1\n"
        scene = dt.load_scene_tsv(self.HEADER + "\n" + row, "MB-0027", **ctx_kwargs(
            evidence=None))
        self.assertEqual(scene.scene_id, "MB-0027")
        self.assertEqual(scene.pending_turn_ids, ("MB-0027-T01",))

    def test_canonical_serialization(self):
        self.assertEqual(dt.to_tsv(load()), EXPECTED_TSV)

    def test_deterministic_reopen(self):
        first = load()
        tsv = dt.to_tsv(first)
        second = dt.load_scene_tsv(tsv, SCENE_ID, **ctx_kwargs())
        self.assertEqual(second, first)
        self.assertEqual(dt.to_tsv(second), tsv)

    def test_pending_span_roundtrip(self):
        turns = [
            turn("MB0027", 0, "redmond", 0, 6, 0.0, 2.0),
            turn("MB0028", 1, "blutarch", None, None, 2.0, 4.5),
        ]
        m = load(turns=turns)
        tsv = dt.to_tsv(m)
        self.assertIn("MB0028\t1\tblutarch\t\t\t2.0\t4.5\t\t-1\n", tsv)
        again = dt.load_scene_tsv(tsv, SCENE_ID, **ctx_kwargs(turns=turns))
        self.assertEqual(again, m)


if __name__ == "__main__":
    unittest.main()
