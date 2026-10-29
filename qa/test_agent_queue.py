"""Queue-contract tests: strict flat WORK parsing, the persisted core, and
D0.7.packet bounded exact-ID dispatch packets.

Fixtures are synthetic files under ``thirdparty/tmp``.  The real ``WORK.md``
and ``DONE.md`` are read by integration assertions and never modified.
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from run import agent_queue
from run.agent_queue import (
    PACKET_BUDGET,
    PacketError,
    QueueError,
    QueueStore,
    Task,
    build_task_packet,
    completed_ids,
    load_tasks,
    ready_tasks,
    render_task_packet,
    task_hash,
)

ROOT = Path(__file__).resolve().parents[1]

WORK_HEADER = "| ID | What | Why | Needs | Scope | Kind | Command | Verify | Blocker |"
WORK_SEPARATION = "|---|---|---|---|---|---|---|---|---|"

CPU_READY = "| A1 | parse the flat queue | determinism | - | pipeline/a.py | CPU | - | unit tests | - |"
CPU_READY2 = "| A7 | second ready card | determinism | - | run/d.py | CPU | - | unit tests | - |"
GPU_WITH_CMD = "| A2 | train on the gpu | gpu job | A1 | run/gpu.py | GPU | run/gpu.py --job 7 | artifact check | - |"
GPU_NO_CMD = "| A5 | no command yet | gpu job | A1 | run/gpu.py | GPU | - | later | - |"
HUMAN_ROW = "| A3 | owner listens to an audition | acceptance | - | - | HUMAN | - | - | - |"
BLOCKED_ROW = "| A4 | needs an owner decision | blocked | - | run/c.py | CPU | - | unit tests | OWNER DECISION REQUIRED |"
GPU_DEPENDENT = "| A6 | waits on a gpu result | chain | A2 | run/e.py | CPU | - | unit tests | - |"


def write_work(directory: Path, rows: list[tuple[str, str, str, str, str, str, str, str, str]], name: str = "work.md") -> Path:
    lines = [WORK_HEADER, WORK_SEPARATION]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    target = Path(directory) / name
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def rows_from(texts: list[str]) -> list[list[str]]:
    """Build raw 9-cell rows from markdown row strings like ``CPU_READY``."""
    out = []
    for text in texts:
        cells = [cell.strip() for cell in text.strip().strip("|").split("|")]
        if len(cells) != 9:
            raise ValueError(text)
        out.append(cells)
    return out


def write_done(directory: Path) -> Path:
    text = """# DONE.md \u2014 proven work

Prose line that mentions D9.9 in a sentence, not as a table row.

| # | What | Why | Proof |
|---|---|---|---|
| T9.1 | first proven row | reason | proof |
| T9.2 | second proven row | reason | proof |

Migrated flat rows keep the same ids.

| ID | What | Why | Needs | Scope | Kind | Command | Verify | Blocker | Proof |
|---|---|---|---|---|---|---|---|---|---|
| D9.3 | migrated row | reason | - | run/a.py | CPU | - | unit tests | - | proof |
"""
    target = Path(directory) / "done.md"
    target.write_text(text, encoding="utf-8")
    return target


def make_task(task_id: str = "T1", what: str = "do it", kind: str = "CPU") -> Task:
    return Task(
        id=task_id,
        what=what,
        why="because D0.1",
        needs=(),
        scope=("run/a.py",),
        kind=kind,
        command="run/a.py --job 1" if kind == "GPU" else "",
        verify="unit tests",
        blocker="",
        raw_row=f"| {task_id} | {what} | because D0.1 | - | run/a.py | {kind} | - | unit tests | - |",
    )


class StrictWorkParserTests(unittest.TestCase):
    def test_strict_flat_work_parses_in_file_order(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), rows_from([CPU_READY, GPU_WITH_CMD, HUMAN_ROW, BLOCKED_ROW]))
            done = write_done(Path(tmp))
            tasks = load_tasks(work, done)
            self.assertEqual([t.id for t in tasks], ["A1", "A2", "A3", "A4"])
            a1, a2, a3, a4 = tasks
            self.assertEqual(a1.what, "parse the flat queue")
            self.assertEqual(a1.needs, ())
            self.assertEqual(a1.scope, ("pipeline/a.py",))
            self.assertEqual(a1.kind, "CPU")
            self.assertEqual(a1.command, "")
            self.assertEqual(a1.verify, "unit tests")
            self.assertEqual(a2.needs, ("A1",))
            self.assertEqual(a2.command, "run/gpu.py --job 7")
            self.assertEqual(a3.kind, "HUMAN")
            self.assertEqual(a4.blocker, "OWNER DECISION REQUIRED")
            self.assertTrue(a4.raw_row.startswith("| A4 |"))

    def test_duplicate_ids_raise(self):
        row = ("B1", "what", "why", "-", "run/a.py", "CPU", "-", "unit tests", "-")
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), [row, row])
            with self.assertRaises(QueueError):
                load_tasks(work, write_done(Path(tmp)))

    def test_work_done_overlap_raises(self):
        row = ("T9.2", "what", "why", "-", "run/a.py", "CPU", "-", "unit tests", "-")
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), [row])
            done = write_done(Path(tmp))
            with self.assertRaises(QueueError):
                load_tasks(work, done)

    def test_unknown_dependency_raises(self):
        row = ("C1", "what", "why", "Z9", "run/a.py", "CPU", "-", "unit tests", "-")
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), [row])
            with self.assertRaises(QueueError):
                load_tasks(work, write_done(Path(tmp)))

    def test_self_dependency_raises(self):
        row = ("C2", "what", "why", "C2", "run/a.py", "CPU", "-", "unit tests", "-")
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), [row])
            with self.assertRaises(QueueError):
                load_tasks(work, write_done(Path(tmp)))

    def test_dependency_cycle_raises(self):
        rows = [
            ("C3", "what", "why", "C4", "run/a.py", "CPU", "-", "unit tests", "-"),
            ("C4", "what", "why", "C3", "run/a.py", "CPU", "-", "unit tests", "-"),
        ]
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), rows)
            with self.assertRaises(QueueError):
                load_tasks(work, write_done(Path(tmp)))

    def test_empty_required_field_raises(self):
        rows = [
            ("B1", "", "why", "-", "run/a.py", "CPU", "-", "unit tests", "-"),
            ("B2", "what", "", "-", "run/a.py", "CPU", "-", "unit tests", "-"),
        ]
        for row in rows:
            with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
                work = write_work(Path(tmp), [row])
                with self.assertRaises(QueueError):
                    load_tasks(work, write_done(Path(tmp)))

    def test_unsafe_scope_paths_raise(self):
        rows = [
            ("B3", "what", "why", "-", "/etc/passwd", "CPU", "-", "unit tests", "-"),
            ("B4", "what", "why", "-", "../run/a.py", "CPU", "-", "unit tests", "-"),
            ("B5", "what", "why", "-", "run/a.py,../../etc", "CPU", "-", "unit tests", "-"),
        ]
        for row in rows:
            with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
                work = write_work(Path(tmp), [row])
                with self.assertRaises(QueueError):
                    load_tasks(work, write_done(Path(tmp)))

    def test_unsupported_kind_raises(self):
        rows = [
            ("B6", "what", "why", "-", "run/a.py", "TURING", "-", "unit tests", "-"),
            ("B7", "what", "why", "-", "run/a.py", "cpu", "-", "unit tests", "-"),
        ]
        for row in rows:
            with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
                work = write_work(Path(tmp), [row])
                with self.assertRaises(QueueError):
                    load_tasks(work, write_done(Path(tmp)))

    def test_cpu_card_requires_scope_and_verify(self):
        rows = [
            ("B8", "what", "why", "-", "-", "CPU", "-", "unit tests", "-"),
            ("B9", "what", "why", "-", "run/a.py", "CPU", "-", "-", "-"),
        ]
        for row in rows:
            with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
                work = write_work(Path(tmp), [row])
                with self.assertRaises(QueueError):
                    load_tasks(work, write_done(Path(tmp)))

    def test_legacy_work_format_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = Path(tmp) / "legacy.md"
            work.write_text(
                "| # | What | Why | Proof |\n|---|---|---|---|\n| T1 | a | b | p |\n",
                encoding="utf-8",
            )
            with self.assertRaises(QueueError):
                load_tasks(work, write_done(Path(tmp)))

    def test_real_trackers_keep_the_expected_formats(self):
        # Full parses of the real trackers are intentionally not asserted: WORK
        # is migrated by the orchestrator and is transiently incomplete (strict
        # validation of a complete flat queue is covered by the synthetic
        # fixtures above).  Only the stable format contracts are checked here.
        work_lines = (ROOT / "WORK.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual(work_lines[0], agent_queue.WORK_HEADER)
        done_ids = completed_ids(ROOT / "DONE.md")
        self.assertIn("T0.1", done_ids)


class ReadySelectionTests(unittest.TestCase):
    def _tasks(self, tmp: str):
        work = write_work(
            Path(tmp),
            rows_from([CPU_READY, GPU_WITH_CMD, GPU_NO_CMD, HUMAN_ROW, BLOCKED_ROW, GPU_DEPENDENT, CPU_READY2]),
        )
        return load_tasks(work, write_done(Path(tmp)))

    def test_ready_selection_is_file_order_and_excludes(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            tasks = self._tasks(tmp)
            ready = ready_tasks(tasks, completed={"A1"})
            self.assertEqual([t.id for t in ready], ["A1", "A7"])

    def test_gpu_cards_need_allow_gpu_and_a_command(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            tasks = self._tasks(tmp)
            ready = ready_tasks(tasks, completed={"A1"}, allow_gpu=False)
            self.assertNotIn("A2", [t.id for t in ready])
            ready = ready_tasks(tasks, completed={"A1"}, allow_gpu=True)
            self.assertIn("A2", [t.id for t in ready])
            self.assertNotIn("A5", [t.id for t in ready])
            self.assertNotIn("A6", [t.id for t in ready])


class CompletedIdsTests(unittest.TestCase):
    def test_completed_ids_only_from_table_first_cells(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            done = write_done(Path(tmp))
            ids = completed_ids(done)
            self.assertEqual(ids, {"T9.1", "T9.2", "D9.3"})

    def test_bounded_batch_id_with_underscores_is_proven_work(self):
        """Real card ids such as T6.59.demoman_mvm_loot_common.01 must complete.

        Without this, DONE can never retire a bounded batch card and every card
        that depends on it stays permanently unresolved in WORK.
        """
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            directory = Path(tmp)
            done = directory / "done.md"
            done.write_text(
                WORK_HEADER.replace("| Blocker |", "| Blocker | Proof |") + "\n"
                + WORK_SEPARATION + "---|\n"
                + "| T6.59.demoman_mvm_loot_common.01 | proven | reason | - | x | CPU | - | y | - | proof |\n",
                encoding="utf-8")
            self.assertEqual(completed_ids(done),
                             {"T6.59.demoman_mvm_loot_common.01"})
            work = write_work(directory, rows_from([
                "| T6.59 | adopt verified rows | routing | T6.59.demoman_mvm_loot_common.01 "
                "| mapping/variant_profiles.py | CPU | - | unit tests | - |"]))
            self.assertEqual([task.id for task in load_tasks(work, done)], ["T6.59"])
            self.assertEqual(ready_tasks(load_tasks(work, done),
                                         completed_ids(done))[0].id, "T6.59")


def open_store(db_path: Path):
    conn = sqlite3.connect(str(db_path))
    return QueueStore(conn), conn


class QueueStoreTests(unittest.TestCase):
    def _store(self, tmp: str, **pre_state):
        db = Path(tmp) / "queue.db"
        conn = sqlite3.connect(str(db))
        if pre_state.get("unrelated"):
            conn.execute("CREATE TABLE unrelated (x INTEGER PRIMARY KEY, y TEXT)")
            conn.execute("INSERT INTO unrelated (y) VALUES ('keep me')")
            conn.commit()
        return QueueStore(conn), conn

    def test_claim_then_refuses_unresolved_duplicate(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            store, conn = self._store(tmp)
            task = make_task()
            self.assertTrue(store.claim(task, "base-1"))
            row = store.get("T1")
            self.assertEqual(row["phase"], "claimed")
            self.assertEqual(row["attempts"], 1)
            self.assertEqual(row["base_commit"], "base-1")
            self.assertFalse(store.claim(task, "base-1"))
            row = store.get("T1")
            self.assertEqual(row["attempts"], 1)
            self.assertEqual(row["base_commit"], "base-1")
            conn.close()

    def test_claim_refuses_changed_task_hash(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            store, conn = self._store(tmp)
            self.assertTrue(store.claim(make_task(), "base-1"))
            self.assertFalse(store.claim(make_task(what="different work item"), "base-1"))
            conn.close()

    def test_reclaim_after_blocked_increments_attempts(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            store, conn = self._store(tmp)
            task = make_task()
            self.assertTrue(store.claim(task, "base-1"))
            store.update("T1", phase="blocked", detail="cloud exhausted")
            self.assertTrue(store.claim(task, "base-2"))
            row = store.get("T1")
            self.assertEqual(row["phase"], "claimed")
            self.assertEqual(row["attempts"], 2)
            self.assertEqual(row["base_commit"], "base-2")
            conn.close()

    def test_claim_survives_crash_across_reopen(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            db = Path(tmp) / "queue.db"
            conn = sqlite3.connect(str(db))
            store = QueueStore(conn)
            task = make_task()
            self.assertTrue(store.claim(task, "base-1"))
            store.update("T1", phase="working", session_id="sess-7")
            conn.close()
            conn = sqlite3.connect(str(db))
            store = QueueStore(conn)
            self.assertFalse(store.claim(task, "base-1"))
            self.assertEqual(store.get("T1")["phase"], "working")
            self.assertEqual(store.get("T1")["session_id"], "sess-7")
            store.update("T1", phase="complete", commit_id="c-42")
            self.assertTrue(store.claim(task, "base-1"))
            self.assertEqual(store.get("T1")["attempts"], 2)
            conn.close()

    def test_update_allowlist_and_unknown_task(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            store, conn = self._store(tmp)
            self.assertTrue(store.claim(make_task(), "base-1"))
            with self.assertRaises(QueueError):
                store.update("T1", phase="bogus-phase")
            with self.assertRaises(QueueError):
                store.update("T1", not_a_field="x")
            store.update("T1", phase="verifying", detail="mid flight")
            self.assertEqual(store.get("T1")["phase"], "verifying")
            self.assertEqual(store.get("T1")["detail"], "mid flight")
            with self.assertRaises(QueueError):
                store.update("NOPE", phase="working")
            self.assertIsNone(store.get("NOPE"))
            conn.close()

    def test_provider_cooldown_boundary_and_recovery(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            store, conn = self._store(tmp)
            now = 1_000_000.0
            self.assertTrue(store.provider_available("ollama", now))
            store.provider_failure("ollama", now + 50.0, "quota exhausted")
            self.assertFalse(store.provider_available("ollama", now + 49.9))
            self.assertTrue(store.provider_available("ollama", now + 50.0))
            self.assertTrue(store.provider_available("openai", now))
            store.provider_recovered("ollama")
            self.assertTrue(store.provider_available("ollama", now))
            conn.close()

    def test_unrelated_tables_and_schema_state_preserved(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            store, conn = self._store(tmp, unrelated=True)
            self.assertEqual(conn.execute("SELECT x, y FROM unrelated").fetchone(), (1, "keep me"))
            tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertTrue({"dev_task", "dev_provider"} <= tables)
            self.assertEqual(int(conn.execute("PRAGMA foreign_keys").fetchone()[0]), 1)
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertTrue(store.claim(make_task(), "base-1"))
            self.assertEqual(conn.execute("SELECT y FROM unrelated").fetchone()[0], "keep me")
            conn.close()

    def test_store_init_is_idempotent(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            db = Path(tmp) / "queue.db"
            conn = sqlite3.connect(str(db))
            first = QueueStore(conn)
            second = QueueStore(conn)
            self.assertTrue(first.claim(make_task(), "base-1"))
            second.update("T1", phase="working")
            self.assertEqual(second.get("T1")["phase"], "working")
            conn.close()


class TaskHashTests(unittest.TestCase):
    def test_task_hash_is_canonical_over_contract_fields(self):
        loose = Task("T1", "  fix   the   parser  ", "why", (), (), "CPU", "", "v", "", "raw-1")
        tight = Task("T1", "fix the parser", "why", (), (), "CPU", "", "v", "", "raw-2")
        self.assertEqual(task_hash(loose), task_hash(tight))
        different = Task("T1", "fix the parser", "different why", (), (), "CPU", "", "v", "", "raw-2")
        self.assertNotEqual(task_hash(loose), task_hash(different))


class TaskPacketTests(unittest.TestCase):
    """D0.7.packet: deterministic, bounded, exact-ID dispatch packets."""

    TARGET = ("A1", "parse the flat queue", "determinism", "T9.1, A2",
              "run/a.py,run/b.py", "CPU", "CMD-MARKER-7", "unit tests", "BLOCK-MARKER-9")
    PENDING = ("A2", "second ready card", "reason", "-", "run/d.py", "CPU", "-", "unit tests", "-")
    FILLER = ("A9", "filler card FILLER-WHAT-MARKER", "filler why FILLER-WHY-MARKER",
              "-", "run/z.py", "CPU", "-", "FILLER-VERIFY-MARKER", "-")

    @staticmethod
    def _files(directory: Path, rows: list[tuple[str, ...]]) -> tuple[Path, Path]:
        return write_work(directory, list(rows)), write_done(Path(directory))

    def test_render_pins_exactly_the_five_fields_and_dependency_states(self):
        task = Task("R1", "render the briefing", "why", ("P1", "W1"),
                    ("run/a.py", "run/b.py"), "CPU", "CMD-MARKER-1", "v tests", "BLOCK-MARKER-2",
                    "| R1 | raw row |")
        packet = render_task_packet(task, {"P1"})
        self.assertEqual(
            packet,
            "task: R1\n"
            "what: render the briefing\n"
            "why: why\n"
            "needs: P1 proven, W1 pending\n"
            "scope: run/a.py, run/b.py\n"
            "verify: v tests\n",
        )
        # raw_row, command and blocker are outside the packet contract.
        self.assertNotIn("raw row", packet)
        self.assertNotIn("CMD-MARKER-1", packet)
        self.assertNotIn("BLOCK-MARKER-2", packet)
        self.assertEqual(render_task_packet(task, {"P1"}), packet)

    def test_packet_is_deterministic_and_row_order_insensitive(self):
        rows = [self.TARGET, self.PENDING, self.FILLER]
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            directory = Path(tmp)
            work, done = self._files(directory, rows)
            first = build_task_packet(work, done, "A1")
            self.assertEqual(build_task_packet(work, done, "A1"), first)
            shuffled = write_work(directory, [rows[2], rows[0], rows[1]], name="work_shuffled.md")
            self.assertEqual(build_task_packet(shuffled, done, "A1"), first)

    def test_packet_carries_only_the_card_and_dependency_states(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            directory = Path(tmp)
            work, done = self._files(directory, [self.TARGET, self.PENDING, self.FILLER])
            packet = build_task_packet(work, done, "A1")
        for fragment in ("A1", "parse the flat queue", "determinism",
                         "T9.1 proven", "A2 pending", "run/a.py", "run/b.py", "unit tests"):
            self.assertIn(fragment, packet)
        # Declared dependency order is preserved; no set iteration.
        self.assertLess(packet.index("T9.1 proven"), packet.index("A2 pending"))
        for marker in ("CMD-MARKER-7", "BLOCK-MARKER-9",
                       "FILLER-WHAT-MARKER", "FILLER-WHY-MARKER", "FILLER-VERIFY-MARKER",
                       "second ready card", "second proven row", "migrated row"):
            self.assertNotIn(marker, packet)

    def test_packet_reports_needs_none_when_unresolved(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            directory = Path(tmp)
            work, done = self._files(directory, [self.TARGET, self.PENDING])
            packet = build_task_packet(work, done, "A2")
        self.assertIn("needs: none", packet)

    def test_default_budget_is_six_kibibytes(self):
        self.assertEqual(PACKET_BUDGET, 6 * 1024)

    def test_oversize_packets_are_rejected_at_the_exact_budget_boundary(self):
        long_row = ("L1", "x" * 2000, "why", "-", "run/a.py", "CPU", "-", "unit tests", "-")
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            directory = Path(tmp)
            work, done = self._files(directory, [long_row])
            packet = build_task_packet(work, done, "L1", budget=1_000_000)
            size = len(packet.encode("utf-8"))
            self.assertGreater(size, 0)
            self.assertLess(size, 1_000_000)
            # Exactly the budget is still acceptable; one byte over is not.
            self.assertEqual(build_task_packet(work, done, "L1", budget=size), packet)
            with self.assertRaises(PacketError):
                build_task_packet(work, done, "L1", budget=size - 1)

    def test_unknown_task_id_is_rejected_with_the_decompose_hint(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            directory = Path(tmp)
            work, done = self._files(directory, [self.TARGET, self.PENDING])
            with self.assertRaises(PacketError) as caught:
                build_task_packet(work, done, "A99")
        self.assertIn("A99", str(caught.exception))
        self.assertIn("decompose", str(caught.exception))
        # A proven (DONE-only) id is retired; packets come from the active queue.
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp2:
            work2, done2 = self._files(Path(tmp2), [self.TARGET, self.PENDING])
            with self.assertRaises(PacketError):
                build_task_packet(work2, done2, "T9.1")

    def test_unknown_needs_fail_closed_during_packet_build(self):
        orphan = ("C1", "what", "why", "GHOST.1", "run/a.py", "CPU", "-", "unit tests", "-")
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            directory = Path(tmp)
            work, done = self._files(directory, [orphan])
            with self.assertRaises(QueueError):
                build_task_packet(work, done, "C1")


if __name__ == "__main__":
    unittest.main()


class RealTrackerContractTests(unittest.TestCase):
    """Behaviour the live WORK/DONE pair depends on, not just fixtures."""

    def test_empty_work_table_is_a_valid_terminal_state(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), [])
            done = write_done(Path(tmp))
            self.assertEqual(load_tasks(work, done), ())

    def test_dependency_satisfied_by_done_is_known_and_ready(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), rows_from([
                "| B2 | follow-up | reason | T9.1 | run/b.py | CPU | - | unit | - |"]))
            done = write_done(Path(tmp))
            tasks = load_tasks(work, done)
            self.assertEqual(tasks[0].needs, ("T9.1",))
            self.assertEqual([t.id for t in ready_tasks(tasks, completed_ids(done))], ["B2"])

    def test_dependency_missing_from_both_files_still_raises(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), rows_from([
                "| B3 | orphan | reason | NEVER.9 | run/b.py | CPU | - | unit | - |"]))
            done = write_done(Path(tmp))
            with self.assertRaises(QueueError):
                load_tasks(work, done)

    def test_done_headerless_continuation_rows_are_counted(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            done = Path(tmp) / "done.md"
            done.write_text(
                "| # | What | Why | Proof |\n|---|---|---|---|\n| T1.1 | a | b | c |\n"
                "\nA continuation paragraph split the table.\n\n"
                "| T1.2 | a | b | c |\n| T1.3 | a | b | c |\n",
                encoding="utf-8")
            self.assertEqual(completed_ids(done), {"T1.1", "T1.2", "T1.3"})

    def test_trailing_prose_after_work_table_raises(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as tmp:
            work = write_work(Path(tmp), rows_from([CPU_READY]))
            work.write_text(work.read_text() + "\nHidden extra card below.\n",
                            encoding="utf-8")
            done = write_done(Path(tmp))
            with self.assertRaises(QueueError):
                load_tasks(work, done)

    def test_real_work_and_done_parse_and_prior_done_dependencies_resolve(self):
        work = ROOT / "WORK.md"
        done = ROOT / "DONE.md"
        tasks = load_tasks(work, done)
        proven = completed_ids(done)
        self.assertTrue(tasks, "the real queue should contain outstanding cards")
        self.assertIn("D0.2", proven)
        known = {task.id for task in tasks} | proven
        missing = sorted({dep for task in tasks for dep in task.needs
                          if dep not in known})
        self.assertEqual(missing, [])
        ready = ready_tasks(tasks, proven, allow_gpu=True)
        self.assertTrue(ready, "at least one card must be selectable")
        for task in ready:
            self.assertNotIn(task.kind, {"HUMAN"})
            self.assertEqual(task.blocker, "")
