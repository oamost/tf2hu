"""Behavioral tests for the deterministic development supervisor."""

from __future__ import annotations

import contextlib
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from run import agent_queue as queue
from run import agent_runtime as runtime
from run import dev_supervisor

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "thirdparty/tmp"

DONE_TEXT = f"""# DONE.md — proven work

| ID | What | Why | Needs | Scope | Kind | Command | Verify | Blocker | Proof |
|---|---|---|---|---|---|---|---|---|---|
| OLD.1 | earlier | history | - | src/old.py | CPU | - | unit | - | commit abc |

---

{dev_supervisor.PROOF_SECTION}

{dev_supervisor.PROOF_HEADER}
{dev_supervisor.PROOF_RULE}
"""


def card(task_id="T1.1", scope="src/a.py", kind="CPU", verify="unit",
         command="-", needs="-", what="change", why="because"):
    return (f"| {task_id} | {what} | {why} | {needs} | {scope} | {kind} | "
            f"{command} | {verify} | - |")


class Repo:
    """A throwaway git repository with a WORK/DONE queue and a real ledger."""

    def __init__(self, cards: list[str], done: str = DONE_TEXT):
        TEMPLATES.mkdir(parents=True, exist_ok=True)
        self._tmp = tempfile.TemporaryDirectory(dir=TEMPLATES)
        self.root = Path(self._tmp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Supervisor Test")
        (self.root / ".gitignore").write_text("/state/\n/thirdparty/\n")
        (self.root / "src").mkdir()
        (self.root / "src/seed.py").write_text("seed = 1\n")
        work = [queue.WORK_HEADER, "|---|---|---|---|---|---|---|---|---|", *cards]
        (self.root / "WORK.md").write_text("\n".join(work) + "\n")
        (self.root / "DONE.md").write_text(done)
        self.git("add", "--", ".")
        self.git("commit", "-q", "-m", "seed")
        (self.root / "state").mkdir(exist_ok=True)
        self.conn = sqlite3.connect(self.root / "state/tf2hu.db")
        self.store = queue.QueueStore(self.conn)
        self.clock = 0.0

    def git(self, *args: str):
        import subprocess
        result = subprocess.run(["git", *args], cwd=self.root, text=True,
                                capture_output=True, check=False)
        if args[0] in {"init", "config", "add", "commit"} and result.returncode:
            raise AssertionError(f"git {args}: {result.stderr}")
        return result

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").stdout.strip()

    def commits(self) -> int:
        return int(self.git("rev-list", "--count", "HEAD").stdout.strip())

    def supervisor(self, **kwargs):
        kwargs.setdefault("orchestrator", runtime.DEEPSEEK)
        return dev_supervisor.Supervisor(
            self.root, store=self.store, clock=lambda: self.clock, **kwargs)

    def close(self):
        self.conn.close()
        self._tmp.cleanup()


class Worker:
    """Fake implementer that writes files and reports success."""

    def __init__(self, writes: dict[str, str] | None = None,
                 status: str = "ok", quota_for: str = "",
                 follow_scope: bool = False, quota_times: int = 1,
                 unavailable_for: str = "", unavailable_times: int = 1):
        self.writes = writes if writes is not None else {"src/a.py": "value = 2\n"}
        self.status = status
        self.quota_for = quota_for
        self.quota_times = quota_times
        self.quota_hits = 0
        self.follow_scope = follow_scope
        self.unavailable_for = unavailable_for
        self.unavailable_times = unavailable_times
        self.unavailable_hits = 0
        self.calls: list[dict] = []

    def __call__(self, root, model, prompt, agent, on_session):
        self.calls.append({"model": model, "agent": agent, "prompt": prompt})
        if on_session:
            on_session(f"ses_test_{len(self.calls)}")
        if (self.unavailable_for and model.startswith(self.unavailable_for)
                and self.unavailable_hits < self.unavailable_times):
            self.unavailable_hits += 1
            return runtime.AgentResult(
                "", "unavailable", "", "Transport: ECONNREFUSED: Unable to connect.")
        if (self.quota_for and model.startswith(self.quota_for)
                and self.quota_hits < self.quota_times):
            self.quota_hits += 1
            return runtime.AgentResult("", "quota", "", "usage limit exceeded")
        if self.status != "ok":
            return runtime.AgentResult("", self.status, "", "session failed")
        writes = self.writes
        if self.follow_scope:
            scope = prompt.split("Writable paths (never touch anything else): ", 1)[1]
            scope = scope.splitlines()[0].split(",")[0].strip()
            writes = {scope: f"value for {scope}\n"}
        for name, text in writes.items():
            path = Path(root) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return runtime.AgentResult(f"ses_test_{len(self.calls)}", "ok", "done", "")


class Reviewer:
    def __init__(self, text="Review looks correct.\nREVIEW_APPROVED",
                 unavailable_for: str = ""):
        self.text = text
        self.calls = 0
        self.models: list[str] = []
        self.unavailable_for = unavailable_for

    def __call__(self, root, model, prompt, on_session):
        self.calls += 1
        self.models.append(model)
        if self.unavailable_for and model.startswith(self.unavailable_for):
            return runtime.AgentResult(
                "ses_rev", "unavailable", "",
                "Transport: ECONNREFUSED: Unable to connect.")
        return runtime.AgentResult("ses_rev", "ok", self.text, "")


def proven(ok: bool = True):
    def verify(root, command):
        return {"command": command, "exit_code": 0 if ok else 1,
                "output": "ok" if ok else "boom", "ok": ok}
    return verify


class SupervisorTests(unittest.TestCase):
    def make(self, cards, done=DONE_TEXT):
        repo = Repo(cards, done)
        self.addCleanup(repo.close)
        return repo

    def test_explicit_qwen_launch_uses_exact_packet_without_running_controller(self):
        repo = self.make([card("T1.1", scope="src/a.py", what="target"),
                          card("T1.2", scope="src/b.py", what="other")])
        worker = Worker(writes={})
        supervisor = repo.supervisor(dispatch=worker)
        sessions = []
        result = supervisor.launch_qwen("T1.1", approved=True,
                                        on_session=sessions.append)
        self.assertEqual(result.status, "ok")
        self.assertEqual(sessions, ["ses_test_1"])
        self.assertEqual(len(worker.calls), 1)
        self.assertEqual(worker.calls[0]["model"], runtime.QWEN)
        self.assertEqual(worker.calls[0]["agent"], "tf2hu-worker")
        prompt = worker.calls[0]["prompt"]
        self.assertIn("task: T1.1\nwhat: target\n", prompt)
        self.assertIn("scope: src/a.py\nverify: unit\n", prompt)
        self.assertNotIn("T1.2", prompt)
        self.assertNotIn("what: other", prompt)
        self.assertIn("Do not delegate", prompt)
        self.assertIn("subagent", prompt)
        self.assertEqual(repo.store.get("T1.1")["phase"], "working")
        self.assertEqual(repo.store.get("T1.1")["session_id"], "ses_test_1")
        self.assertEqual(dev_supervisor.json.loads(repo.store.get("T1.1")["detail"])
                         ["launch_status"], "ok")
        with self.assertRaisesRegex(dev_supervisor.SupervisorError, "active"):
            supervisor.launch_qwen("T1.1", approved=True)
        with contextlib.closing(sqlite3.connect(repo.root / "state/tf2hu.db")) as conn:
            other = dev_supervisor.Supervisor(
                repo.root, orchestrator=runtime.DEEPSEEK, store=queue.QueueStore(conn),
                dispatch=lambda *args: self.fail("duplicate launch"))
            with self.assertRaisesRegex(dev_supervisor.SupervisorError, "active"):
                other.launch_qwen("T1.2", approved=True)
        self.assertEqual(len(worker.calls), 1)
        self.assertEqual(repo.commits(), 1)

    def test_qwen_claim_is_durable_before_fake_dispatch(self):
        repo = self.make([card("T1.1"), card("T1.2", scope="src/b.py")])
        task = queue.load_tasks(repo.root / "WORK.md", repo.root / "DONE.md")[0]
        seen = []

        def dispatch(root, model, prompt, agent, on_session):
            with contextlib.closing(sqlite3.connect(repo.root / "state/tf2hu.db")) as conn:
                row = queue.QueueStore(conn).get("T1.1")
            seen.append(row)
            return runtime.AgentResult("ses_one", "ok", "done", "")

        supervisor = repo.supervisor(dispatch=dispatch)
        supervisor.launch_qwen("T1.1", approved=True)
        self.assertEqual(seen[0]["task_hash"], queue.task_hash(task))
        self.assertEqual(seen[0]["phase"], "working")
        self.assertEqual(seen[0]["base_commit"], repo.head())
        self.assertEqual(supervisor.run_once()["outcome"], "stopped")

    def test_qwen_callback_failure_preserves_claim_and_session_id(self):
        repo = self.make([card("T1.1")])
        calls = []

        def dispatch(root, model, prompt, agent, on_session):
            on_session("ses_observed")
            return runtime.AgentResult("ses_observed", "ok", "done", "")

        def fail(session_id):
            calls.append(session_id)
            raise RuntimeError("callback failed")

        supervisor = repo.supervisor(dispatch=dispatch)
        with self.assertRaisesRegex(RuntimeError, "callback failed"):
            supervisor.launch_qwen("T1.1", approved=True, on_session=fail)
        self.assertEqual(calls, ["ses_observed"])
        self.assertEqual(repo.store.get("T1.1")["session_id"], "ses_observed")
        self.assertEqual(dev_supervisor.json.loads(repo.store.get("T1.1")["detail"])
                         ["launch_status"], "unknown")
        with self.assertRaisesRegex(dev_supervisor.SupervisorError, "active"):
            supervisor.launch_qwen("T1.1", approved=True)
        self.assertEqual(supervisor.run_once()["outcome"], "stopped")

    def test_qwen_launch_rejects_unapproved_unknown_or_unready_tasks(self):
        repo = self.make([card("T1.1"), card("T1.2", needs="T1.1",
                                        scope="src/b.py"),
                          card("T1.3", kind="HUMAN", scope="src/c.py")])
        worker = Worker(writes={})
        supervisor = repo.supervisor(dispatch=worker)
        for task_id, approved in (("T1.1", False), ("T9.9", True),
                                  ("T1.2", True), ("T1.3", True)):
            with self.subTest(task_id=task_id, approved=approved):
                with self.assertRaises(dev_supervisor.SupervisorError):
                    supervisor.launch_qwen(task_id, approved=approved)
        self.assertEqual(worker.calls, [])

    def test_qwen_launch_rejects_concurrent_invocation_and_existing_claim(self):
        repo = self.make([card("T1.1"), card("T1.2", scope="src/b.py")])
        attempts = []
        supervisor = None

        def dispatch(root, model, prompt, agent, on_session):
            try:
                supervisor.launch_qwen("T1.2", approved=True)
            except dev_supervisor.SupervisorError as exc:
                attempts.append(str(exc))
            return runtime.AgentResult("ses_one", "ok", "done", "")

        supervisor = repo.supervisor(dispatch=dispatch)
        supervisor.launch_qwen("T1.1", approved=True)
        self.assertEqual(len(attempts), 1)
        self.assertIn("concurrent", attempts[0])
        with self.assertRaisesRegex(dev_supervisor.SupervisorError, "active"):
            supervisor.launch_qwen("T1.2", approved=True)

    def test_qwen_launch_does_not_revive_blocked_card(self):
        repo = self.make([card("T1.1")])
        task = queue.load_tasks(repo.root / "WORK.md", repo.root / "DONE.md")[0]
        self.assertTrue(repo.store.claim(task, repo.head()))
        repo.store.update(task.id, phase="blocked")
        worker = Worker(writes={})
        with self.assertRaisesRegex(dev_supervisor.SupervisorError, "ready"):
            repo.supervisor(dispatch=worker).launch_qwen("T1.1", approved=True)
        self.assertEqual(worker.calls, [])

    def test_run_once_refuses_dispatch_while_another_supervisor_launches(self):
        repo = self.make([card("T1.1"), card("T1.2", scope="src/b.py")])
        other_worker = Worker(writes={})
        other = repo.supervisor(dispatch=other_worker)
        outcomes = []

        def dispatch(root, model, prompt, agent, on_session):
            outcomes.append(other.run_once())
            return runtime.AgentResult("ses_one", "ok", "done", "")

        first = repo.supervisor(dispatch=dispatch)
        first.launch_qwen("T1.2", approved=True)
        self.assertEqual(outcomes[0]["outcome"], "stopped")
        self.assertEqual(other_worker.calls, [])
        self.assertIsNone(repo.store.get("T1.1"))

    def test_unconfirmed_session_retains_lease_across_supervisor_instances(self):
        repo = self.make([card("T1.1"), card("T1.2", scope="src/b.py")])
        first = repo.supervisor(dispatch=lambda *args: runtime.AgentResult(
            "ses_unconfirmed", "timeout", "", "still active", cancel="unconfirmed"))
        result = first.launch_qwen("T1.1", approved=True)
        self.assertTrue(result.retain_lease)
        conn = sqlite3.connect(repo.root / "state/tf2hu.db")
        self.addCleanup(conn.close)
        worker = Worker(writes={})
        other = dev_supervisor.Supervisor(
            repo.root, orchestrator=runtime.DEEPSEEK, store=queue.QueueStore(conn),
            dispatch=worker, cancel=lambda *args: self.fail("must not cancel implicitly"))
        with self.assertRaisesRegex(dev_supervisor.SupervisorError, "active"):
            other.launch_qwen("T1.2", approved=True)
        self.assertEqual(other.run_once()["outcome"], "stopped")
        self.assertEqual(worker.calls, [])

    def test_happy_path_commits_scope_and_moves_one_card(self):
        repo = self.make([card()])
        worker, reviewer = Worker(), Reviewer()
        result = repo.supervisor(dispatch=worker, review=reviewer,
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        work = (repo.root / "WORK.md").read_text()
        done = (repo.root / "DONE.md").read_text()
        self.assertNotIn("| T1.1 |", work)
        self.assertIn("| T1.1 |", done)
        self.assertIn("unit -> exit 0", done)
        self.assertEqual(worker.calls[0]["agent"], "tf2hu-worker")
        files = repo.git("show", "--name-only", "--format=", "HEAD~1").stdout.split()
        self.assertEqual(files, ["src/a.py"])
        trackers = repo.git("show", "--name-only", "--format=", "HEAD").stdout.split()
        self.assertEqual(sorted(trackers), ["DONE.md", "WORK.md"])
        self.assertIn("record verified completion",
                      repo.git("log", "-1", "--format=%s").stdout)

    def test_preexisting_dirty_file_is_preserved_and_not_blocking(self):
        repo = self.make([card()])
        (repo.root / "notes.txt").write_text("owner edit\n")
        worker = Worker()
        result = repo.supervisor(dispatch=worker, review=Reviewer(),
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertTrue((repo.root / "notes.txt").exists())
        files = repo.git("show", "--name-only", "--format=", "HEAD~1").stdout.split()
        self.assertEqual(files, ["src/a.py"])

    def test_out_of_scope_change_blocks_and_keeps_the_work(self):
        repo = self.make([card()])
        before = repo.commits()
        worker = Worker({"src/a.py": "ok\n", "src/evil.py": "bad\n"})
        result = repo.supervisor(dispatch=worker, review=Reviewer(),
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "blocked")
        self.assertIn("scope violation", result["detail"])
        self.assertTrue((repo.root / "src/evil.py").exists())
        self.assertEqual(repo.commits(), before)
        self.assertIn("| T1.1 |", (repo.root / "WORK.md").read_text())

    def test_verification_failure_allows_two_repairs_then_blocks(self):
        repo = self.make([card()])
        worker = Worker()
        result = repo.supervisor(dispatch=worker, review=Reviewer(),
                                 verify=proven(False)).run_once()
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(len(worker.calls), 3)
        self.assertIn("verification", result["detail"])
        self.assertEqual(repo.commits(), 1)
        self.assertIn("| T1.1 |", (repo.root / "WORK.md").read_text())

    def test_reviewer_requires_exact_terminal_approval(self):
        repo = self.make([card()])
        worker = Worker()
        result = repo.supervisor(dispatch=worker, verify=proven(),
                                 review=Reviewer("looks fine\nNOT_APPROVED")
                                 ).run_once()
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(len(worker.calls), 3)

    def test_resume_after_crash_in_working_does_not_duplicate_a_writer(self):
        repo = self.make([card()])
        task = queue.load_tasks(repo.root / "WORK.md",
                                repo.root / "DONE.md")[0]
        baseline = {"head": repo.head(), "dirty": []}
        self.assertTrue(repo.store.claim(task, baseline["head"]))
        repo.store.update(task.id, phase="working", session_id="ses_live",
                          detail=dev_supervisor.json.dumps({"baseline": baseline}))
        (repo.root / "src/a.py").write_text("partial\n")
        dispatch = Worker()
        result = repo.supervisor(
            dispatch=dispatch, verify=proven(), review=Reviewer(),
            cancel=lambda root, sid: runtime.CancelResult("unconfirmed", "active")
        ).run_once()
        self.assertEqual(result["outcome"], "blocked")
        self.assertIn("not confirmed stopped", result["detail"])
        self.assertEqual(dispatch.calls, [])

    def test_resume_after_crash_recovers_scoped_changes_without_redispatch(self):
        repo = self.make([card()])
        task = queue.load_tasks(repo.root / "WORK.md", repo.root / "DONE.md")[0]
        baseline = {"head": repo.head(), "dirty": []}
        self.assertTrue(repo.store.claim(task, baseline["head"]))
        repo.store.update(task.id, phase="working", session_id="ses_dead",
                          detail=dev_supervisor.json.dumps({"baseline": baseline}))
        (repo.root / "src/a.py").write_text("recovered\n")
        dispatch = Worker()
        result = repo.supervisor(
            dispatch=dispatch, verify=proven(), review=Reviewer(),
            cancel=lambda root, sid: runtime.CancelResult("confirmed", "terminal")
        ).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(dispatch.calls, [])

    def test_resume_after_crash_in_committing_only_commits(self):
        repo = self.make([card()])
        task = queue.load_tasks(repo.root / "WORK.md", repo.root / "DONE.md")[0]
        baseline = {"head": repo.head(), "dirty": []}
        self.assertTrue(repo.store.claim(task, baseline["head"]))
        repo.store.update(task.id, phase="committing",
                          detail=dev_supervisor.json.dumps(
                              {"baseline": baseline,
                               "proof": {"command": "unit", "exit_code": 0,
                                         "output": "ok", "ok": True}}))
        (repo.root / "src/a.py").write_text("committed after crash\n")
        dispatch = Worker()
        result = repo.supervisor(dispatch=dispatch, verify=proven(),
                                 review=Reviewer()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(dispatch.calls, [])
        self.assertIn("| T1.1 |", (repo.root / "DONE.md").read_text())

    def test_resume_after_crash_in_tracking_only_moves_the_card(self):
        repo = self.make([card()])
        task = queue.load_tasks(repo.root / "WORK.md", repo.root / "DONE.md")[0]
        baseline = {"head": repo.head(), "dirty": []}
        self.assertTrue(repo.store.claim(task, baseline["head"]))
        (repo.root / "src/a.py").write_text("done earlier\n")
        repo.git("add", "--", "src/a.py")
        repo.git("commit", "-q", "-m", "earlier task commit")
        commit = repo.head()
        repo.store.update(task.id, phase="tracking", commit_id=commit,
                          detail=dev_supervisor.json.dumps(
                              {"baseline": baseline,
                               "proof": {"command": "unit", "exit_code": 0,
                                         "output": "ok", "ok": True}}))
        dispatch = Worker()
        result = repo.supervisor(dispatch=dispatch, verify=proven(),
                                 review=Reviewer()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(dispatch.calls, [])
        self.assertEqual(repo.commits(), 3)

    def test_task_already_in_done_is_never_redispatched(self):
        repo = self.make([])
        dispatch = Worker()
        result = repo.supervisor(dispatch=dispatch, verify=proven(),
                                 review=Reviewer()).run_once()
        self.assertEqual(result["outcome"], "idle")
        self.assertEqual(dispatch.calls, [])

    def test_quota_uses_qwen_then_recovers_the_cloud_role(self):
        repo = self.make([card("T1.1"), card("T1.2", scope="src/b.py")])
        worker = Worker(quota_for="openai/", follow_scope=True)
        supervisor = repo.supervisor(dispatch=worker, review=Reviewer(),
                                     verify=proven())
        first = supervisor.run_once()
        self.assertEqual(first["outcome"], "done", first)
        self.assertTrue(worker.calls[0]["model"].startswith("openai/"))
        self.assertEqual(worker.calls[1]["model"], runtime.QWEN)
        self.assertFalse(repo.store.provider_available("openai", repo.clock))
        repo.clock = dev_supervisor.COOLDOWN_SECONDS + 1
        second = supervisor.run_once()
        self.assertEqual(second["outcome"], "done", second)
        self.assertTrue(worker.calls[-1]["model"].startswith("openai/"))

    def test_unavailable_provider_falls_back_to_qwen_for_the_same_attempt(self):
        repo = self.make([card()])
        worker = Worker(unavailable_for="openai/")
        result = repo.supervisor(dispatch=worker, review=Reviewer(),
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertTrue(worker.calls[0]["model"].startswith("openai/"))
        self.assertEqual(worker.calls[1]["model"], runtime.QWEN)
        self.assertFalse(repo.store.provider_available("openai", repo.clock))
        # The persisted attempt counter proves the fallback reused the card's
        # first attempt: a fallback that burned an attempt would record 2.
        self.assertEqual(repo.store.get("T1.1")["attempts"], 1)
        self.assertNotIn("| T1.1 |", (repo.root / "WORK.md").read_text())
        self.assertIn("| T1.1 |", (repo.root / "DONE.md").read_text())

    def test_unavailable_cooldown_expires_and_recovers_the_cloud_role(self):
        repo = self.make([card("T1.1"), card("T1.2", scope="src/b.py")])
        worker = Worker(unavailable_for="openai/", follow_scope=True)
        supervisor = repo.supervisor(dispatch=worker, review=Reviewer(),
                                     verify=proven())
        first = supervisor.run_once()
        self.assertEqual(first["outcome"], "done", first)
        self.assertTrue(worker.calls[0]["model"].startswith("openai/"))
        self.assertEqual(worker.calls[1]["model"], runtime.QWEN)
        self.assertFalse(repo.store.provider_available("openai", repo.clock))
        repo.clock = dev_supervisor.COOLDOWN_SECONDS + 1
        second = supervisor.run_once()
        self.assertEqual(second["outcome"], "done", second)
        self.assertTrue(worker.calls[-1]["model"].startswith("openai/"))

    def test_unavailable_review_falls_back_to_qwen_without_a_repair(self):
        repo = self.make([card()])
        worker = Worker()
        reviewer = Reviewer(unavailable_for="openai/")
        result = repo.supervisor(dispatch=worker, review=reviewer,
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(len(worker.calls), 1)
        self.assertEqual(reviewer.calls, 2)
        self.assertTrue(reviewer.models[0].startswith("openai/"))
        self.assertEqual(reviewer.models[1], runtime.QWEN)
        self.assertFalse(repo.store.provider_available("openai", repo.clock))
        self.assertNotIn("| T1.1 |", (repo.root / "WORK.md").read_text())
        self.assertIn("| T1.1 |", (repo.root / "DONE.md").read_text())

    def test_gpu_card_runs_through_the_job_seam_without_an_agent(self):
        repo = self.make([card("T7.1", scope="-", kind="GPU",
                               command="python3 -c 'pass'")])
        dispatch = Worker()
        jobs = []

        def job(root, command):
            jobs.append(command)
            return runtime.JobResult("ok", 0, "")

        result = repo.supervisor(dispatch=dispatch, verify=proven(),
                                 review=Reviewer(), job=job).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(jobs, ["python3 -c 'pass'"])
        self.assertEqual(dispatch.calls, [])

    def test_gpu_card_without_a_command_stays_blocked(self):
        repo = self.make([card("T7.2", scope="-", kind="GPU", command="-")])
        result = repo.supervisor(dispatch=Worker(), verify=proven(),
                                 review=Reviewer()).run_once()
        self.assertEqual(result["outcome"], "blocked")
        self.assertIn("no executable command", result["detail"])

    def test_git_lease_contention_stops_without_corruption(self):
        repo = self.make([card()])
        lock = repo.root / "state/dev_git.lock"
        import fcntl
        handle = lock.open("a+")
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            result = repo.supervisor(dispatch=Worker(), verify=proven(),
                                     review=Reviewer()).run_once()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
        self.assertEqual(result["outcome"], "stopped")
        self.assertEqual(repo.commits(), 1)
        self.assertIn("| T1.1 |", (repo.root / "WORK.md").read_text())

    def test_run_until_idle_terminates_across_blocked_and_done(self):
        repo = self.make([card("T1.1"), card("T1.2", scope="src/b.py")])
        calls = {"n": 0}

        def verify(root, command):
            calls["n"] += 1
            ok = calls["n"] > 3
            return {"command": command, "exit_code": 0 if ok else 1,
                    "output": "ok" if ok else "boom", "ok": ok}

        results = repo.supervisor(dispatch=Worker(follow_scope=True),
                                  review=Reviewer(), verify=verify).run_until_idle()
        outcomes = [item["outcome"] for item in results]
        self.assertIn("blocked", outcomes)
        self.assertIn("done", outcomes)
        self.assertEqual(outcomes[-1], "idle")
        self.assertLessEqual(len(results), 8)

    def test_status_reports_active_and_completed(self):
        repo = self.make([card()])
        repo.supervisor(dispatch=Worker(), verify=proven(),
                        review=Reviewer()).run_once()
        status = repo.supervisor(dispatch=Worker(), verify=proven(),
                                 review=Reviewer()).status()
        self.assertEqual(status["active"], [])
        self.assertEqual(status["ready"], [])


if __name__ == "__main__":
    unittest.main()


class LocalOnlyTests(unittest.TestCase):
    def test_local_orchestrator_keeps_qwen_as_the_only_worker(self):
        TEMPLATES.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEMPLATES) as tmp:
            repo = Repo([card()])
            try:
                worker = Worker()
                result = repo.supervisor(orchestrator="local", approved=True,
                                         dispatch=worker,
                                         verify=proven(), review=Reviewer()).run_once()
                self.assertEqual(result["outcome"], "done", result)
                self.assertEqual(worker.calls[0]["model"], runtime.QWEN)
            finally:
                repo.close()


class CpuAutopilotTests(unittest.TestCase):
    """CPU-only queue selection must never claim or execute a GPU/HUMAN card."""

    def test_cpu_mode_skips_gpu_and_human_without_stalling_ready_cpu(self):
        repo = Repo([
            card("T1.1", scope="src/gpu.py", kind="GPU", command="echo run"),
            card("T1.2", scope="src/a.py", kind="CPU"),
            card("T1.3", scope="src/human.py", kind="HUMAN"),
        ])
        try:
            worker = Worker()
            ctrl = repo.supervisor(orchestrator="local", cpu_only=True,
                                   approved=True,
                                   dispatch=worker, verify=proven(), review=Reviewer())
            results = ctrl.run_until_idle()
            self.assertEqual([r["outcome"] for r in results], ["done", "idle"])
            self.assertEqual(worker.calls[0]["model"], runtime.QWEN)
            self.assertEqual(len(worker.calls), 1)
            self.assertEqual(repo.store.get("T1.1"), None)
            self.assertEqual(repo.store.get("T1.3"), None)
            self.assertIsNotNone(repo.store.get("T1.2"))
        finally:
            repo.close()

    def test_cpu_mode_stops_on_previously_claimed_gpu(self):
        repo = Repo([card("T1.1", scope="src/gpu.py", kind="GPU", command="echo run"),
                     card("T1.2", scope="src/a.py", kind="CPU")])
        try:
            tasks = queue.load_tasks(repo.root / "WORK.md", repo.root / "DONE.md")
            assert repo.store.claim(tasks[0], repo.head())
            ctrl = repo.supervisor(orchestrator="local", cpu_only=True,
                                   approved=True,
                                   dispatch=lambda *a: self.fail("must not dispatch"))
            result = ctrl.run_once()
            self.assertEqual(result["outcome"], "stopped")
            self.assertEqual(result["task_id"], "T1.1")
            self.assertEqual(repo.store.get("T1.2"), None)
        finally:
            repo.close()


class SessionContextTests(unittest.TestCase):
    """Session instructions are minimal: the bounded packet plus capped,
    targeted Serena and Agent Memory excerpts; never whole trackers, AGENTS
    or logs concatenated into the prompt."""

    def make(self, cards):
        repo = Repo(cards)
        self.addCleanup(repo.close)
        return repo

    def _dispatch_capture(self, writes):
        captured = []

        def dispatch(root, model, prompt, agent, on_session):
            captured.append(prompt)
            for name, text in (writes or {}).items():
                path = Path(root) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            return runtime.AgentResult("ses_one", "ok", "done", "")

        return dispatch, captured

    def test_prompt_carries_targeted_serena_and_relevant_memory(self):
        repo = self.make([card()])
        serena = "def foo(): ...\n"
        memory = "Qwen is the only worker when no cloud quota is available.\n"
        dispatch, captured = self._dispatch_capture({"src/a.py": "value = 2\n"})
        repo.supervisor(dispatch=dispatch, verify=proven(), review=Reviewer(),
                        serena=lambda task: serena,
                        memory=lambda task: memory).run_once()
        self.assertEqual(len(captured), 1)
        prompt = captured[0]
        self.assertIn(serena.strip(), prompt)
        self.assertIn(memory.strip(), prompt)
        self.assertIn("Targeted Serena", prompt)
        self.assertIn("Relevant Agent Memory", prompt)

    def test_per_tool_excerpts_are_capped_independently(self):
        repo = self.make([card()])
        serena = "S" * (dev_supervisor.SERENA_CAP + 500)
        memory = "M" * (dev_supervisor.MEMORY_CAP + 500)
        dispatch, captured = self._dispatch_capture({"src/a.py": "value = 2\n"})
        repo.supervisor(dispatch=dispatch, verify=proven(), review=Reviewer(),
                        serena=lambda task: serena,
                        memory=lambda task: memory).run_once()
        prompt = captured[0]
        self.assertIn("S" * dev_supervisor.SERENA_CAP, prompt)
        self.assertNotIn("S" * (dev_supervisor.SERENA_CAP + 1), prompt)
        self.assertIn("M" * dev_supervisor.MEMORY_CAP, prompt)
        self.assertNotIn("M" * (dev_supervisor.MEMORY_CAP + 1), prompt)
        self.assertIn("excerpt capped", prompt)

    def test_prompt_never_concatenates_trackers_agents_or_logs(self):
        repo = self.make([card("T1.1", scope="src/a.py", what="target change"),
                          card("T1.2", scope="src/b.py", what="other card")])
        (repo.root / "AGENTS.md").write_text("AGENTS_CONTRACT_ONLY\n")
        (repo.root / "log.txt").write_text("LOG_STREAM_ONLY\n")
        dispatch, captured = self._dispatch_capture({"src/a.py": "value = 2\n"})
        repo.supervisor(dispatch=dispatch, verify=proven(),
                        review=Reviewer()).run_once()
        prompt = captured[0]
        self.assertIn("target change", prompt)
        self.assertNotIn("other card", prompt)
        self.assertNotIn("AGENTS_CONTRACT_ONLY", prompt)
        self.assertNotIn("LOG_STREAM_ONLY", prompt)

    def test_builder_caps_each_tool_excerpt_without_a_supervisor(self):
        task = queue.Task("T1.1", "change", "because", (), ("src/a.py",), "CPU",
                          "", "unit", "", "| T1.1 |")
        prompt = dev_supervisor.build_session_instructions(
            task, Path("/repo"),
            serena="S" * (dev_supervisor.SERENA_CAP + 100),
            memory="M" * (dev_supervisor.MEMORY_CAP + 100))
        self.assertIn("S" * dev_supervisor.SERENA_CAP, prompt)
        self.assertNotIn("S" * (dev_supervisor.SERENA_CAP + 1), prompt)
        self.assertIn("M" * dev_supervisor.MEMORY_CAP, prompt)
        self.assertNotIn("M" * (dev_supervisor.MEMORY_CAP + 1), prompt)

    def test_builder_omits_absent_tool_excerpts(self):
        task = queue.Task("T1.1", "change", "because", (), ("src/a.py",), "CPU",
                          "", "unit", "", "| T1.1 |")
        prompt = dev_supervisor.build_session_instructions(task, Path("/repo"))
        self.assertIn("Implement exactly task T1.1", prompt)
        self.assertIn("Writable paths (never touch anything else): src/a.py", prompt)
        self.assertNotIn("Targeted Serena", prompt)
        self.assertNotIn("Relevant Agent Memory", prompt)
        self.assertIn("do not read complete trackers", prompt)


class SessionCheckpointTests(unittest.TestCase):
    """A finished task leaves a recoverable checkpoint in the ledger before
    the supervisor attempts the next task: exact task ID, run/session ID,
    verification result and commit, readable by a restarted supervisor."""

    def make(self, cards):
        repo = Repo(cards)
        self.addCleanup(repo.close)
        return repo

    def _fresh_supervisor(self, repo, **kwargs):
        conn = sqlite3.connect(repo.root / "state/tf2hu.db")
        self.addCleanup(conn.close)
        return dev_supervisor.Supervisor(
            repo.root, orchestrator=runtime.DEEPSEEK,
            store=queue.QueueStore(conn), **kwargs)

    def test_completed_task_persists_recoverable_checkpoint(self):
        repo = self.make([card()])
        result = repo.supervisor(dispatch=Worker(), review=Reviewer(),
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        code_commit = repo.git("rev-parse", "HEAD~1").stdout.strip()
        base_commit = repo.git("rev-parse", "HEAD~2").stdout.strip()
        checkpoint = self._fresh_supervisor(repo).checkpoint("T1.1")
        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint["task_id"], "T1.1")
        self.assertEqual(checkpoint["session_id"], "ses_test_1")
        self.assertEqual(checkpoint["commit"], code_commit)
        self.assertEqual(checkpoint["base_commit"], base_commit)
        self.assertEqual(checkpoint["verification"]["command"], "unit")
        self.assertEqual(checkpoint["verification"]["exit_code"], 0)
        self.assertTrue(checkpoint["verification"]["ok"])
        row = repo.store.get("T1.1")
        self.assertEqual(row["phase"], "complete")
        self.assertEqual(row["commit_id"], repo.head())

    def test_checkpoint_is_persisted_before_the_next_task_is_attempted(self):
        repo = self.make([card("T1.1"), card("T1.2", scope="src/b.py")])
        seen = []
        calls = []

        def dispatch(root, model, prompt, agent, on_session):
            calls.append(prompt)
            on_session(f"ses_cp_{len(calls)}")
            if "task T1.2" in prompt:
                # While the second task is being dispatched, the first
                # task's checkpoint must already be recoverable.
                with contextlib.closing(
                        sqlite3.connect(repo.root / "state/tf2hu.db")) as conn:
                    row = queue.QueueStore(conn).get("T1.1")
                seen.append(dev_supervisor.json.loads(row["detail"])
                            ["checkpoint"])
                (root / "src/b.py").write_text("b = 2\n")
            else:
                (root / "src/a.py").write_text("a = 2\n")
            return runtime.AgentResult(f"ses_cp_{len(calls)}", "ok", "done", "")

        results = repo.supervisor(dispatch=dispatch, review=Reviewer(),
                                  verify=proven()).run_until_idle()
        self.assertEqual([item["outcome"] for item in results],
                         ["done", "done", "idle"], results)
        self.assertEqual(len(seen), 1)
        checkpoint = seen[0]
        self.assertEqual(checkpoint["task_id"], "T1.1")
        self.assertEqual(checkpoint["session_id"], "ses_cp_1")
        self.assertTrue(checkpoint["verification"]["ok"])
        # Five commits now: seed, T1.1 code, T1.1 tracker, T1.2 code,
        # T1.2 tracker, so T1.1's code commit is HEAD~3.
        self.assertEqual(checkpoint["commit"],
                         repo.git("rev-parse", "HEAD~3").stdout.strip())

    def test_restart_between_tasks_recovers_checkpoint_without_redispatch(self):
        repo = self.make([card()])
        repo.supervisor(dispatch=Worker(), review=Reviewer(),
                        verify=proven()).run_once()
        restarted = self._fresh_supervisor(
            repo, dispatch=lambda *args: self.fail("must not redispatch"))
        checkpoint = restarted.checkpoint("T1.1")
        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint["task_id"], "T1.1")
        self.assertEqual(checkpoint["session_id"], "ses_test_1")
        self.assertTrue(checkpoint["verification"]["ok"])
        result = restarted.run_once()
        self.assertEqual(result["outcome"], "idle", result)
        self.assertEqual(repo.store.get("T1.1")["phase"], "complete")

    def test_checkpoint_survives_crash_after_the_tracker_commit(self):
        repo = self.make([card()])
        task = queue.load_tasks(repo.root / "WORK.md",
                                repo.root / "DONE.md")[0]
        baseline = {"head": repo.head(), "dirty": []}
        self.assertTrue(repo.store.claim(task, baseline["head"]))
        (repo.root / "src/a.py").write_text("done earlier\n")
        repo.git("add", "--", "src/a.py")
        repo.git("commit", "-q", "-m", "earlier task commit")
        code_commit = repo.head()
        repo.store.update(task.id, phase="tracking", commit_id=code_commit,
                          detail=dev_supervisor.json.dumps(
                              {"baseline": baseline,
                               "proof": {"command": "unit", "exit_code": 0,
                                         "output": "ok", "ok": True}}))
        result = repo.supervisor(dispatch=Worker(), verify=proven(),
                                 review=Reviewer()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        checkpoint = self._fresh_supervisor(repo).checkpoint("T1.1")
        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint["task_id"], "T1.1")
        self.assertEqual(checkpoint["commit"], code_commit)
        self.assertEqual(checkpoint["verification"]["exit_code"], 0)
        self.assertTrue(checkpoint["verification"]["ok"])

    def test_gpu_checkpoint_records_not_applicable_verification(self):
        repo = self.make([card("T7.1", scope="-", kind="GPU",
                               command="python3 -c 'pass'")])
        result = repo.supervisor(
            dispatch=Worker(), verify=proven(), review=Reviewer(),
            job=lambda root, command: runtime.JobResult("ok", 0, "")
        ).run_once()
        self.assertEqual(result["outcome"], "done", result)
        checkpoint = self._fresh_supervisor(repo).checkpoint("T7.1")
        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint["verification"],
                         {"status": "not applicable"})
        # A GPU card with no changed files makes no code commit: the
        # checkpoint records the base HEAD, and the tracker commit is HEAD.
        self.assertEqual(checkpoint["commit"],
                         repo.git("rev-parse", "HEAD~1").stdout.strip())

    def test_checkpoint_is_absent_for_unknown_and_unfinished_tasks(self):
        repo = self.make([card()])
        supervisor = repo.supervisor(dispatch=Worker())
        self.assertIsNone(supervisor.checkpoint("T9.9"))
        task = queue.load_tasks(repo.root / "WORK.md",
                                repo.root / "DONE.md")[0]
        self.assertTrue(repo.store.claim(task, repo.head()))
        self.assertIsNone(supervisor.checkpoint("T1.1"))


class SessionResumeTests(unittest.TestCase):
    """A restarted supervisor reopens the persisted ledger state after a
    clean exit or a crash: an active task is reconciled, never
    double-dispatched, and only a verified task is recoverable as complete;
    every tool excerpt forwarded into a prompt stays capped."""

    def make(self, cards):
        repo = Repo(cards)
        self.addCleanup(repo.close)
        return repo

    def _seed(self, repo, task_id, phase, session_id="", **detail_extra):
        """Persist one claimed task in *phase*, as a clean exit would leave it."""

        tasks = queue.load_tasks(repo.root / "WORK.md",
                                 repo.root / "DONE.md")
        task = next(t for t in tasks if t.id == task_id)
        baseline = {"head": repo.head(), "dirty": []}
        self.assertTrue(repo.store.claim(task, baseline["head"]))
        detail = {"baseline": baseline}
        detail.update(detail_extra)
        repo.store.update(task_id, phase=phase, session_id=session_id,
                          detail=dev_supervisor.json.dumps(detail))
        return baseline

    def test_clean_exit_at_verifying_reopens_without_redispatch(self):
        repo = self.make([card()])
        self._seed(repo, "T1.1", "verifying",
                   proof={"command": "unit", "exit_code": 0,
                          "output": "ok", "ok": True})
        (repo.root / "src/a.py").write_text("clean exit work\n")
        dispatch = Worker()
        result = repo.supervisor(dispatch=dispatch, verify=proven(),
                                 review=Reviewer()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(dispatch.calls, [])
        self.assertIn("| T1.1 |", (repo.root / "DONE.md").read_text())

    def test_clean_exit_at_reviewing_reopens_without_redispatch(self):
        repo = self.make([card()])
        self._seed(repo, "T1.1", "reviewing",
                   proof={"command": "unit", "exit_code": 0,
                          "output": "ok", "ok": True})
        (repo.root / "src/a.py").write_text("review pending\n")
        dispatch = Worker()
        result = repo.supervisor(dispatch=dispatch, verify=proven(),
                                 review=Reviewer()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(dispatch.calls, [])

    def test_clean_exit_at_working_without_changes_dispatches_exactly_once(self):
        repo = self.make([card()])
        self._seed(repo, "T1.1", "working", session_id="ses_clean")
        dispatch = Worker()
        result = repo.supervisor(
            dispatch=dispatch, verify=proven(), review=Reviewer(),
            cancel=lambda root, sid: runtime.CancelResult("confirmed",
                                                          "stopped")
        ).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(len(dispatch.calls), 1)
        self.assertEqual(repo.store.get("T1.1")["attempts"], 2)

    def test_unverified_task_is_never_reported_complete(self):
        repo = self.make([card()])
        self._seed(repo, "T1.1", "verifying",
                   proof={"command": "unit", "exit_code": 1,
                          "output": "boom", "ok": False})
        (repo.root / "src/a.py").write_text("failed verify\n")
        dispatch = Worker()
        results = repo.supervisor(dispatch=dispatch, verify=proven(False),
                                  review=Reviewer()).run_until_idle()
        self.assertNotIn("done", [item["outcome"] for item in results])
        self.assertEqual(repo.store.get("T1.1")["phase"], "blocked")
        self.assertNotIn("| T1.1 |", (repo.root / "DONE.md").read_text())
        self.assertIsNone(repo.supervisor().checkpoint("T1.1"))

    def test_verified_task_is_reported_complete_through_its_checkpoint(self):
        repo = self.make([card()])
        result = repo.supervisor(dispatch=Worker(), review=Reviewer(),
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        checkpoint = repo.supervisor().checkpoint("T1.1")
        self.assertIsNotNone(checkpoint)
        self.assertEqual(checkpoint["task_id"], "T1.1")
        self.assertTrue(checkpoint["verification"]["ok"])
        self.assertEqual(checkpoint["commit"],
                         repo.git("rev-parse", "HEAD~1").stdout.strip())
        self.assertEqual(repo.store.get("T1.1")["phase"], "complete")
        self.assertIn("| T1.1 |", (repo.root / "DONE.md").read_text())

    def test_forwarded_verification_excerpt_is_capped(self):
        repo = self.make([card()])
        worker = Worker()

        def failing_verify(root, command):
            return {"command": command, "exit_code": 1,
                    "output": "F" * (dev_supervisor.FORWARD_CAP + 500),
                    "ok": False}

        result = repo.supervisor(dispatch=worker, review=Reviewer(),
                                 verify=failing_verify).run_once()
        self.assertEqual(result["outcome"], "blocked")
        prompts = [call["prompt"] for call in worker.calls]
        self.assertEqual(len(prompts), 3)
        for prompt in prompts[1:]:
            self.assertIn("F" * dev_supervisor.FORWARD_CAP, prompt)
            self.assertNotIn("F" * (dev_supervisor.FORWARD_CAP + 1), prompt)

    def test_forwarded_review_findings_excerpt_is_capped(self):
        repo = self.make([card()])
        worker = Worker()
        findings = "R" * (dev_supervisor.FORWARD_CAP + 500)
        reviewer = Reviewer(findings + "\nREVIEW_CHANGES_REQUIRED")
        result = repo.supervisor(dispatch=worker, review=reviewer,
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(len(worker.calls), 3)
        for prompt in (call["prompt"] for call in worker.calls[1:]):
            self.assertIn("R" * dev_supervisor.FORWARD_CAP, prompt)
            self.assertNotIn("R" * (dev_supervisor.FORWARD_CAP + 1), prompt)

    def test_review_prompt_diff_excerpt_is_capped(self):
        repo = self.make([card(scope="src/seed.py")])
        worker = Worker(writes={"src/seed.py":
                                "X" * (dev_supervisor.FORWARD_CAP + 800) + "\n"})
        captured = []

        def review(root, model, prompt, on_session):
            captured.append(prompt)
            return runtime.AgentResult("ses_rev", "ok", "REVIEW_APPROVED", "")

        result = repo.supervisor(dispatch=worker, review=review,
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(len(captured), 1)
        prompt = captured[0]
        self.assertNotIn("X" * (dev_supervisor.FORWARD_CAP + 1), prompt)
        self.assertIn("excerpt capped", prompt)


class SessionSafetyTests(unittest.TestCase):
    """Safety slice of D0.7.session: no silent Qwen activation, the GPU
    lease stays mandatory, preflight is never started directly or
    indirectly, and unknown token usage is recorded honestly (never 0)."""

    def make(self, cards):
        repo = Repo(cards)
        self.addCleanup(repo.close)
        return repo

    def test_local_queue_work_requires_explicit_owner_approval(self):
        repo = self.make([card()])
        worker = Worker()
        result = repo.supervisor(orchestrator="local",
                                 dispatch=worker).run_once()
        self.assertEqual(result["outcome"], "stopped")
        self.assertIn("approval", result["detail"])
        self.assertEqual(worker.calls, [])
        self.assertIsNone(repo.store.get("T1.1"))

    def test_local_queue_work_dispatches_when_owner_approved(self):
        repo = self.make([card()])
        worker = Worker()
        result = repo.supervisor(orchestrator="local", approved=True,
                                 dispatch=worker, verify=proven(),
                                 review=Reviewer()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        self.assertEqual(worker.calls[0]["model"], runtime.QWEN)

    def test_gpu_lease_busy_blocks_without_forcing_the_job(self):
        repo = self.make([card("T7.1", scope="-", kind="GPU",
                               command="python3 -c 'pass'")])
        jobs = []

        def job(root, command):
            jobs.append(command)
            return runtime.JobResult("busy", None,
                                     "GPU lease is held by another job")

        result = repo.supervisor(dispatch=Worker(), verify=proven(),
                                 review=Reviewer(), job=job).run_once()
        self.assertEqual(result["outcome"], "blocked")
        self.assertIn("busy", result["detail"])
        self.assertEqual(jobs, ["python3 -c 'pass'"])
        self.assertNotIn("| T7.1 |", (repo.root / "DONE.md").read_text())

    def test_unknown_token_usage_is_recorded_not_zero(self):
        repo = self.make([card()])
        worker = Worker()
        result = repo.supervisor(dispatch=worker, review=Reviewer(),
                                 verify=proven()).run_once()
        self.assertEqual(result["outcome"], "done", result)
        detail = dev_supervisor.json.loads(repo.store.get("T1.1")["detail"])
        self.assertEqual(detail["token_usage"], "unknown")
        self.assertNotEqual(detail["token_usage"], "0")

    def test_launch_qwen_records_unknown_token_usage(self):
        repo = self.make([card()])
        worker = Worker(writes={})
        repo.supervisor(dispatch=worker).launch_qwen("T1.1", approved=True)
        detail = dev_supervisor.json.loads(repo.store.get("T1.1")["detail"])
        self.assertEqual(detail["token_usage"], "unknown")

    def test_supervisor_module_never_pulls_in_preflight(self):
        import importlib
        import sys
        removed = sys.modules.pop("qa.preflight", None)
        try:
            import run.dev_supervisor as ds
            importlib.reload(ds)
            self.assertNotIn("qa.preflight", sys.modules)
        finally:
            if removed is not None:
                sys.modules["qa.preflight"] = removed

    def test_worker_prompt_forbids_running_preflight(self):
        task = queue.Task("T1.1", "change", "because", (), ("src/a.py",), "CPU",
                          "", "unit", "", "| T1.1 |")
        prompt = dev_supervisor.build_session_instructions(task, Path("/repo"))
        self.assertIn("Do not run qa/preflight.py", prompt)
