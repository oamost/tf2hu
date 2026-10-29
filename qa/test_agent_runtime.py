"""Fresh-session OpenCode runtime tests with a fake subprocess boundary."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from run import agent_runtime

ROOT = Path(__file__).resolve().parents[1]
SID = "ses_1"


def step_start(session=SID):
    return {"type": "step_start", "timestamp": 1, "sessionID": session,
            "part": {"id": "prt_1", "sessionID": session, "messageID": "msg_1",
                     "type": "step-start"}}


def text(value, session=SID):
    return {"type": "text", "timestamp": 2, "sessionID": session,
            "part": {"id": "prt_2", "sessionID": session, "messageID": "msg_1",
                     "type": "text", "text": value,
                     "time": {"start": 1, "end": 2}}}


def step_finish(reason="stop", session=SID):
    return {"type": "step_finish", "timestamp": 3, "sessionID": session,
            "part": {"id": "prt_3", "sessionID": session, "messageID": "msg_1",
                     "type": "step-finish", "reason": reason, "cost": 0,
                     "tokens": {"input": 1, "output": 1}}}


def error_event(error, session=SID):
    return {"type": "error", "timestamp": 4, "sessionID": session, "error": error}


class FakeRunner:
    def __init__(self, stdout="", stderr="", returncode=0, timeout=False):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode
        self.timeout = timeout
        self.calls = []

    def __call__(self, cmd, *, cwd, env, timeout):
        self.calls.append({"cmd": cmd, "cwd": cwd, "env": env, "timeout": timeout})
        if self.timeout:
            raise subprocess.TimeoutExpired(cmd, timeout, output=self.stdout,
                                            stderr=self.stderr)
        return SimpleNamespace(returncode=self.returncode, stdout=self.stdout,
                               stderr=self.stderr)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def run_events(self, events, *, returncode=0, stderr="", runner=None):
        stdout = "\n".join(json.dumps(event) for event in events)
        runner = runner or FakeRunner(stdout, stderr, returncode)
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "do the task",
            timeout=30, runner=runner)
        return result, runner

    # -- structured parsing -------------------------------------------------

    def test_v2_shapes_parse_to_success_text_and_session(self):
        result, _ = self.run_events([
            step_start(),
            text("first answer"),
            text("second paragraph"),
            step_finish("stop"),
        ])
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.session_id, SID)
        self.assertEqual(result.text, "first answer\nsecond paragraph")
        self.assertEqual(result.error, "")

    def test_tool_calls_finish_is_not_terminal(self):
        result, _ = self.run_events([
            step_start(), text("calling a tool"), step_finish("tool-calls")])
        self.assertEqual(result.status, "error")
        self.assertIn("terminal", result.error.lower())

    def test_missing_session_id_fails(self):
        result, _ = self.run_events([
            step_start(""),
            text("answer", ""),
            step_finish("stop", ""),
        ])
        self.assertEqual(result.status, "error")
        self.assertIn("session", result.error.lower())
        self.assertEqual(result.text, "answer")

    def test_missing_terminal_event_fails(self):
        result, _ = self.run_events([step_start(), text("partial")])
        self.assertEqual(result.status, "error")
        self.assertIn("terminal", result.error.lower())
        self.assertEqual(result.text, "partial")

    def test_empty_and_non_json_output_fail(self):
        result, _ = self.run_events([])
        self.assertEqual(result.status, "error")
        self.assertIn("no structured", result.error.lower())
        runner = FakeRunner("not json\nstill not json\n")
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "x", timeout=30, runner=runner)
        self.assertEqual(result.status, "error")

    def test_truncated_finish_fails_even_with_text(self):
        result, _ = self.run_events([
            step_start(), text("cut off"), step_finish("length")])
        self.assertEqual(result.status, "error")
        self.assertIn("truncated", result.error.lower())

    def test_structured_error_with_exit_zero_fails(self):
        result, _ = self.run_events([
            step_start(), text("done"),
            error_event({"type": "provider.transport", "message": "socket closed"}),
            step_finish("stop"),
        ])
        self.assertEqual(result.status, "error")
        self.assertIn("socket closed", result.error)

    def test_nonzero_exit_with_terminal_fails(self):
        result, _ = self.run_events(
            [step_start(), text("done"), step_finish("stop")], returncode=2)
        self.assertEqual(result.status, "error")
        self.assertIn("2", result.error)

    # -- quota classification ----------------------------------------------

    def test_structured_quota_with_exit_zero_is_quota(self):
        result, _ = self.run_events([
            step_start(), text("working"),
            error_event({"type": "provider.quota",
                         "message": "usage limit reached"}),
        ])
        self.assertEqual(result.status, "quota")
        self.assertEqual(result.session_id, SID)

    def test_structured_quota_code_with_nonzero_exit_is_quota(self):
        result, _ = self.run_events([
            error_event({"type": "provider.quota",
                         "message": "limit",
                         "response": {"body": json.dumps(
                             {"error": {"code": "subscription_sharing_usage_limit_exceeded"}})}}),
        ], returncode=1)
        self.assertEqual(result.status, "quota")

    def test_rate_limit_error_type_is_quota(self):
        result, _ = self.run_events([
            error_event({"type": "provider.rate-limit", "message": "slow down",
                         "status": 429}),
        ], returncode=1)
        self.assertEqual(result.status, "quota")

    def test_transport_error_mentioning_quota_is_not_exhaustion(self):
        result, _ = self.run_events([
            step_start(),
            error_event({"type": "provider.transport",
                         "message": "quota check unavailable while socket closed"}),
        ], returncode=1)
        self.assertEqual(result.status, "error")

    def test_assistant_text_and_stderr_mentioning_quota_are_not_quota(self):
        result, _ = self.run_events([
            step_start(), text("quota: the remaining budget looks fine"),
            step_finish("stop"),
        ], stderr="usage_limit_exceeded is just a word here\n")
        self.assertEqual(result.status, "ok")

    # -- invocation contract -------------------------------------------------

    def test_fresh_session_command_environment_and_cwd(self):
        result, runner = self.run_events([
            step_start(), text("ok"), step_finish("stop")])
        self.assertEqual(result.status, "ok")
        call = runner.calls[0]
        self.assertEqual(call["cmd"], [
            "opencode", "run",
            "--model", agent_runtime.DEEPSEEK,
            "--agent", "tf2hu-worker",
            "--format", "json",
            "do the task",
        ])
        for forbidden in ("--continue", "-c", "--session", "-s", "--fork", "--auto"):
            self.assertNotIn(forbidden, call["cmd"])
        self.assertEqual(Path(call["cwd"]), self.root)
        self.assertEqual(call["timeout"], 30)
        env = call["env"]
        self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertEqual(env["PYTHONPATH"], str(self.root))
        self.assertEqual(env["TMPDIR"], str(self.root / "thirdparty/tmp"))

    def test_custom_agent_and_timeout_are_forwarded(self):
        runner = FakeRunner("\n".join(json.dumps(event) for event in [
            step_start(), text("ok"), step_finish("stop")]))
        agent_runtime.run_agent(
            self.root, agent_runtime.QWEN, "local task",
            agent="tf2hu-reviewer", timeout=7, runner=runner)
        call = runner.calls[0]
        self.assertEqual(call["cmd"][5], "tf2hu-reviewer")
        self.assertEqual(call["cmd"][3], agent_runtime.QWEN)
        self.assertEqual(call["timeout"], 7)

    # -- timeout and cleanup -------------------------------------------------

    def test_timeout_maps_to_timeout_status(self):
        runner = FakeRunner("", "", timeout=True)
        result = agent_runtime.run_agent(
            self.root, agent_runtime.DEEPSEEK, "x", timeout=1, runner=runner)
        self.assertEqual(result.status, "timeout")

    def test_default_runner_terminates_whole_process_group(self):
        marker = self.root / "pids.json"
        child_code = (
            "import json, os, subprocess, sys, time\n"
            "grand = subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(30)'])\n"
            f"open({str(marker)!r}, 'w').write(json.dumps([os.getpid(), grand.pid]))\n"
            "time.sleep(30)\n"
        )
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            agent_runtime._run_group(
                [sys.executable, "-c", child_code],
                cwd=self.root, env=os.environ.copy(), timeout=1.5)
        self.assertLess(time.monotonic() - started, 10)
        pids = json.loads(marker.read_text())
        self.assertEqual(len(pids), 2)
        for pid in pids:
            for _ in range(40):
                if not self._alive(pid):
                    break
                time.sleep(0.05)
            else:
                self.fail(f"process {pid} survived timeout")

    @staticmethod
    def _alive(pid):
        try:
            state = Path(f"/proc/{pid}/stat").read_text().split()[2]
        except FileNotFoundError:
            return False
        return state != "Z"

    # -- role routing --------------------------------------------------------

    def test_orchestrator_validation_accepts_documented_roles(self):
        for model in (
            "openai/gpt-6-astra#medium",
            "openai/gpt-6.1-sol#high",
            "openai/gpt-6.2-luna#medium",
            agent_runtime.DEEPSEEK,
        ):
            self.assertEqual(agent_runtime.validate_orchestrator(model), model)

    def test_orchestrator_validation_rejects_unknown_or_wrong_effort(self):
        for model in (
            agent_runtime.QWEN,
            "ollama/qwen3.8:27b-64k-mtp3#high",
            "openai/gpt-5-astra#high",
            "openai/gpt-6-astra#low",
            "anthropic/claude#high",
            "opencode/deepseek-v4.1-flash-free#medium",
            "openai/gpt-6-opus#high",
        ):
            with self.assertRaises(ValueError):
                agent_runtime.validate_orchestrator(model)

    def test_cloud_worker_uses_opposite_provider(self):
        gpt = "openai/gpt-6-astra#medium"
        self.assertEqual(agent_runtime.cloud_worker(gpt), agent_runtime.DEEPSEEK)
        self.assertEqual(agent_runtime.cloud_worker(agent_runtime.DEEPSEEK),
                         agent_runtime.DEFAULT_GPT)
        self.assertNotEqual(agent_runtime.cloud_worker(gpt).split("/")[0],
                            gpt.split("/")[0])
        self.assertNotEqual(
            agent_runtime.cloud_worker(agent_runtime.DEEPSEEK).split("/")[0],
            agent_runtime.DEEPSEEK.split("/")[0])
        with self.assertRaises(ValueError):
            agent_runtime.cloud_worker(agent_runtime.QWEN)

    # -- logging -------------------------------------------------------------

    def test_captured_output_is_tagged_in_root_log(self):
        result, _ = self.run_events(
            [step_start(), text("logged answer"), step_finish("stop")],
            stderr="a warning")
        self.assertEqual(result.status, "ok")
        log = (self.root / "log.txt").read_text()
        self.assertIn("[agent_runtime]", log)
        self.assertIn("[RUN]", log)
        self.assertIn("logged answer", log)
        self.assertIn("a warning", log)
        self.assertIn(agent_runtime.DEEPSEEK, log)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         ["log.txt", "thirdparty"])


if __name__ == "__main__":
    unittest.main()
